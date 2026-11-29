# Kimi Island

> Windows 桌面置顶「灵动岛」：读取本机 Kimi Code 的额度接口，实时显示**已使用量**——本月总额度（Kimi / Code 分段）、5 小时 Code 额度、Extra Usage 余额。

<p align="center">
  <img src="assets/kimi_island.png" width="180" alt="Kimi Island">
</p>

## 功能特性

- **置顶灵动岛**：无边框、透明、始终置顶的胶囊窗口，从屏幕顶部滑出。
- **实时额度**：订阅本机 Kimi Code 本地服务，显示本月总使用量（Kimi / Code 双色分段条）与 5 小时 Code 用量，各自带独立的重置倒计时。
- **跟随鼠标的双眼**：瞳孔持续朝鼠标方向平滑移动。
- **额度预警动画**：Code 用量达到 80% / 100% 时触发充能环与抖动，颜色由黄转红。
- **iOS 键盘点击音**：展开、刷新时播放。
- **托盘菜单与动画帧率**：60 / 120 / 240 Hz 三档，选择会被记住。
- **CPU 绘制**：QPainter 软件渲染，不依赖 OpenGL，避免透明顶层窗口的 GPU 噪点。

## 交互方式

| 操作 | 结果 |
| --- | --- |
| 鼠标停留 1.5 秒 | 展开额度面板 |
| 左键点击 | 展开 / 收起 |
| 展开后点击主体或岛外 | 立即收起 |
| 点击右上角刷新图标 | 只刷新额度，不收起 |
| 鼠标移出 3 秒 | 自动收起；移回可取消 |
| `Esc` / `F5` | 收起 / 刷新 |
| 右键 | 打开菜单（刷新、动画帧率、退出） |

## 环境要求

- Windows 11
- Python ≥ 3.12
- 运行中的 **Kimi Code**（额度通过它的 localhost 服务读取）

## 快速开始

使用 [uv](https://docs.astral.sh/uv/)：

```powershell
uv sync
uv run python main.py
```

或者手动建虚拟环境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install "PySide6>=6.12,<7"
.\.venv\Scripts\python.exe main.py
```

也可以直接双击 `kimi_island.cmd`（存在 `.venv` 时用 `pythonw.exe` 静默启动，否则回退到 `uv run`）。

## 打包成 EXE

仓库内 `KimiIsland.spec` 是唯一打包配置，用它构建即可：

```powershell
uv run python -m PyInstaller --noconfirm --clean KimiIsland.spec
```

等价的命令行写法：

```powershell
.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
  --name KimiIsland --icon assets/kimi_island.ico `
  --add-data "assets/ios-keyboard-click.wav;assets" `
  --add-data "assets/kimi_island.png;assets" main.py
```

产物是单文件 `dist/KimiIsland.exe`。若打包失败提示文件被占用，先从托盘退出正在运行的旧实例。

### 自动构建

`.github/workflows/build.yml` 会在推送 `v*` 标签或手动触发时，于 `windows-latest` 上打包，并把 `KimiIsland.exe` 作为 artifact 上传、同时附到对应 Release。

```powershell
git tag v0.1.0
git push origin v0.1.0
```

## 数据来源与隐私

- 只读取本机文件：`%USERPROFILE%\.kimi-code\server.token` 与 `%USERPROFILE%\.kimi-code\server\instances\*.json`（可用环境变量 `KIMI_CODE_HOME` 覆盖根目录）。
- 只向这些文件里登记的 **localhost** 实例请求 `/api/v1/oauth/usage`，不访问任何远程额度服务。
- 令牌仅用于该 HTTP 请求的 `Authorization` 头，不写入日志、不落盘、不上传。
- 无遥测、无账号体系。

## 项目结构

```
main.py                     应用入口、图标、启动滑出、崩溃日志
kimi_island/island.py       窗口、命中测试、动画、缓存、绘制、交互、托盘、刷新
kimi_island/quota.py        发现本地服务、读取并校验额度、统一数据格式、月度重置口径
assets/                     图标（PNG / ICO）、点击音、预警音预览
KimiIsland.spec             PyInstaller 打包配置
tests/                      额度阈值与预警动画的离屏测试、预警音生成脚本
AGENTS.md                   维护指南：架构红线、踩坑记录、自检清单
```

## 测试

```powershell
uv run python -m unittest discover -s tests -v
```

测试用 `QT_QPA_PLATFORM=offscreen` 离屏运行，不需要真实显示器；窗口相关的交互仍需实机验证。

## 常见问题

**显示「未发现运行中的 Kimi Code」**
先启动 Kimi Code 并登录，确认 `%USERPROFILE%\.kimi-code\server\instances\` 下有心跳文件，再点刷新。

**显示「本地服务授权已失效」**
重启 Kimi Code 让它重新签发 `server.token`，然后刷新。

**点击没反应**
`WM_NCHITTEST` 的透明区返回 `HTTRANSPARENT`（-1）、主体返回 `HTCLIENT`（1）。注意 `0` 是 `HTNOWHERE`，不是 `HTCLIENT`；高 DPI 下还要做物理像素到 Qt 逻辑坐标的换算。

**月度日期和官方面板不一致**
月度与 5 小时不是同一个重置周期。Work 官方面板是 30 天订阅周期，Code 本地接口返回的是月末零点，`quota.py` 用已核对的锚点按 30 天顺延覆盖 `monthTotal` / `monthCode` 的 `resetAt`。

## 许可

[MIT](LICENSE)
