# Kimi Island 维护指南

面向后续 Agent：先读本文，再改代码。项目交付物是 Windows 原生 EXE，不是网页。保持改动聚焦，并重打包实测。

## 1. 应用定位与核心功能

Windows 置顶灵动岛，读取本机 Kimi Code 额度并显示**已使用量**：本月总量（Kimi / Code 分段）及 5 小时 Code 额度。含跟随鼠标的双眼、iOS 键盘点击音、托盘菜单、60 / 120 / 240 Hz 动画设置。

交互：停留 1.5 秒或点击展开；移出 3 秒后收起，移回取消；展开后点击主体或岛外立即收起；刷新图标只刷新。`Esc` 收起，`F5` 刷新，右键打开菜单。

## 2. 技术栈与关键环境约束

- Windows 11、Python ≥ 3.12、PySide6 6.x、QPainter CPU 绘制、PyInstaller。
- 项目虚拟环境：`.venv`；运行：`.venv/Scripts/python.exe main.py`。
- 数据依赖运行中的 Kimi Code：`~/.kimi-code/server.token` 和 `server/instances/*.json`，仅请求其 localhost `/api/v1/oauth/usage`。
- 不引入浏览器、Node UI 或远程额度服务；不得打印、提交或复制令牌及登录凭据。

## 3. 目录结构与模块职责

- `main.py`：应用入口、图标、启动滑出、崩溃日志。日志位于 `%LOCALAPPDATA%/KimiIsland/error.log`。
- `kimi_island/island.py`：窗口、命中、动画、缓存、全部绘制、交互、托盘及后台刷新信号接入。
- `kimi_island/quota.py`：发现本地服务、读取与校验额度、统一数据格式、月度重置口径。
- `assets/`：高清 PNG、EXE ICO、点击 WAV；新增资源须同时加入打包配置。
- `KimiIsland.spec`：PyInstaller 配置；`dist/KimiIsland.exe` 是唯一正式程序交付物。
- `pyproject.toml`：运行依赖；当前无自动化测试，交互必须实机验证。

## 4. 架构红线与必守规范

1. 原生窗口固定为 `672 × 282`；滑出只改位置，展开只改绘制内容，动画中不得改变窗口尺寸。
2. 保持 CPU QPainter，勿为“加速”贸然改 OpenGL；透明顶层窗口曾出现 GPU 噪点。
3. 展开内容预渲染到 `QPixmap`，数据或 DPR 变化时标脏；动画帧仅裁切、贴图，不重新排版。
4. 动画进度基于 `time.monotonic()`，不得按定时器触发次数累加。
5. `WM_NCHITTEST`：透明区返回 `True, -1`（HTTRANSPARENT），主体返回 `True, 1`（HTCLIENT）。**0 是 HTNOWHERE，不是 HTCLIENT**；注意物理坐标到 Qt 逻辑坐标的 DPR 换算。
6. 岛外关闭用 `GetAsyncKeyState` 轮询边沿，不安装全局鼠标钩子、不拦截其他应用输入。
7. 网络读取留在 `QuotaWorker` 子线程，UI 更新回主线程；避免重复启动仍在运行的 worker。

## 5. 已知踩坑与历史记录

- 本地接口 `usedRatio` 是消耗比例；UI 显示 `1 - remaining` 后即为已使用量，勿再次反转。
- **月度与 5 小时不是同一重置周期。** 5 小时额度保留接口 `resetAt`；月度 Work 官方面板与 Code 本地接口口径不同。当前 `quota.py` 用已核对的 `2026-12-20T13:08:00Z`（香港时间 12-20 21:08）为锚点，每 30 天顺延并覆盖 `monthTotal/monthCode.resetAt`。这是兼容方案；若取得稳定的官方 `subscriptionBalance.resetAt`，应优先替换，勿改回 Code 的月末零点，也勿用挤压文本框“修日期”。
- 曾把命中结果写成 0，导致能看到岛但点击无效；修复后不要退回。
- 固定大窗口收起截图可能近黑，不能据此判断未运行；结合窗口位置、进程和展开截图验证。
- `official_inspection/` 是调查遗留且可能含敏感副本，不属于产品。当前其中 ASAR 被 Kimi 主进程占用，删除会报 busy；不要强杀当前 Kimi，应在 Kimi 正常退出后删除整个目录，且绝不打包交付。

## 6. 快速排障、优化与打包

- 读不到额度：先确认 Kimi Code 已启动，再检查 token、实例心跳和接口错误；不要记录令牌。
- 点击无效：先查 `_body_path()`、DPR 和 HTCLIENT，再查事件过滤或遮挡，不要先在 `nativeEvent` 重写整套点击逻辑。
- 动画卡顿：先确认尺寸未变、缓存未逐帧重建、插值按真实时间；最后再分析 DWM 帧间隔。
- 日期异常：先打印匿名化的原始 `resetAt` 和来源，区分接口口径与排版问题。

重新打包：

```bash
.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --onefile --windowed \
  --name KimiIsland --icon assets/kimi_island.ico \
  --add-data "assets/ios-keyboard-click.wav;assets" \
  --add-data "assets/kimi_island.png;assets" main.py
```

若 EXE 被占用，先通过托盘退出旧实例。不要保留 `build/`、调试截图、点击日志或调查副本作为交付物。

## 7. 修改后自检清单

- [ ] `read_quota()` 可返回数据；百分比是已用量，月度与 5 小时时间分别正确。
- [ ] 源码版与最终 EXE 均能展开；高 DPR 下点击、文字、分段条无错位或重叠。
- [ ] 再次点击主体、岛外点击均立即收起；刷新图标不会误收起。
- [ ] 移出约 1.2 秒仍展开，约 3.4 秒后收起；移回可越过原截止时间保持展开。
- [ ] 展开 / 收起无窗口尺寸跳变、文字残影、GPU 噪点；双眼、音效、托盘和右键菜单正常。
- [ ] 已停止旧测试实例并验证新 `dist/KimiIsland.exe`，清理临时文件和敏感副本；只交付实际生成且实测的 EXE。
