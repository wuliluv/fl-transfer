# fl-transfer

把 FL Studio 一个工程里的 Pattern、采样、乐器和混音台轨道搬进另一个工程，搬完不用重启 FL。

这个仓库是 [LaDoSo/fl-transfer](https://github.com/LaDoSo/fl-transfer) 的改版：骨架来自原作者，界面、混音台、ZIP 工程、收藏这些是在它上面重做和补出来的。原来只读 `.flp`、只往新副本里写的原则保留了——你自己的工程文件不会被就地改动。

![Pattern 列表](docs/web-patterns.png)

## 这个版本做了什么

**换了一套窗口。** 原来的 tkinter 界面换成一个用 React 写的窗口（`fltransfer web`），卡片是液态玻璃：背景是一张带色斑的底图，卡片从里面切出来，边缘按斜面折射。没有调用系统模糊——Windows 上让 Tk 透出桌面要靠透明色键，那会让那块区域的点击穿透到 FL 窗口。tkinter 版本没删，`fltransfer gui` 还在。

**混音台能读了。** 逆出了事件 `100` 之后的块结构，能读出每条 insert 的名字、挂着哪些效果器、路由进来几个通道。整台混音台可以一键导出成一条轨道一个 `.fst`（format 64），点卡片就在资源管理器里选中那个文件，拖进 FL 的对应通道条就落得对位置。

![混音台](docs/web-mixer.png)

**FL 导出的 `.zip` 工程能直接开。** FL 的「保存为 ZIP」把工程和采样打成一个包，包里那份 `.flp` 就是工程，现在按魔数识别，不用手解压。只有音频、没有 `.flp` 的包会给一句人话，不再抛堆栈。

**收藏。** Pattern 和通道可以标星存在 `%APPDATA%\FLTransfer\favorites.json`，记的是「工程路径 + 那一条」，下次在工程列表里点一下就跳回去。

**窗口没系统标题栏。** 品牌和工程路径那块就是拖动柄，双击它最大化；最大化按工作区算，不盖任务栏。右下角三个键是最小化 / 最大化 / 关闭。

**其它**：卡片分类（全部 / 带音符的 / 不带音符的 / 自动化 / 混音台）带左右推进的过场、自动化通道整块可复制（FL 26.1 实测曲线跟着走）、拖动时指针换成「拎着预设」的样子并跟随一个小标签、状态栏只回答一个问题——FL 开着没有。

顺手修的：合并到 ZIP 目标时输出会是坏文件、同名工程会被认错、干净检出打包会因为缺 `webui/dist` 直接中止、几处「点了没反应」和会抛堆栈的边角。

## 跑起来

```bash
python -m pip install pywebview     # 只有网页版窗口要
cd src                              # 或者设 PYTHONPATH=src
python -m fltransfer web            # 网页版
python -m fltransfer gui            # tkinter 版
```

要 Python 3.10 以上、带 tkinter。Windows 上也可以直接双击 `FL Transfer.bat`。

打包给别人用：

```bash
python packaging/build.py
```

会先构建前端（没有 `webui/dist` 就自己装依赖跑一次 `pnpm build`），再用 PyInstaller 打一个自带 Python 的目录，最后出安装包和免安装压缩包。

## 怎么用

打开一个工程，窗口按播放列表片段的样子列出它的内容：Pattern 带音符缩略图，采样带波形，乐器只有名字和插件，自动化显示曲线名。点一下选中，Ctrl / Shift 多选。

选中之后有两条路把它送出去：

| 方式 | 怎么做 | 落到哪 |
|---|---|---|
| 拖 | 按住卡片拖到 FL 窗口上松手 | 松手时指针在 FL 里就算发送；松在别处什么也不做 |
| 按钮 | 点顶栏「发送到 FL」 | 送进 FL 当前打开的那个工程 |

还有第三条不依赖 FL 的路：顶栏「合并到工程文件」选一个目标 `.flp`，生成目标的一份新副本，音符和通道都在里面，原文件不动。

混音台卡片是例外：点它不发送，只在资源管理器里选中对应的 `.fst`，你把它拖进 FL 的那条 insert 才落得对位置。原因见下面。

## 发送 Pattern 时它为什么要我先保存

音符要落在「马上要新建的通道」上，编号必须从 FL 保存后的文件里读。所以发 Pattern 之前，工具会让 FL 存一次盘，再从存好的文件里数通道数。

早期版本试过偷懒：拿「上次保存时的通道数 + 工具自己发过几次」来估。只要你在 FL 里删过或加过一个通道，估出来的编号就偏，结果是音源到了、MIDI 却没有。这条路已经删掉了，现在不保存就不发送。

不想被这个流程约束时用「合并到工程文件」——它直接改文件副本，不需要知道 FL 的通道数。

## 踩过的坑（也是边界）

**insert 的效果链写不进 `.flp`。** 能把一整条 insert 追加进工程（`103` 的计数、`225` 打包块补一条 384 字节记录都跟着改），但 FL 打开这样的工程会把链剥成空槽。对比下来，那 384 字节里有一小段工程实例标识，和块内效果器事件要对得上，跨工程伪造不了。所以这条路只保证「多出一条空 insert」，网页版的合并不提供它。

**外部发起的 `.fst` 一律落当前选中的 insert。** FL 没有「放进第几条」的命令行入口，加载预设时按它自己当前选中的那条走（多数情况下是 Master）。所以要么先在 FL 里点中目标 insert 再发，要么从文件夹拖过去让它按落点决定。想自动化落点这条路试过五种办法——WM_DROPFILES、ctypes 手写 OLE 拖源、Chromium DownloadURL 拖出、tkdnd、.NET `DoDragDrop`——全都不行：注入的鼠标输入驱动不了 OLE 拖放循环，真人手动拖才有效。

**拖到 FL 没反应时**先看两件事：FL 是不是开着、是不是只开着一个窗口（多开会拒绝）。再看状态栏有没有写「FL 里开着 xxx.flp，但不知道这个文件放在哪里」——那说明 FL 里那个工程不在工具的已知列表里，点那行提示指一次位置，之后就记住了。

**`.zip` 里没有 `.flp`** 就不是工程包，会直接说读不了。

**采样找不到时**，工具会在工程所在文件夹（含子文件夹）里按文件名找。找到就能显示波形，发出去的通道也指向找到的文件；找不到的会在结果里列出来。

## macOS

macOS 的代码和打包脚本留在仓库里，但没做完，没有可用的安装包。上面所有截图和说明都是 Windows 上的表现。

## 命令

```
inspect   列出一个工程的通道、采样路径、Pattern
copy      把通道/Pattern 合并进另一个工程的新副本
send      把通道/Pattern 送进正在运行的 FL
gui       tkinter 窗口
web       网页版窗口
check     批量回读校验，只输出统计
```

`copy` 的几个开关：

```bash
--from A.flp --to B.flp            来源和目标
--channel "808 Kick" --channel #3  按名字或编号选通道
--pattern "Verse"                  按名字或编号选 Pattern
--map "Serum=808 Kick"             让音符落到目标工程已有的通道上
--keep-routing                     保留原来的混音台插槽号（默认改到主轨）
--out 名字.flp                     指定输出文件名
--dry-run                          只说会新增什么
--force                            跳过 FL 版本检查
```

版本检查默认开着：目标要 FL 24+，来源要 FL 20+，来源不能比目标新。所有写操作只生成新文件，已有的文件永远不覆盖。

## 开发

```bash
python -m unittest discover -s tests      # 155 个用例，Windows 上 14 秒
```

测试不碰真 FL，也不需要有显示器：跟 FL 的交互全部用 mock 覆盖，界面测试用离屏 root。

前端在 `webui/`（React + TypeScript + Vite）：

```bash
cd webui && pnpm install && pnpm run build    # 产物给 fltransfer web 用
pnpm run typecheck
```

```
src/fltransfer/
  flp.py        容器读写：解析、写回、ZIP 工程包
  model.py      窗口要的数据（通道、Pattern、采样、发送计划）
  transfer.py   只增不改的合并引擎
  export.py     .fst / .fsc 预设
  mixer.py      混音台读取
  live.py       跟运行中的 FL 打交道：找窗口、发送、自动保存
  audition.py   试听
  peaks.py      WAV 波形峰值
  favorites.py  收藏
  gui.py        tkinter 窗口
  webui.py      网页版的桥和本地服务
  glass.py      玻璃卡片的 CPU 渲染
webui/          React 前端
docs/FORMAT.md  FLP 事件格式笔记
packaging/      打包与安装程序
tools/          开发期的探针和自检脚本
```

## 怎么来的

界面重写、混音台逆向、ZIP 工程、收藏、无边框窗口和这些测试，主要是在 **DeepSeek v4.1 Flash** 上一边查格式一边写出来的；关键改动另交给 **ChatGPT 6.2 Sol** 做代码审查，审出来的问题（同名工程认错、ZIP 目标写出坏文件、干净检出打包中止）已逐条修掉并补了回归测试。

## 许可

MIT，见 [LICENSE](LICENSE)。原项目的版权声明保留在里面；界面玻璃参考了 [huangj17/liquid-glass-react](https://github.com/huangj17/liquid-glass-react)（MIT），玻璃卡片的 CPU 渲染移植自 [pyglass](https://github.com/neomosh8/pyglass)（MIT），第三方组件清单在 `packaging/THIRD_PARTY.txt`。

FL Studio 是 Image-Line 的产品和商标，这个工具不是他们发布的，也跟他们没关系。
