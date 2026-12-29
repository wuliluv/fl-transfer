# FL Transfer

从一个 FL Studio 工程里挑出 **混音台效果链、Pattern、采样或乐器通道**，拖到另一个工程里继续用。来源工程可以是 `.flp` 或 FL Studio 导出的 `.zip`，无需在 FL 里同时打开两个工程。

**Windows 10 / 11 · 64 位**　[下载安装包](https://github.com/wuliluv/fl-transfer/releases/download/v1.4.0/FL-Transfer-Setup-1.4.0-x64.exe) · [下载便携版](https://github.com/wuliluv/fl-transfer/releases/download/v1.4.0/FL-Transfer-1.4.0-win64.zip) · [版本说明和校验值](https://github.com/wuliluv/fl-transfer/releases/tag/v1.4.0)

[安装与启动](#安装与启动) · [混音台预设](#混音台预设) · [素材与收藏](#素材与收藏) · [传统窗口](docs/CLASSIC.md) · [命令行](#命令行)

![混音台预设卡片，显示轨道名称、效果器链、槽位和通道数](docs/web-mixer.png)

## 安装与启动

| 版本 | 怎么打开 |
| --- | --- |
| 安装版 | 运行 `FL-Transfer-Setup-1.4.0-x64.exe`，按向导安装。之后从开始菜单打开 **FL Transfer**，也可在安装时勾选桌面快捷方式 |
| 便携版 | 完整解压 ZIP，双击 **`FL Transfer.exe`**。请保留旁边的 `_internal` 文件夹 |

两个版本都自带 Python 和构建好的界面，启动后直接进入液态玻璃窗口。安装版只为当前用户安装，可从 Windows 的「已安装的应用」卸载。程序和安装包尚未做代码签名。

界面使用 Microsoft Edge WebView2。安装程序只在缺少运行时时联网安装。便携版用户可以[从微软获取 WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。本版暂不支持 macOS。

**v1.4.0 的界面更新**　混音台和素材卡片共用一层玻璃折射，滚动时只绘制屏幕内的卡片边缘。波形和音符缩略图接近可见区域才加载。侧栏隐藏了横向、纵向滚动条，小窗口仍可用滚轮浏览。

## 混音台预设

想复用旧工程里 Kick 轨的 EQ 和限幅器，可以直接把整条效果链拖到新工程的鼓轨上。

1. 在 FL Studio 里打开**目标工程**，让混音台的目标轨道露在 FL Transfer 窗口旁边。
2. 在 FL Transfer 里打开**来源工程**，点左侧「混音台」。输入轨道编号、名称、效果器名或槽位别名即可筛选。切到「全部轨道」可查看空轨。
3. 按住预设卡片，拖到 FL 混音台的**目标轨道**上松手。拖动途中可按 `Esc` 取消。

> [!WARNING]
> 加载预设会替换目标轨道的效果链。第一次使用建议先拖到空轨。预设保留效果器顺序、空槽和轨道自身的参数。跨轨发送与声卡输入输出需要在目标工程里重新设置。

**只取一条**时，点卡片右下角的文件夹图标，资源管理器会选中这条轨道的 `.fst`。也可以直接从那里拖进 FL。

**保存整套**时，点「导出全部 .fst」，每条轨道各存一份，默认位置为软件目录下的 `混音台预设/<工程名>/`。软件目录不可写时，改存到用户目录下的 `FLTransfer\混音台预设`。重复导出会复用未改动的预设，并保留手动编辑过的文件。

## 素材与收藏

![带音符的 Pattern 和音符缩略图，已多选 Drums 和 Kick](docs/web-patterns.png)

把工程拖进窗口，或按 `Ctrl + O` 打开。ZIP 包中应恰好有一份 `.flp`。工程库会记住在这里打开过的工程和有收藏的工程。

| 想做什么 | 操作 |
| --- | --- |
| 找到一段旋律 | 进入「带音符」，按 `Ctrl + F` 搜索，用卡片上的音符缩略图核对 |
| 复用多个 Pattern | 按住 `Ctrl` 或 `Shift` 逐个点选，再点「发送到 FL」。同一批 Pattern 只加载一次共用的音源 |
| 复制单个采样或乐器 | 将通道卡片拖进 FL 窗口。目标电脑需要能找到相应采样或插件 |
| 合并并保留原文件 | 选择素材，点「合并到工程」，选一份目标 `.flp`。合并结果另存为新文件 |
| 回到常用素材 | 点卡片上的星标。以后从「我的收藏」打开，会跳回来源工程里的对应卡片 |

在素材列表中，`Ctrl + A` 选中当前筛选结果里可用的素材，`Esc` 清除搜索或选择。右上角的圆形按钮可切换**潮汐、暮紫、烟晶**三种配色，下次启动会沿用上次选择。

> [!IMPORTANT]
> 发送 Pattern 前，工具会让 FL 保存当前目标工程，再读取通道数，确保音符落在对应的音源上。新工程请先在 FL 中保存一次。拖放混音台预设不会触发这一步。

## 从源码运行

开发环境需要 Python 3.10 或更高版本、Node.js 和 pnpm。以下命令从仓库根目录运行。本次发布使用 Node.js 24 和 pnpm 12。

```powershell
python -m pip install -e ".[web]"
cd webui
pnpm install --frozen-lockfile
pnpm run build
cd ..
python -m fltransfer web
```

源码仓库不包含 `webui/dist`，更新前端后需重新构建。需要采样试听或「Pattern 仅导入 MIDI」时，可用 `python -m fltransfer gui` 或 `"FL Transfer.exe" --classic` 打开[传统窗口](docs/CLASSIC.md)。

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

**当前限制**　工程文件合并不包含混音台效果链，迁移效果链请用上面的预设拖放功能。暂不支持迁移播放列表编排和 Pattern 内的事件自动化。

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
