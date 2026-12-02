# GPT 钢琴演奏 · FreePiano

Windows 自动钢琴演奏工具。支持导入 MIDI 和 JSON 曲谱，通过 FreePiano 发声，并提供悬浮键盘和钢琴可视化。


!!本项目只是帮助有类似想法的朋友解决vibecoding的前期步骤，如果在实际使用的过程中有任何问题或者BUG，可以使用自己的Agent修复！！

## 下载与使用

1. 在本仓库的 [Releases](../../releases) 下载 `GPT-Piano-Windows-x64.zip`，完整解压后运行 `GPT钢琴演奏.exe`。
2. 另行下载并解压 [FreePiano](https://sourceforge.net/projects/freepiano/files/)。在「演奏设置 → FreePiano 路径…」选择其中的 `freepiano.exe`。
3. 选中《灯火落在窗沿》或《四音测试句》，点「开始弹奏」。找其他曲子时，看下方的[曲谱下载与参考页](#第三方曲谱下载与参考页)。

用户安装、试音和钢琴音源下载步骤见 [开始使用.txt](开始使用.txt)。请 AI 制谱时，把原谱、[曲谱文件编写说明.txt](曲谱文件编写说明.txt) 和 [示例曲谱.json](示例曲谱.json) 一起发给它。两只手的力度可以通过逐音 `velocity` 调整，界面「触键力度」对整首统一缩放。

## 从源码运行

在 Windows 上安装带 Tkinter 的 Python 3.13，从仓库根目录运行：

```powershell
py -3.13 -m pip install -r requirements.txt
py -3.13 main.py
```

测试和重建 Windows 下载包：

```powershell
py -3.13 -m unittest discover -s tests -q
py -3.13 -m pip install -r requirements-build.txt
py -3.13 tools/build_exe.py --public
```

构建产物位于 `dist/GPT-Piano-Windows-x64.zip`。

## 第三方曲谱下载与参考页

点击曲名右侧的来源链接，在发布页使用它提供的下载或导出功能。拿到 `.mid` 或 `.midi` 后，在本程序点「＋ 添加文件」即可导入。`.eop` 要先转成 MIDI。只有五线谱、简谱图片或试听时，可按 [曲谱文件编写说明.txt](曲谱文件编写说明.txt) 转写成 JSON 后导入。部分链接是编曲参考或试听页，下载选项由各发布页提供。

这些链接记录的是历史开发版的曲谱来源。公开下载包内置《灯火落在窗沿》和《四音测试句》。旧版曾对部分曲子调整伴奏、速度或力度，用户从源站导入时会按所选文件演奏。

| 曲目 | 下载入口或编曲参考 |
|---|---|
| Take Me Hand | [Kanno1310na](https://onlinesequencer.net/5811719) |
| 春日影 | [原版旋律](https://github.com/hommy36/stm32-buzzer-music-Haruhikage-CRYCHIC)、[键盘与贝斯](https://www.songsterr.com/a/wsa/crychic-tab-s1184472)、[和弦](https://www.ufret.jp/song.php?data=144284) |
| 劳伦斯先生 | [BitMidi 社区 MIDI](https://bitmidi.com/merry_christmas_mr_lawrence_piano-mid) |
| 打上花火 | [Animenz 编曲 / Yougensaki 转录的社区转载](https://onlinesequencer.net/3839120) |
| 三葉のテーマ | [Online Sequencer #2067409](https://onlinesequencer.net/2067409) |
| Cry For Me | [Johnny20061234](https://onlinesequencer.net/4552509) |
| 絆 | [Everyone Piano 全曲双手谱](https://www.everyonepiano.cn/Music-18552.html)；[eop2midi 转换器](https://github.com/emizuki/eop2midi) |
| One Last Kiss | [Online Sequencer #4631364](https://onlinesequencer.net/4631364) |
| 心做 | [Online Sequencer #4636193](https://onlinesequencer.net/4636193) |
| Call of Silence | [Zacky 编曲的社区 MIDI](https://onlinesequencer.net/1655016)；[编曲者演奏](https://www.youtube.com/watch?v=YszbP0ZwEWU) |
| ただ君に晴れ | [ctR Piano Only MIDI](https://www.mediafire.com/file/jhrl0aekhro1aaq/Yorushika_-_tadakiminihare_Piano_Only.mid) |
| 诀别书 | [Online Sequencer #3858085](https://onlinesequencer.net/3858085) |
| 葬花 | [Everyone Piano #15473](https://www.everyonepiano.cn/Piano-15473.html) |
| 未闻花名 | [Online Sequencer #304419](https://onlinesequencer.net/304419) |
| 花之舞 | [Everyone Piano #1500](https://www.everyonepiano.cn/Music-1500.html) |
| 鸟之诗 | [Everyone Piano #11237](https://www.everyonepiano.cn/Music-11237.html) |
| Luv Letter | [Everyone Piano #370](https://www.everyonepiano.cn/Music-370.html) |
| 告白之夜 | [Everyone Piano #10203](https://www.everyonepiano.cn/Music-10203.html) · [钢琴谱网钢琴谱与试听](https://www.gangqinpu.com/cchtml/1215724.htm) |
| 谎言的火花 | [Everyone Piano #8060](https://www.everyonepiano.cn/Music-8060.html) |
| Avid | [Online Sequencer #3042879](https://onlinesequencer.net/3042879) · [Fanfare 钢琴谱与试听](https://www.gangqinpu.com/cchtml/1045574.htm) |
| I Really Want to Stay at Your House | [Online Sequencer #5742513](https://onlinesequencer.net/5742513) |

## 致谢

外部项目参考、音乐资料来源和随包组件见 [第三方致谢.txt](第三方致谢.txt)。

## 许可证

本项目自身的代码采用 [MIT 许可证](LICENSE)，允许商用、修改和再分发。分发时请保留版权声明及许可证。第三方组件和外部资料沿用各自的许可，参见 [第三方致谢.txt](第三方致谢.txt)。
