# ✨ Starry Piano · 星空钢琴演奏台 (v2.0.0)

Windows 桌面钢琴演奏与 3D 机械键盘可视化工具。内置原声钢琴合成器（SF2），解压即用，支持键盘实时手弹、MIDI / JSON 曲谱导入与自动演奏、独立曲谱对照窗、64 频带音频律动条与桌面透明悬浮钢琴。

> !!本项目只是帮助有类似想法的朋友解决vibecoding的前期步骤，如果在实际使用的过程中有任何问题或者BUG，可以使用自己的Agent修复！！

> 本仓库为开源纯净版，仅内置 2 首原创/演示测试曲谱（《灯火落在窗沿 · 原创》《四音测试句》），不包含任何第三方受版权保护的歌曲、商标或商业图形资产。

## 下载与使用（开箱即用）

1. 在本仓库的 [Releases](../../releases) 下载最新 **`StarryPiano-v2.0.0-Windows-x64.zip`** 并完整解压。
2. 双击运行 **`钢琴演奏.exe`**，即可直接手弹或点击自动演奏（已内置 `SalC5Light.sf2` 原声钢琴音源，无需安装额外软件；需 Windows 10/11 及系统自带 Edge WebView2 运行时）。
3. 将任意 `.mid` / `.midi` / `.json` 曲谱拖入窗口，或点击左侧「＋ 添加文件」即可导入；JSON 格式规范见 [曲谱文件编写说明.txt](曲谱文件编写说明.txt) 与 [示例曲谱.json](示例曲谱.json)。

## 主要功能

- **内置原声钢琴发声（免装外部软件）**：基于 MeltySynth + NAudio WASAPI 25ms 低延迟输出，支持手弹与自动演奏双通道分离、演奏中实时调节音量与延音踏板。
- **多种手弹键位与唱名显示**：内置 4 套键盘布局（默认 61 键标准网页键位，支持白键 + Shift 黑键与 `do re mi` 唱名），空格 / Esc 支持瞬时换气踏板。
- **3D 机械键盘 + 88 键 1:1 钢琴**：可自由拖动旋转 3D 键盘，支持多种配色主题、雾透键帽、自定义英文铭牌、原创矢量徽标、蔚蓝海洋动态背景与 64 频带实时音频频谱。
- **MIDI / JSON 曲谱导入与安全管理**：支持拖放或文件选择导入 `.mid` / `.midi` / `.json`，支持隐藏曲目、从歌单安全移出（不删除硬盘原文件）及随时恢复。
- **独立可拖拽曲谱窗 & 桌面透明悬浮钢琴**：可拖到副屏参考或置顶对照，支持 `A-` / `A+` 字号调节与一键复制。
- **可选外接模式**：如需外接独立钢琴软件，也支持指向本地已安装的 `freepiano.exe` 进行自动演奏。

## 从源码构建（Windows x64）

环境要求：
- Windows 10 / 11 (x64) + Microsoft Edge WebView2 运行时
- .NET 10 SDK
- Python 3.11+（带 Tkinter）

```powershell
python -m pip install -r requirements.txt -r requirements-build.txt
python -m unittest discover -s tests -q
powershell -NoProfile -ExecutionPolicy Bypass -File .\desktop\build.ps1
```

构建完成后，完整可运行程序位于 `build/desktop/release/`，直接运行其中的 `钢琴演奏.exe`。

## 许可证与第三方致谢

- 本项目自身源代码采用 [MIT 许可证](LICENSE)。
- 第三方开源组件与音源致谢及许可说明见 [THIRD-PARTY-NOTICES.txt](THIRD-PARTY-NOTICES.txt)。
