# FL Transfer

从一个 FL Studio 工程里挑出 **混音台效果链、路由组合、Pattern、自动化、采样或乐器通道**，拖到另一个工程里继续用。来源工程可以是 `.flp` 或 FL Studio 导出的 `.zip`，无需在 FL 里同时打开两个工程。

**Windows 10 / 11 · 64 位**　[下载安装包](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.2/FL-Transfer-Setup-1.5.2-x64.exe) · [下载便携版](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.2/FL-Transfer-1.5.2-win64.zip) · [版本说明和校验值](https://github.com/wuliluv/fl-transfer/releases/tag/v1.5.2)

**macOS 14 及以上 · 预览版 2**　[Apple 芯片（M 系列）](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.0-macos.2/FL-Transfer-1.5.0-macos-arm64-preview2.zip) · [Intel](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.0-macos.2/FL-Transfer-1.5.0-macos-x86_64-preview2.zip) · [版本说明和校验值](https://github.com/wuliluv/fl-transfer/releases/tag/v1.5.0-macos.2)

[安装与启动](#安装与启动) · [Mac 版](#macos-预览版) · [混音台预设](#混音台预设) · [路由组合](#路由组合) · [素材与收藏](#素材与收藏) · [操作日志](#windows-操作日志) · [传统窗口](docs/CLASSIC.md) · [命令行](#命令行)

![混音台预设卡片，显示轨道名称、效果器链、槽位和通道数](docs/web-mixer.png)

## 安装与启动

**Windows v1.5.2** 新增[路由直拖](#路由组合)。从组合卡片或收藏库一次拖入多条轨道，助手按落点重建发送和侧链。单轨预设、Pattern 和自动化仍可独立使用。

### Windows

| 版本 | 怎么打开 |
| --- | --- |
| 安装版 | 运行 `FL-Transfer-Setup-1.5.2-x64.exe`，按向导安装。之后从开始菜单打开 **FL Transfer**，也可在安装时勾选桌面快捷方式 |
| 便携版 | 完整解压 ZIP，双击 **`FL Transfer.exe`**。请保留旁边的 `_internal` 文件夹 |

两个版本都自带 Python 和构建好的界面，启动后直接进入液态玻璃窗口。安装版只为当前用户安装，可从 Windows 的「已安装的应用」卸载。程序和安装包尚未做代码签名。

界面使用 Microsoft Edge WebView2。安装程序只在缺少运行时时联网安装。便携版用户可以[从微软获取 WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。

### macOS 预览版

在「关于本机」查看芯片。M 系列下载 `arm64`，Intel 下载 `x86_64`。用「归档实用工具」解压 ZIP，把 **FL Transfer.app** 拖到「应用程序」。程序使用系统的 WKWebView，已包含 Python 和前端资源。

![在 Intel Mac 上运行的 FL Transfer 1.5.0，显示混音台预设和路由组合](docs/mac-mixer.png)

- 按 `⌘O` 打开工程，`⌘F` 搜索，`⌘A` 全选素材。下文的 `Ctrl` 快捷键在 Mac 上对应 `⌘`。
- **Pattern 连同音源一起拖**时，先在 FL 中按 `⌘S`，点 FL Transfer 上方「关联目标」，选择刚保存的目标工程。卡片显示「带音源 .fst」后，拖到目标通道机架的空白处。增加或删除通道后请再次保存，切换目标工程时请重新关联。
- **只取音符**时，未关联目标可直接拖，已关联时按住 `⌥` 拖。单通道使用 `.fsc`，可放到钢琴卷帘窗，多通道使用分轨 `.mid`。两者都不带音源。
- **采样器、乐器和自动化**默认拖出通道预设。按住 `⌥` 拖动音频卡片可取出原始采样。拖放本身无需辅助功能权限。
- 如果 FL 没有接收混音台单轨，点预设卡片的文件夹图标，在 Finder 里定位 `.fst`，再从 Finder 拖入 FL。
- 使用「发送到 FL」需要在「系统设置 → 隐私与安全性 → 辅助功能」授权。也可以用「合并到工程」生成独立的工程副本。

> [!IMPORTANT]
> Mac 版使用本地临时签名，未经 Apple Developer ID 签名和公证，首次启动可能被系统拦截。[两种架构的自动化测试](https://github.com/wuliluv/fl-transfer/actions/runs/52462451101) 已验证应用启动、拖放文件对象、原生文件窗口、路由新建与合并、收藏回读。Mac 用户已验证混音台单轨拖放。新版素材拖放和实时发送仍需在 Mac 版 FL Studio 里复测。

## 混音台预设

想复用旧工程里 Kick 轨的 EQ 和限幅器，可以直接把整条效果链拖到新工程的鼓轨上。

1. 在 FL Studio 里打开**目标工程**，让混音台的目标轨道露在 FL Transfer 窗口旁边。
2. 在 FL Transfer 里打开**来源工程**，点左侧「混音台」。输入轨道编号、名称、效果器名或槽位别名即可筛选。切到「全部轨道」可查看空轨。
3. 按住预设卡片，拖到 FL 混音台的**目标轨道**上松手。拖动途中可按 `Esc` 取消。

> [!WARNING]
> 加载预设会替换目标轨道的效果链。第一次使用建议先拖到空轨。预设保留效果器顺序、空槽和轨道自身的参数。单独拖入 `.fst` 只替换一条轨道。要保留跨轨连线，请使用下方的「路由组合」。

**只取一条**时，点卡片右下角的文件夹图标，资源管理器或 Finder 会选中这条轨道的 `.fst`。也可以直接从那里拖进 FL。

**保存整套**时，点「导出全部 .fst」，每条轨道各存一份。Windows 默认保存在软件目录下的 `混音台预设/<工程名>/`。macOS 和软件目录不可写的 Windows 安装使用用户目录下的 `FLTransfer/混音台预设/<工程名>/`。重复导出会复用未改动的预设，并保留手动编辑过的文件。

## 路由组合

打开来源工程就能在「混音台」里看到识别出的路由。比如一条 Snare 同时发送到混响和鼓组总线，混响又连到鼓组总线。点 Snare 卡片上的「路由」，会带上这三条轨道、它们的效果器和对应的发送量。

![Windows 路由组合，显示鼓组和贝斯的连线、侧链与所需空轨数](docs/web-routes.png)

- **只取一条信号路径**时，点轨道上的「路由」，查看这条轨道及其下游发送。点「查看整组」可包含共用总线的其他输入轨。
- **复用整组**时，切到「路由组合」。每组按跨轨连线自动归类，共用的返回轨只保留一次。连接到 Master 的普通轨道不会因此全被归为一组。
### Windows 直拖

1. 首次使用，在「混音台 → 路由组合」点 **安装路由助手**。助手是随软件提供的 FL MIDI 控制器脚本，无需安装 MCP。已经显示「路由助手已连接」可跳到第 3 步。
2. 在 FL 里按 `F10`，进入 [MIDI 设置](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/envsettings_midi.htm)，重新扫描设备。选一个空闲的 Input，打开 **Enable**，将 Controller type 设为 **FL Transfer Routes**。没有空闲输入时，可先用 loopMIDI 创建并保持运行一个名为 `FL Transfer` 的端口。回到软件点「重新检测」。
3. 只打开一个目标 FL 窗口，按 `F9` 打开混音台。根据卡片标出的轨数准备连续空轨，按住卡片拖到第一条空轨。例如把 4 轨组合拖到 Insert 8，就会使用 Insert 8–11。**这几条轨道原有的效果链和发送会被替换，请避开 Master 和已有内容的轨道。**
4. 看到起始轨道、跨轨连线数和侧链数后，检查效果链，再自行保存目标工程。助手不自动保存目标文件。若接收不完整，请先检查并撤销已导入的部分，再重试。`Ctrl + L` 可查看日志。

路由直拖使用 [FL 的 MIDI 脚本接口](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/midi_scripting.htm)。单轨 `.fst` 拖放无需安装助手。

<details>
<summary>Windows 实拖验证记录和已测插件</summary>

在 Windows 的 FL Studio 2026（26.2.2.5885）里完成了两轮跨窗口鼠标拖放。每轮都保存工程、退出 FL、重新打开并再次保存。两次读回的效果器状态、轨道参数和发送量均与来源一致，Master 和目标范围外的混音轨保持原样。

| 测试方式 | 实际落点 | 核对结果 |
| --- | --- | --- |
| v1.5.2 发布版，助手接入已有控制器，拖入 Drum mix | 第 8–14 轨 | 11 个效果器、224 个轨道参数、11 条跨轨连线，其中 2 条侧链 |
| 独立助手，未加载 MCP。移走来源 ZIP 后，从收藏连续拖入 3 组 | 第 8–10、11–13、14–15 轨 | 12 个效果器、256 个轨道参数、7 条跨轨连线，其中 3 条侧链 |

第二轮使用带连接灯修复的 v1.5.2 本机副本。实拖覆盖 OTT（VST2）、kHs Delay、kHs Gain、ValhallaSupermassive（VST3）和 Surge XT Effects（CLAP）。另在 FL 中自动导入 9 次，涵盖整组、下游分支和收藏，也测了 OTT（VST3）以及落在最后两条空轨的情况。测试核对的是工程中保存的状态，未比对音频渲染结果。

</details>

助手位于 FL 用户数据目录的 `Settings/Hardware/FLTransfer/device_FLTransfer.py`。如需移除，先在 MIDI 设置中取消该输入的控制器分配，再删除该脚本。安装助手不会修改其他控制器或自行更改 MIDI 分配。

### macOS 预览版的路由

**Mac 路由检查**　把[无音频测试工程](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.0-macos.2/FL-Transfer-Route-Check.flp)拖入 FL Transfer，「混音台 → 路由组合」应显示 **Drum Bus** 和 **Bass Bus** 两组。点 Snare 的「路由」，应能看到 Snare、Room 和 Drum Bus。Mac 版的「效果或路由」也会显示只参与发送、没有效果器的轨道。

在 Mac 上，新建或合并后 Finder 会选中输出文件。请在 FL 里打开这份新文件查看连线。也可将组合卡片上的「拖到 Finder 保存为 .flp」拖到桌面，得到独立工程。要追加到已有工程，请点「合并到工程」。

路由组合保留发送开关、发送量和零发送量的侧链。Mac 合并目标需采用新版 FL 的可扩展混音台格式，版本至少与来源相同，混音轨总数不能超过 500。遇到旧格式时，请先用新版 FL 另存目标工程。组合不包含来源的 Master 效果链、播放列表、自动化或声卡输入输出。

## 素材与收藏

![本地收藏库，按混音台、路由组合、Pattern 和通道筛选](docs/web-favorites.png)

点混音台卡片上的星标保存单轨，点组合页面的星标保存整组。在「我的收藏」里可直接拖出单轨。Windows 还可以按住已收藏的路由组合，直接拖到 FL 的连续空轨上。Pattern 和通道也可以从收藏打开。使用第三方效果器和采样时，目标电脑仍需安装兼容插件并能访问外部采样。

工程库只记录工程路径，打开前会检查原文件。同一工程反复打开不会生成工程副本。收藏会单独存入数据目录下的 `收藏/` 文件夹。常规拖放产生的临时文件会在正常退出时清理。

| 平台 | 设置、工程库与收藏的位置 |
| --- | --- |
| Windows | `FL Transfer.exe` 旁的 `Data/`，移动便携版时请一并带走 |
| macOS | `~/Library/Application Support/FLTransfer/`，替换应用后仍会保留 |

![带音符的 Pattern 和音符缩略图，已多选 Drums 和 Kick](docs/web-patterns.png)

把工程拖进窗口，或按 `Ctrl + O` 打开。ZIP 包中应恰好有一份 `.flp`。工程库会记住在这里打开过的工程和有收藏的工程。

| 想做什么 | 操作 |
| --- | --- |
| 找到一段旋律 | 进入「带音符」，按 `Ctrl + F` 搜索，用卡片上的音符缩略图核对 |
| 拖入单个 Pattern（Windows） | 先在 FL 中保存目标工程。将样式卡片拖到 FL 窗口松手，音符会随对应的音源一起导入 |
| 复用自动化曲线（Windows） | 把「自动化」卡片拖到 FL 通道机架的空白处，或选中后点「发送到 FL」。导入后请重新关联要控制的参数 |
| 复用多个 Pattern | 按住 `Ctrl` 或 `Shift` 逐个点选，再点「发送到 FL」。同一批 Pattern 只加载一次共用的音源 |
| 复制单个采样或乐器 | 将通道卡片拖进 FL 窗口。目标电脑需要能找到相应采样或插件 |
| 合并并保留原文件 | 选择素材，点「合并到工程」，选一份目标 `.flp`。合并结果另存为新文件 |
| 回到常用素材 | 点卡片上的星标，再从「我的收藏」按类别查找并直接复用 |

在素材列表中，`Ctrl + A` 选中当前筛选结果里可用的素材，`Esc` 清除搜索或选择。右上角的圆形按钮可切换**潮汐、暮紫、烟晶**三种配色，下次启动会沿用上次选择。

> [!IMPORTANT]
> Windows 拖入或发送 Pattern 前，工具会让 FL 保存当前目标工程，再读取通道数，确保音符落在对应的音源上。请只开一个接收工程。拖放自动化和混音台单轨不需要保存目标工程。

如果右上角显示「待定位」，点窗口底部的**指定 FL 当前工程的位置**，选择 FL 正在使用的那份 `.flp` 或 `.zip`，再拖一次。程序会检查 FL 的近期工程、常用保存位置及工程专属子目录。遇到多份同名文件，需要你选择当前打开的那份。

## Windows 操作日志

点右上角的**日志**或按 `Ctrl + L`。拖放失败时，也可直接点底部的「查看日志」。

![Windows 操作日志示例，显示一次拖放失败、自动化交接及按操作编号查看记录的入口](docs/windows-logs.png)

1. 点**仅看异常**找到报错，或按工程名、预设名、报错文字搜索。
2. 点右侧的 **#编号**，查看同一次操作的落点识别、目标工程、保存和发送记录。点一条记录可以展开详细内容。
3. **复制**和**导出**只包含筛选出的记录，按时间先后排列。排查较早的问题可以点「打开日志目录」。

窗口显示最近 300 条记录。原始日志保存在程序旁的 `Data/Logs/FL-Transfer.log`，单个文件约 1 MB，连同旧日志最多保留 4 份。目录无法写入时，窗口会提示你在退出前导出。日志只保存在本机，可能包含工程名、文件路径与预设名，分享前请先检查内容。

## 从源码运行

开发环境需要 Python 3.10 或更高版本、Node.js 和 pnpm。以下命令从仓库根目录运行。本次发布使用 Node.js 24 和 pnpm 12。仓库保留源码、测试、构建配置、界面资源和文档，安装包请从 [Releases](https://github.com/wuliluv/fl-transfer/releases) 下载。

### Windows 源码运行

```powershell
python -m pip install -e ".[web,dnd]"
cd webui
pnpm install --frozen-lockfile
pnpm run build
cd ..
python -m fltransfer web
```

源码仓库不包含 `webui/dist`，更新前端后需重新构建。需要采样试听或「Pattern 仅导入 MIDI」时，可用 `python -m fltransfer gui` 或 `"FL Transfer.exe" --classic` 打开[传统窗口](docs/CLASSIC.md)。

### macOS 构建

在对应架构的 Mac 上安装 Python 3.13、Node.js 和 pnpm，从仓库根目录运行以下命令。

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r packaging/requirements-macos.txt
python packaging/build_macos.py
```

脚本会构建前端和 `.app`，打包后再解压，检查签名与架构，并启动应用测试。ZIP、SHA-256 和自检结果在 `release/` 下。也可在 [GitHub Actions](https://github.com/wuliluv/fl-transfer/actions/workflows/tests.yml) 手动运行工作流，同时构建 Apple 芯片和 Intel 两版。

## 命令行

```powershell
# 查看来源工程的通道、采样和 Pattern
python -m fltransfer inspect "A.flp"

# 预览合并结果，不写文件
python -m fltransfer copy --from "A.flp" --to "B.flp" --pattern "Verse" --dry-run

# 将 Pattern 和用到的通道复制到一份新的目标工程
python -m fltransfer copy --from "A.flp" --to "B.flp" --pattern "Verse"

# 将指定通道的音符映射到目标工程里已有的通道
python -m fltransfer copy --from "A.flp" --to "B.flp" --pattern "#1" --map "Serum=808 Kick"
```

默认输出为 `B (transfer).flp`，重名时自动编号。合并要求来源工程为 FL 20 或更新版本、目标工程为 FL 24 或更新版本，且来源版本不高于目标版本。`--keep-routing` 仅保留通道指向的混音台轨道编号。

**当前限制**　合并 Pattern 和通道时不包含混音台效果链，请从「混音台」单独拖入预设或复用路由组合。暂不支持迁移播放列表编排和 Pattern 内的事件自动化。

## 开发与测试

```powershell
python -m unittest discover -s tests
cd webui
pnpm run typecheck
pnpm run build
```

[FL 文件格式笔记](docs/FORMAT.md) · [传统窗口与 Windows 打包](docs/CLASSIC.md) · [液态玻璃组件改动说明](webui/src/liquid/README.md)

## 来源与许可

本项目基于 [LaDoSo/fl-transfer](https://github.com/LaDoSo/fl-transfer)，按 [MIT 许可证](LICENSE) 分发。新版窗口集成了 [kucukkanat/liquid-glass](https://github.com/kucukkanat/liquid-glass) 的 React 组件，并将折射计算改为共享的 WebGL 2 图层，见 [组件许可](webui/public/liquid-glass.LICENSE.txt) 和 [其他第三方许可](packaging/THIRD_PARTY.txt)。

[原作者发布页](https://github.com/LaDoSo/fl-transfer/releases/latest) 和[英文分支](https://github.com/LaDoSo/fl-transfer/tree/en) 提供上游版本。使用本页展示的界面和混音台拖放功能，请按本仓库的[安装说明](#安装与启动)运行。

FL Studio 是 Image-Line 的产品和商标。本项目与 Image-Line 无隶属关系。
