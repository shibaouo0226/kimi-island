import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class QuotaError(RuntimeError):
    pass


def kimi_home() -> Path:
    override = os.environ.get("KIMI_CODE_HOME", "").strip()
    return Path(override).expanduser() if override else Path.home() / ".kimi-code"


def _server_token() -> str:
    try:
        token = (kimi_home() / "server.token").read_text(encoding="utf-8").strip()
    except OSError as error:
        raise QuotaError("找不到 Kimi Code 本地服务令牌") from error
    if not token:
        raise QuotaError("Kimi Code 本地服务令牌为空")
    return token


def _instances() -> list[dict]:
    folder = kimi_home() / "server" / "instances"
    instances = []
    for path in folder.glob("*.json"):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            host = str(item["host"])
            port = int(item["port"])
            if host not in {"127.0.0.1", "localhost", "::1"} or not 0 < port < 65536:
                continue
            instances.append(item)
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            continue
    return sorted(instances, key=lambda item: item.get("heartbeat_at", 0), reverse=True)


def _normalize_usages(raw_usages) -> list[dict]:
    labels = {
        "limit5h": "5 小时已使用",
        "limit7d": "本周已使用",
        "monthCode": "本月 Code 已使用",
        "monthTotal": "本月总额度已使用",
    }
    entries = []
    if isinstance(raw_usages, dict):
        entries = list(raw_usages.items())
    elif isinstance(raw_usages, list):
        for item in raw_usages:
            if isinstance(item, dict):
                key = item.get("id") or item.get("name") or item.get("key")
                if key:
                    entries.append((key, item))
    usages = []
    for key, item in entries:
        if not isinstance(item, dict) or item.get("usedRatio") is None:
            continue
        try:
            used = float(item["usedRatio"])
        except (TypeError, ValueError):
            continue
        usages.append({
            "id": str(key),
            "label": labels.get(str(key), str(key)),
            "remaining": max(0.0, min(1.0, 1.0 - used)),
            "resetAt": item.get("resetAt"),
        })
    return usages


def _subscription_cycle_reset(now=None) -> str:
    # Work 官方面板采用 30 天订阅周期；Code 本地接口却返回月末零点。
    # 以官方面板已核对的周期时间为锚点，顺延后始终与 Work 的月度口径一致。
    reset = datetime(2026, 12, 20, 13, 8, tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    period = timedelta(days=30)
    if current >= reset:
        reset += (current - reset) // period * period + period
    return reset.isoformat().replace("+00:00", "Z")


def _normalize_quota(quota: dict) -> dict:
    usages = _normalize_usages(quota.get("usages"))
    monthly_reset = _subscription_cycle_reset()
    for usage in usages:
        if usage["id"] in {"monthTotal", "monthCode"}:
            usage["resetAt"] = monthly_reset
    return {
        "usages": usages,
        "extraUsage": quota.get("extraUsage"),
    }


def read_quota(timeout=8.0) -> dict:
    token = _server_token()
    instances = _instances()
    if not instances:
        raise QuotaError("未发现运行中的 Kimi Code，请先启动 Kimi Code")
    last_error = None
    for instance in instances:
        url = f"http://{instance['host']}:{instance['port']}/api/v1/oauth/usage"
        request = Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        try:
            with urlopen(request, timeout=timeout) as response:
                envelope = json.loads(response.read().decode("utf-8"))
            if envelope.get("code") != 0:
                raise QuotaError(envelope.get("msg") or "Kimi Code 返回了错误")
            payload = envelope.get("data") or {}
            if payload.get("kind") == "error":
                message = payload.get("message") or "额度服务暂时不可用"
                raise QuotaError(str(message))
            quota = payload.get("quota")
            if not isinstance(quota, dict):
                raise QuotaError("额度接口返回格式不完整")
            return _normalize_quota(quota)
        except HTTPError as error:
            if error.code == 401:
                raise QuotaError("本地服务授权已失效，请重启 Kimi Code 后重试") from error
            last_error = QuotaError(f"本地服务返回 HTTP {error.code}")
        except (URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
            last_error = QuotaError("无法连接 Kimi Code 本地服务")
            last_error.__cause__ = error
    raise last_error or QuotaError("额度读取失败")
