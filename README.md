# wb-whaley

WorkBuddy 打字控屏版，移植自 [dsh-whaley](https://github.com/liangmianya/dsh-whaley)（MIT）。

保留原版的置顶悬浮条界面与状态协议，换掉 DSH 宿主：语音采集、ASR、常驻监听全部移除，改成在悬浮条里直接打字、回车送到 WorkBuddy 对话框，由桌面 MCP 看屏幕、点鼠标、敲键盘，悬浮条同步显示状态并可一键停止。悬浮条可拖动，右键可归位或退出。

## 目录

| 路径 | 作用 |
| --- | --- |
| `runtime/desktop_mcp.py` | MCP 服务，10 个桌面工具（截图、鼠标、键盘、窗口、状态上报） |
| `runtime/overlay_state.py` | 悬浮条状态服务，两个 HTTP 端点 + token 鉴权 + 启动自检 |
| `runtime/selftest_desktop.py` | 桌面 MCP 端到端自测 |
| `runtime/selftest_overlay.py` | 悬浮条状态服务端到端自测 |
| `companion/WorkBuddyOverlay.cs` | 置顶悬浮条 WinForms 源码（常驻打字框、拖动、右键菜单，由原版 `VoicePilotOverlay.cs` 改造） |
| `companion/build-overlay.ps1` | 用系统自带编译器编译悬浮条 |
| `companion/whale-logo.png` | 悬浮条图标 |
| `mcp.json` | MCP 配置片段，合并进 `~/.workbuddy/mcp.json` |
| `hooks/hooks.json` | 会话启动时清理 `stop.flag` |
| `.codebuddy-plugin/plugin.json` | 插件元数据 |
| `UPSTREAM-LICENSE.txt` | 上游 MIT 许可证 |

## 运行环境

- Windows x64，Python 3，Pillow（仅截图转码用，`pip install Pillow`）
- MCP 配置里的 `args` 需改成 `desktop_mcp.py` 的绝对路径

## 快速开始

```bash
# 1. 自测（会短暂移动鼠标，全程自动还原）
cd runtime
python selftest_desktop.py
python selftest_overlay.py
```

把 `mcp.json` 的 `mcpServers` 合并进 `~/.workbuddy/mcp.json`，并把 `./runtime/desktop_mcp.py` 改成实际绝对路径。

启动悬浮条：

先进入本目录（下面命令都用相对路径，避免长路径粘贴时被终端折行截断）：

```powershell
cd "<本目录绝对路径>"
powershell -ExecutionPolicy Bypass -File .\companion\build-overlay.ps1
python .\runtime\overlay_state.py
```

另开一个窗口，进入同一目录后直接启动即可（不传参数时默认读 `%USERPROFILE%\.workbuddy\desktop-mcp\overlay.json`，与 `overlay_state.py` 的默认输出路径一致）：

```powershell
cd "<本目录绝对路径>"
& .\companion\WorkBuddyOverlay.exe
```

若 `overlay_state.py` 用了 `--state-dir <目录>`，则把该目录下的 `overlay.json` 完整路径作为第一个参数传给 exe。

## 打字输入

悬浮条中间是常驻输入框，点一下打字、回车后自动粘贴进 WorkBuddy 对话框并发送，同时留一份到 `%USERPROFILE%\.workbuddy\desktop-mcp\pending_prompt.txt`，找不到窗口也不会丢指令。拖动鲸鱼图标或状态行可移动位置，右键菜单可「归位」或「退出」。

## 安全闸口

- 用户移动鼠标超过 `WBDESK_TAKEOVER_PX`（默认 12 px）立即交还控制权，本次动作不执行
- 悬浮条圆环保持可点，点一次写 `stop.flag` 拦住下一次动作并自动清除标记；悬浮条提交新指令时也会主动清除，新会话 hook 再兜底
- 坐标与按键参数越界直接拒绝
- 不采集麦克风，不常驻监听键鼠，不上传屏幕内容到第三方

## 许可证

MIT，沿用上游许可证（见 `UPSTREAM-LICENSE.txt`）。
