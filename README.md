# FL Transfer

从一个 FL Studio 工程里挑出 **混音台效果链、路由组合、Pattern、自动化、采样或乐器通道**，拖到另一个工程里继续用。来源工程可以是 `.flp` 或 FL Studio 导出的 `.zip`，无需在 FL 里同时打开两个工程。

**Windows 10 / 11 · 64 位**　[下载安装包](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-Setup-1.5.7-x64.exe) · [下载便携版](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-1.5.7-win64.zip) · [版本说明和校验值](https://github.com/wuliluv/fl-transfer/releases/tag/v1.5.7)

**macOS 14 及以上 · 1.5.7**　[Apple 芯片（M 系列）DMG](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-1.5.7-macos-arm64.dmg) · [Intel DMG](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-1.5.7-macos-x86_64.dmg) · [SHA-256 校验值](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/SHA256SUMS-macOS.txt)

[安装与启动](#安装与启动) · [Mac 版](#macos) · [混音台预设](#混音台预设) · [路由组合](#路由组合) · [素材与收藏](#素材与收藏) · [反馈问题](#反馈问题) · [传统窗口](docs/CLASSIC.md) · [命令行](#命令行)

![混音台预设卡片，显示轨道名称、效果器链、槽位和通道数](docs/web-mixer.png)

## 安装与启动

**Windows 和 macOS 1.5.7** 支持把 Layer 直接拖入 FL Studio，连同子通道和原有关联一起复用。单独拖入时不会新建 Pattern。

### Windows

| 版本 | 怎么打开 |
| --- | --- |
| 安装版 | 运行 `FL-Transfer-Setup-1.5.7-x64.exe`，按向导安装。之后从开始菜单打开 **FL Transfer**，也可在安装时勾选桌面快捷方式 |
| 便携版 | 完整解压 ZIP，双击 **`FL Transfer.exe`**。请保留旁边的 `_internal` 文件夹 |

点击标题栏的图钉可切换**窗口置顶**。置顶、玻璃配色和侧栏折叠状态保存在软件目录的 `Data/settings.json`，下次启动自动恢复。

启动时会自动检查 GitHub 正式版，点击标题栏版本号也能手动检查。点「更新」后，程序会下载安装包、校验 SHA-256、覆盖安装并自动重启。下载过程中可以取消。请先完成正在进行的传输。

**从 1.5.5 或 1.5.6 升级时，可直接在应用内点「更新」。** 更早版本请[下载 1.5.7 安装包](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-Setup-1.5.7-x64.exe)覆盖原目录，便携版用户可将新版 ZIP 完整解压到原目录。保留 `Data` 文件夹即可沿用设置、工程库和收藏。

两个版本都自带 Python 和构建好的界面，启动后直接进入液态玻璃窗口。安装版只为当前用户安装，可从 Windows 的「已安装的应用」卸载。程序和安装包尚未做代码签名。

界面使用 Microsoft Edge WebView2。安装程序只在缺少运行时时联网安装。便携版用户可以[从微软获取 WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。

### macOS

在「关于本机」查看芯片。M 系列选择 `arm64`，Intel 选择 `x86_64`。打开对应的 DMG，把 **FL Transfer.app** 拖到「应用程序」，推出磁盘映像后从「应用程序」启动。也可下载 [Apple 芯片 ZIP](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-1.5.7-macos-arm64.zip) 或 [Intel ZIP](https://github.com/wuliluv/fl-transfer/releases/download/v1.5.7/FL-Transfer-1.5.7-macos-x86_64.zip)，用「归档实用工具」解压后拖入同一位置。

升级前退出旧版，再替换应用。设置、工程库和收藏保存在 `~/Library/Application Support/FLTransfer/`。1.5.7 会自动检查适合本机芯片的正式版，点更新提示可前往 GitHub 下载新版。

> [!IMPORTANT]
> Mac 版使用本地临时签名，未使用 Apple Developer ID 签名，也未经过 Apple 公证。首次打开时，macOS 可能会拦截应用。

![Intel Mac 上运行的 FL Transfer 1.5.7，显示混音台预设和路由组合](docs/mac-mixer.png)

- 按 `⌘O` 打开工程，`⌘F` 搜索，`⌘A` 全选素材，`⌘L` 查看日志。下文的 `Ctrl` 快捷键在 Mac 上对应 `⌘`。
- **Pattern 连同音源一起拖**时，先在 FL 中按 `⌘S`，点 FL Transfer 上方「关联目标」，选择刚保存的目标工程。卡片显示「带音源 .fst」后，拖到目标通道机架的空白处。增加或删除通道后请再次保存，切换目标工程时请重新关联。
- **单独拖入 Layer** 时，同样先按 `⌘S` 并关联目标，再将 Layer 卡片拖到通道机架的空白处。每次拖入后，再次拖入 Layer 或带音源的 Pattern 前，请先在 FL 按 `⌘S`，让工具读到最新的通道数。
- **只取音符**时，未关联目标可直接拖，已关联时按住 `⌥` 拖。单通道使用 `.fsc`，可放到钢琴卷帘窗，多通道使用分轨 `.mid`。两者都不带音源。
- **采样器、乐器和自动化**默认拖出通道预设。按住 `⌥` 拖动音频卡片可取出原始采样。拖放本身无需辅助功能权限。
- 如果 FL 没有接收混音台单轨，点预设卡片的文件夹图标，在 Finder 里定位 `.fst`，再从 Finder 拖入 FL。
- 使用「发送到 FL」需要在「系统设置 → 隐私与安全性 → 辅助功能」授权。也可以用「合并到工程」生成独立的工程副本。

[两种芯片的原生测试](https://github.com/wuliluv/fl-transfer/actions/runs/53099521982) 已验证 DMG 挂载、应用启动、拖放文件生成、Layer 关联、自动化预设、CoreMIDI 端口和收藏回读。测试机没有安装 FL Studio，尚未验证新版在 Mac 版 FL Studio 中实际接收拖放和恢复路由的效果。建议先用测试工程试拖。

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

1. **Windows 1.5.6 起**，打开 FL Transfer 会自动准备路由助手。FL 已运行时自动连接，否则等待 FL 启动。无需安装 MCP，也不用在控制器下拉列表里查找脚本。
2. 首次使用时，如果「混音台 → 路由组合」提示缺少虚拟 MIDI 输入，点 **安装 loopMIDI** 并完成原厂安装向导。软件会准备专用的 `FL Transfer` 输入，选择空闲端口号。如果已有 loopMIDI 正在服务其他设备，请按提示在空闲时从托盘退出一次，或自行添加同名端口。首次安装时 FL 若已打开且没加载脚本，先刷新 MIDI 设备列表，必要时保存工程并重启一次 FL。
3. 只打开一个目标 FL 窗口，按 `F9` 打开混音台。根据卡片标出的轨数准备连续空轨，按住卡片拖到第一条空轨。例如把 4 轨组合拖到 Insert 8，就会使用 Insert 8–11。**这几条轨道原有的效果链和发送会被替换，请避开 Master 和已有内容的轨道。**
4. 看到起始轨道、跨轨连线数和侧链数后，检查效果链，再自行保存目标工程。助手不自动保存目标文件。若接收不完整，请先检查并撤销已导入的部分，再重试。

路由直拖使用 [FL 的 MIDI 脚本接口](https://www.image-line.com/fl-studio-learning/fl-studio-online-manual/html/midi_scripting.htm)。单轨 `.fst` 拖放无需安装助手。

在 Windows 的 FL Studio 26.2.2.5885 上已实测整组和收藏直拖。使用第三方效果器时，目标电脑也需要装好相应的插件。

关闭 FL Transfer 后，助手停止处理路由，释放由本次会话独占的输入。应用不会关闭 FL 或用户原先运行的 loopMIDI。脚本和专用输入配置保留供下次使用。脚本位于 FL 用户数据目录下的 `Settings/Hardware/FLTransfer/device_FLTransfer.py`，不会改写其他控制器脚本或占用键盘。

### macOS 路由

**直接拖入路由组合（实验性）**

1. 启动 FL Transfer 和 FL Studio。助手通过系统的 CoreMIDI 创建专用输入，退出 FL Transfer 后会释放该输入。无需安装 loopMIDI 或 MCP。
2. 如果助手未连接，请在 FL 的 MIDI 设置里刷新设备，启用输入 `FL Transfer`，控制器类型选 `FL Transfer Routes`。找不到脚本时，先保存工程，再重启 FL。
3. 只打开一个目标工程，在「混音台 → 路由组合」按住「拖入 FL 混音台」，拖到一组连续空轨中的第一轨。**请避开 Master 和已有内容的轨道，导入会替换这些轨道的效果链和发送。** 检查连线与发送量后再保存。

**不用助手导出工程**　将组合卡片上的「拖到 Finder 保存为 .flp」拖到桌面，可得到独立工程。也可以点「新建工程」或「合并到工程」，然后在 FL 里打开 Finder 选中的新文件查看连线。

路由组合保留发送开关、发送量和零发送量的侧链。Mac 合并目标需采用新版 FL 的可扩展混音台格式，版本至少与来源相同，混音轨总数不能超过 500。遇到旧格式时，请先用新版 FL 另存目标工程。组合不包含来源的 Master 效果链、播放列表、自动化或声卡输入输出。

## 素材与收藏

![本地收藏库，按混音台、路由组合、Pattern 和通道筛选](docs/web-favorites.png)

点混音台卡片上的星标保存单轨，点组合页面的星标保存整组。在「我的收藏」里可直接拖出单轨。要拖出已收藏的路由组合，Windows 上按住组合卡片，Mac 上按住「拖到 FL」，再拖到 FL 的连续空轨上。Pattern 和通道也可以从收藏打开。使用第三方效果器和采样时，目标电脑仍需安装兼容插件并能访问外部采样。

工程库只记录工程路径，打开前会检查原文件。同一工程反复打开不会生成工程副本。收藏会单独存入数据目录下的 `收藏/` 文件夹。常规拖放产生的临时文件会在正常退出时清理。

| 平台 | 设置、工程库与收藏的位置 |
| --- | --- |
| Windows | `FL Transfer.exe` 旁的 `Data/`，移动便携版时请一并带走 |
| macOS | `~/Library/Application Support/FLTransfer/`，替换应用后仍会保留 |

![带音符的 Pattern 和音符缩略图，已多选 Drums 和 Kick](docs/web-patterns.png)

把工程拖进窗口，或按 `Ctrl + O` 打开。ZIP 包中应恰好有一份 `.flp`。工程库会记住在这里打开过的工程和有收藏的工程。

| 想做什么 | 操作 |
| --- | --- |
| 试听采样或音频片段 | 在「全部素材」里单击波形播放，再点一次停止。点名称或底部信息仍可选中卡片，按住波形仍可拖动。支持直接试听 ZIP 里的音频，悬停在「未找到采样」上可查看原因和原路径 |
| 找到一段旋律 | 进入「带音符」，按 `Ctrl + F` 搜索，用卡片上的音符缩略图核对 |
| 拖入单个 Pattern（Windows） | 先在 FL 中保存目标工程。将样式卡片拖到 FL 窗口松手，音符会随对应的音源一起导入 |
| 单独拖入 Layer（1.5.7 起） | 在「全部素材」或「不带音符」里搜 Layer 名或子通道名。Mac 上先[关联目标工程](#macos)。将 Layer 卡片拖进 FL，子通道和关联会一起导入，不会新建 Pattern。多选后点「发送到 FL」，共用的子通道只加载一次 |
| 复用自动化曲线 | 从卡片上的曲线缩略图和控制点数量找到对应片段，把「自动化」卡片拖到 FL 通道机架的空白处，或选中后点「发送到 FL」。导入后请重新关联要控制的参数 |
| 复用多个 Pattern | 按住 `Ctrl` 或 `Shift` 逐个点选，再点「发送到 FL」。同一批 Pattern 只加载一次共用的音源 |
| 复制单个采样或乐器 | 将通道卡片拖进 FL 窗口。目标电脑需要能找到相应采样或插件 |
| 合并并保留原文件 | 选择素材，点「合并到工程」，选一份目标 `.flp`。合并结果另存为新文件 |
| 回到常用素材 | 点卡片上的星标，再从「我的收藏」按类别查找并直接复用 |

![按 Layer 搜索并选中 Piano Layer 和 Lead Layer，两者共用 Air Pad](docs/web-layer.png)

示例中的 Piano Layer 和 Lead Layer 都使用 Air Pad。一起发送时，FL 只会新增一个 Air Pad 通道，两个 Layer 都会关联到它。空 Layer、缺失子通道或嵌套其他 Layer 时暂不支持单独拖入。

![自动化卡片上的曲线缩略图和控制点数量](docs/web-automation.png)

缩略图用于辨认曲线，复杂的弯曲和振荡会简化显示。拖放时保留原始自动化数据。

在素材列表中，`Ctrl + A` 选中当前筛选结果里可用的素材，`Esc` 清除搜索或选择。右上角的圆形按钮可切换**潮汐、暮紫、烟晶**三种配色，下次启动会沿用上次选择。

> [!IMPORTANT]
> Windows 拖入或发送 Pattern、Layer 前，工具会让 FL 保存当前目标工程，再读取通道数，确保音符和 Layer 关联指向正确的通道。请只开一个接收工程。拖放自动化和混音台单轨不需要保存目标工程。

如果右上角显示「待定位」，点窗口底部的**指定 FL 当前工程的位置**，选择 FL 正在使用的那份 `.flp` 或 `.zip`，再拖一次。程序会检查 FL 的近期工程、常用保存位置及工程专属子目录。遇到多份同名文件，需要你选择当前打开的那份。

## 反馈问题

遇到问题时，点右上角「日志 → 导出」，检查并隐去私人路径后，附上日志到 [GitHub 提交 Issue](https://github.com/wuliluv/fl-transfer/issues/new)。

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

源码仓库不包含 `webui/dist`，更新前端后需重新构建。需要「Pattern 仅导入 MIDI」时，可用 `python -m fltransfer gui` 或 `"FL Transfer.exe" --classic` 打开[传统窗口](docs/CLASSIC.md)。

### macOS 构建

在对应架构的 Mac 上安装 Python 3.13、Node.js 和 pnpm，从仓库根目录运行以下命令。

```sh
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r packaging/requirements-macos.txt
python packaging/build_macos.py
```

脚本会构建前端和 `.app`，挂载 DMG、解压 ZIP，检查签名与架构，并启动应用测试。DMG、ZIP、SHA-256 和自检结果在 `release/` 下。也可在 [GitHub Actions](https://github.com/wuliluv/fl-transfer/actions/workflows/tests.yml) 手动运行工作流，同时构建 Apple 芯片和 Intel 两版。[macOS 1.5.7 构建源码](https://github.com/wuliluv/fl-transfer/tree/8a947e41ab76ab3ef6792cdccbf021eb81baf8f7) 包含 Windows 版发布后补充的 Mac 适配。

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
