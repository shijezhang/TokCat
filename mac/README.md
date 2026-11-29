# TokCat macOS App

原生菜单栏 App + 可选刘海 HUD。SwiftUI/AppKit 实现，作为现有 Python 后端的原生客户端。

## 构建与安装

```bash
./mac/install.sh
```

安装到 `~/Applications/TokCat.app`。

- 只需要 Command Line Tools，不需要完整 Xcode。
- 构建脚本优先使用 `/Library/Developer/CommandLineTools/SDKs/MacOSX26*.sdk`。CLT 自带的 Swift 6.3.3 与默认的 macOS 27.0 SDK 不匹配，会编译失败；`TOKCAT_SDK` 可显式覆盖 SDK 路径。
- App 使用 ad-hoc 签名；构建时会把当前项目目录写入 `Info.plist` 的 `TokCatProjectRoot`。

## 行为

- 启动时检测 `127.0.0.1:8787`，若已有 TokCat 服务则复用；否则用 `/usr/bin/python3 <项目>/tokcat.py --no-open --port 8787` 启动。
- 手动启动，不添加登录项；退出时停止由 App 启动的 Python 服务，已有外部服务不会被停止。
- 菜单栏左键打开玻璃弹窗（400×620），右键菜单；刘海 HUD 仅在内置刘海屏出现：收起为约 **270×33** 的纯黑横条，左右翼常显「今日 Token / 本周 Token」；**鼠标进入刘海区域即直接纵向展开**为约 **270×433** 的详细统计面板（内容 270×400，即之前 2/3 版本的尺寸），显示今天 / 本周 / 本月、14 天趋势、12 周迷你热力图和 Top 平台 / 模型；不需要点击，也没有横向二次展开；页脚提供「退出」按钮，点击后收起刘海组件并退出 App；菜单栏弹窗仍为 400×620；外接屏回退菜单栏。
- 完整仪表盘默认在 WKWebView 窗口打开，可在设置中改为浏览器。
- URL scheme：`tokcat://popover`、`tokcat://notch`、`tokcat://dashboard`、`tokcat://settings`、`tokcat://refresh`。

## 预览渲染

用于无屏幕录制权限的情况下检查原生视图：

```bash
./mac/build/TokCat.app/Contents/MacOS/TokCatMenu \
  --render-preview /tmp/glance.json /tmp/preview.png popover-dark
```

风格可选 `popover`、`popover-dark`、`notch`、`notch-dark`、`notch-compact`、`notch-compact-dark`。`notch` 渲染 270×433 的展开详细面板，`notch-compact` 渲染 270×33 的收起横条。

## 文件

- `Sources/`：SwiftUI 视图、菜单栏控制器、刘海窗口、后端发现/刷新、设置。
- `Resources/Info.plist`：App bundle 元数据和 URL scheme。
- `build.sh` / `install.sh`：构建与安装。
