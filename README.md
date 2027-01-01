<div align="center">

<img src="assets/MAAXXL.png" width="176" height="176" alt="MAAXXL 灰猫图标">

# MAAXXL

**《XXL WOOFIA》非官方日常助手**

用 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 识别游戏画面，通过 Android ADB 完成日常、打工排班、市集购物与推图。

[**下载发行包**](https://github.com/Higanoneko/MAAXXL/releases) · [使用说明](docs/zh_cn/usage.md) · [任务清单](docs/zh_cn/tasks.md) · [开发指南](docs/zh_cn/development.md) · [问题反馈](https://github.com/Higanoneko/MAAXXL/issues/new/choose)

[![构建检查](https://github.com/Higanoneko/MAAXXL/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/Higanoneko/MAAXXL/actions/workflows/check.yml)
[![发行版本](https://img.shields.io/github/v/release/Higanoneko/MAAXXL?include_prereleases&label=Release)](https://github.com/Higanoneko/MAAXXL/releases)
[![MIT 许可](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![总下载量](https://img.shields.io/github/downloads/Higanoneko/MAAXXL/total?style=social)](https://github.com/Higanoneko/MAAXXL/releases)
[![GitHub Stars](https://img.shields.io/github/stars/Higanoneko/MAAXXL?style=social)](https://github.com/Higanoneko/MAAXXL/stargazers)

简体中文 · 繁體中文 · English · 日本語 · 한국어

</div>

## 快速开始

**Windows x64 推荐使用 MXU。** 在 [Releases](https://github.com/Higanoneko/MAAXXL/releases/latest) 选择以 `-MXU.zip` 结尾的包，例如 [MAAXXL-win-x86_64-v1.0.0-MXU.zip](https://github.com/Higanoneko/MAAXXL/releases/download/v1.0.0/MAAXXL-win-x86_64-v1.0.0-MXU.zip)。完整解压到新目录，进入 `MAAXXL` 文件夹运行 `MAAXXL.exe`。包内已有 Python、识别模型和助手程序，无需另装 Python 或 .NET。系统需要 [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/)。

1. 打开《XXL WOOFIA》官服，核对账号。模拟器使用 **9∶16 竖屏**，推荐 1080 × 1920，开启 ADB。
2. 启动 MAAXXL，按引导选择设备。也可以点「跳过」后自行设置。多开时请核对实例，同一实例只运行一个控制器。
3. 第一次先到游戏主页，单独运行「领取邮件」。确认识别正常后再选预设，检查每项任务的勾选状态和资源消耗。

> [!WARNING]
> **「日常」和「日常Lite」都会刷活动、购物和捐赠，可能消耗虹石、体力、票券与许愿星。** 两者默认关闭游戏和当前模拟器。要保留模拟器，请在队尾「关闭游戏」中取消「关闭模拟器」。
>
> 每日市集只想领免费商品时，请同时关闭「购买金币商品」和「购买打折商品」。连续刷新即使没找到目标也会用券，请先检查[市集保留量](docs/zh_cn/markets.md)。

<details>
<summary>其他系统、校验与旧版升级</summary>

| 发行包 | 使用方式 |
| --- | --- |
| MFA（Windows、Linux、macOS） | 选择系统和 CPU 架构匹配的 `-MFA.zip`，例如 `MAAXXL-win-x86_64-v1.0.0-MFA.zip`。安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 和 [.NET 10](https://dotnet.microsoft.com/download/dotnet/10.0)（Windows 选 Desktop Runtime，其他系统选 Runtime）。启动 `MFAAvalonia.exe` 或 `./MFAAvalonia`，选择同目录的 `interface.json`。首次启动 Agent 需要联网 |
| Android 集成包 | 提供原生库与资源，需要能运行 Python Agent 的宿主，无法直接作为 APK 安装 |

在 Windows 上，打开下载目录中的 PowerShell，运行以下命令。将输出的哈希值与发行附件 `SHA256SUMS` 中同名文件的值对照。

```powershell
Get-FileHash .\MAAXXL-win-x86_64-v1.0.0-MXU.zip -Algorithm SHA256
```

MAAXXL 目前需要手动更新。先备份 `config` 和 `userdata`，从 [Releases](https://github.com/Higanoneko/MAAXXL/releases/latest) 下载同一系统、架构和客户端的新版，解压到新目录。旧队列请按[迁移清单](docs/zh_cn/tasks.md#旧队列迁移)逐项复核，尤其是主线刷取场数、用药开关和队尾操作。XXL 碎片需要在购物与刷碎片任务中分别重新勾选角色。

</details>

## 功能列表

1.0 版共 **9 组、30 个任务**。可按需添加单项，或在 MXU 首次启动时创建的四个标签页中调整队列。

| 预设 | 项数 | 包含的任务 |
| --- | ---: | --- |
| 日常 | 16 | 登录、邮件、免费单抽、培欲、领取体力和每日任务体力、工坊、健身、活动刷取、打工、公会、三个市集、领奖和关闭游戏 |
| 日常Lite | 14 | 跳过观光工坊和健身中心，保留其他日常任务 |
| 推图 | 6 | 秘境、全能试炼、集结之塔、主线、活动、连续推关 |
| 特殊功能 | 6 | 自动抽取 XP 卡、碎片市集刷碎片、每日市集刷商品、活动市集购物、限时金酒铃、赠送许愿碎片。后两项默认未勾选 |

### 自动打工

先领取报酬，再读取整张打工列表。普通账号默认分成 **5 + 5**，商务护照生效时分成 **6 + 6**。助手会比较两班的奖励和伙伴加成，优先考虑特卖型录、观光工坊入场券和征才广告，派遣前逐队核对条件。

每次运行只派当前班。上一班还有人在岗时只收报酬，等全员收工后再运行一次即可。助手会按当时能识别的条件和可见伙伴重新排班，最多查看 8 排候选。也可改为固定在岗数量，或用「全打工」执行游戏内的一键派遣。详见[排班与加成计算](docs/zh_cn/development.md#打工编队与验证)。

### 其他常用功能

- **日常培欲**默认领取产出、补空舱并使用一次 PLAY。单独运行「自动抽取 XP 卡」前请打开目标舱室，该任务可能用完紫券。想保留紫券，请关闭「允许紫券兑换」。
- **市集**支持按商品、角色图标和价值档选择。打工市集按最大可购数量兑换，默认不预留贴纸。活动市集可按优先级购物和兑换余币。限时金酒铃默认只选免费档。
- **刷取**可指定主线章节、难度和关卡，也可从准备页重复刷当前关。默认优先速通，缺票后逐场战斗。想限制体力消耗，请先填场数。
- **推图**遇到剧情可自动跳过，战斗取得三星才继续。体力药剂默认关闭。逐场战斗前请先在游戏中设置队伍和自动战斗。
- 刷关前可单独运行**领取每日任务体力**。队尾统一检查日常、周常、活跃宝箱、里程碑、已激活月卡和活动任务奖励。

## 使用说明

- [首次运行与各项设置](docs/zh_cn/usage.md)涵盖起始画面、队伍准备、消耗与停止条件。
- [完整任务清单](docs/zh_cn/tasks.md)列出选项默认值和已验证范围。安装目录里的 `PIPELINES.html` 支持离线搜索五种语言的任务说明。
- [市集设置](docs/zh_cn/markets.md)说明商品名单、刷新券、兑换和保留量。[队尾操作](docs/zh_cn/emulators.md)说明支持的模拟器与多开时的关闭范围。
- 遇到异常可[提交反馈](https://github.com/Higanoneko/MAAXXL/issues/new/choose)，请附上版本、客户端、游戏语言、任务选项和停留画面。MXU 可在「系统与日志」导出日志，Agent 记录在 `debug/agent.log`。分享前请遮盖账号、昵称和设备地址。

## 开发相关

[ProjectInterface V2](assets/interface.json) 定义任务和选项，[Pipeline](assets/resource/base/pipeline) 负责页面跳转与操作，[Python Agent](agent) 处理复杂识别、商品规则和打工排班。

请从[开发指南](docs/zh_cn/development.md)开始。全新克隆可以直接使用公开样本完成[离线检查](docs/zh_cn/development.md#无设备检查)。贡献代码时请说明改动影响的任务、默认值和验证范围。

[持续集成](.github/workflows/check.yml) · [Windows MXU 构建](.github/workflows/mxu.yml) · [发行流程](.github/workflows/release.yml)

## 鸣谢

- [MaaFramework](https://github.com/MaaXYZ/MaaFramework)、[MaaCommonAssets](https://github.com/MaaXYZ/MaaCommonAssets) 与 [MaaPracticeBoilerplate](https://github.com/MaaXYZ/MaaPracticeBoilerplate) 提供自动化框架、OCR 模型和项目模板。
- [MXU](https://github.com/MaaXYZ/MXU) 与 [MFA（MFAAvalonia）](https://github.com/MaaXYZ/MFAAvalonia) 提供桌面客户端。
- [M9A](https://github.com/MAA1999/M9A) 为本项目的构建流程和文档组织提供了参考。感谢提供反馈、复现步骤和测试记录的玩家。

## 许可与声明

MAAXXL 原创代码使用 [MIT 许可](LICENSE)。客户端、框架和模型遵循各自许可，详见[第三方组件与源码](licenses/SOURCES.md)。

本项目与游戏官方无隶属关系，游戏名称与素材归原权利人所有。自动化可能影响账号和游戏资源，请遵守游戏规则，运行前确认队列与选项。
