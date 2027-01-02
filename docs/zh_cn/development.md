# 开发指南

MAAXXL 使用 MaaFramework ProjectInterface V2。游戏包名为 `com.nightfun.xxlwoofia`，当前支持官服、桌面 ADB 和 Android 原生控制器，采用 9∶16 竖屏。图像坐标按短边 720 缩放到 720×1280。

## 目录

| 路径 | 职责 |
| --- | --- |
| [assets/interface.json](../../assets/interface.json) | 分组、任务入口、选项、默认值和预设 |
| [assets/i18n](../../assets/i18n) | 客户端五语文案 |
| [assets/resource/base](../../assets/resource/base) | Pipeline、图标、识别词表和 OCR 模型 |
| [agent](../../agent) | 自定义动作及识别，按业务模块组织 |
| [tools](../../tools) | 校验与设备命令。采集、量取、回放、发布分别放在 `capture`、`measure`、`replay` 和 `release`。命令行与离线回放共用[节点报告](../../tools/node_reports.py)统计出击、扫荡、领奖和转场 |
| [tests](../../tests) | 按 `battle`、`daily`、`market`、`work`、`runtime`、`resources` 和 `release` 分组，公开测试数据在 `fixtures` |
| [任务清单](tasks.md) | 从 PI 和[验证说明](../../tools/catalog/validation.json)生成，包含入口、默认值及实测范围 |

[模板读取](../../agent/utils/images.py)统一通过文件字节解码，避免 Windows 下的中文目录和重音文件名导致识别失败。默认返回 BGR，依赖透明掩码的素材保留 alpha。缺失或损坏的必需模板会报告具体路径。

[单场战斗与试炼预览](../../tests/fixtures/battle)只供内存控制器回放。[量取参数](../../tools/measure/data)仅在复核实拍时加载，不能覆盖现有节点或添加动作。用 `.venv/Scripts/python.exe -m tools.measure.quest_audit --activity` 可在本机核对日周活跃度的历史画面。这些资源和只读诊断均不进入发行包。

## 初始化与构建

在仓库根目录执行。需要 Git、uv、Node.js 24 和 npm。源码检查使用 Python 3.12 或 3.14。下面以 Windows PowerShell 和 MXU 使用的 64 位 CPython 3.14 为例。

```powershell
git -c core.autocrlf=false submodule update --init assets/MaaCommonAssets
uv sync --locked --python 3.14
npm ci
.venv\Scripts\python.exe tools/configure.py
```

普通开发使用仓库锁文件。更新依赖时运行 `.venv/Scripts/python.exe tools/maafw_release.py sync`。默认打包和 CI 都解析最新已公开的 MaaFramework，包括预发布版。构建时用 `sync --export <目录>` 保存本次的 `maafw.json` 和 `uv.lock`，Python 绑定与各平台 SDK 同步，下载后验证 SHA-256。上游尚未提供匹配的 Python 包或 SDK 时停止构建。见[依赖解析](../../tools/maafw_release.py)。

### Windows x64 MXU

首次构建需要联网。准备带开发用头文件和导入库的 CPython、Visual Studio 2022 或 2026 的 x64 C++ 生成工具和 Windows SDK、CMake、Rust MSVC 工具链、Corepack 或 pnpm 10.28.0，以及用于检查界面的 Microsoft Edge。请给源码与临时构建目录预留磁盘空间，建议使用较短的工作路径。

```powershell
$env:MAAXXL_CHECK_ONBOARDING = '1'
.venv\Scripts\python.exe tools/package_local_mxu.py --zip --version v1.1.0 --fresh-dir dist/v1.1.0/MAAXXL
```

- [原生构建](../../tools/release/native.py)按固定提交拉取 [MXU](../../tools/release/client.py) 和 [OpenCV](../../tools/release/vision.py)。MXU 应用[项目补丁](../../tools/release/mxu.patch)，保留五语引导和「跳过」。OpenCV 构建核心、图像处理、PNG 和 Python 绑定。Agent 新增图像格式或使用其他 OpenCV 模块时，要同步修改配方并用包内解释器回放。
- 两个组件分别在 `deps/portable/` 下缓存。缓存身份包括上游提交、补丁、构建代码和适用的 Python / NumPy ABI。命令 `.venv/Scripts/python.exe -m tools.release.native --offline` 可校验已有缓存。设置 `MAAXXL_CHECK_ONBOARDING=1` 后，**重编 MXU 时**还会运行[九种引导情形](../../tests/release/onboarding.mjs)。需要重新测试引导时可直接对已应用补丁、已完成前端构建的 MXU 源码运行 `node tests/release/onboarding.mjs <MXU目录>`。
- [打包脚本](../../tools/package_local_mxu.py)据锁文件筛选[运行依赖](../../tools/release/runtime.py)，使用[资源脚本](../../tools/brand_windows.mjs)写入十档图标。归档前从独立解释器读入模板、核对框架符号、加载资源并连接 Agent。正式 ZIP 和同名 `.sha256` 位于目标目录的上一级。
- 两种 Windows 客户端共用[启动器打包逻辑](../../tools/release/windows.py)。在 `npm ci` 后打包，脚本从 `pyproject.toml` 读取项目作者，写入启动器的 `CompanyName`，再核对版本、程序段和附加数据。MFAAvalonia 的 DLL、产品名和版权保持原样。项目「关于」页读取 `interface.json` 的 `contact`，五种译文都必须指向同一作者。
- 加 `--offline` 复用已同步的依赖和两个原生缓存，仍会校验版本和文件摘要。`--fresh-dir` 要求新目录。省略该参数时更新 `debug/MAAXXL-local` 中由脚本管理的文件，需先退出该副本并备份配置。省略 `--version` 时 ZIP 使用本地测试名。

### 按发布包复核

```powershell
# 包内手册的五语检索、图标和离线加载。输出目录须尚未创建。
node tools/check_package_guide.mjs dist/v1.1.0/MAAXXL debug/guide-v1
# 已有包含 v2.5.3 的本地 MXU 仓库时可直接指定其路径
git clone --depth 1 --branch v2.5.3 --no-checkout https://github.com/MaaXYZ/MXU.git .gate-mxu
.venv\Scripts\python.exe tools/check_mxu_options.py .gate-mxu --package dist/v1.1.0/MAAXXL
node tools/check_mxu_panel.mjs .gate-mxu dist/v1.1.0/MAAXXL debug/panel-v1
.venv\Scripts\python.exe tools/check_packaged_goal.py --package dist/v1.1.0/MAAXXL --mxu-source .gate-mxu --all-entries --out debug/entries-v1.json
```

手册和任务面板用 Edge 测试，选项覆盖用框架逐项解析。最后一条需要本机实拍，会验证旁边的 ZIP 和校验文件，解压后只与内存控制器交互。单测打工可把 `--mxu-source .gate-mxu --all-entries` 换成 `--work-only`。通用桌面包用 `.venv/Scripts/python.exe tools/verify_install.py <安装目录>` 从独立环境检查框架与 Agent。

### GitHub Actions 与版本

1. [check](../../.github/workflows/check.yml) 检查主分支、PR 和手动构建。Linux 执行引用、Schema、Maa Tools、公开测试、PI、清单及已安装 Agent 检查。涉及打包、资源或业务逻辑的变更还运行 [Windows MXU](../../.github/workflows/mxu.yml) 构建和离线界面测试。
2. 修改 `assets/interface.json`、`pyproject.toml` 和 `uv.lock` 中的项目版本，准备 `.github/release-notes/<版本标签>.md`。先手动触发 [Release](../../.github/workflows/release.yml) 演练，核对 12 个桌面 ZIP 和 3 个 Android APK。Windows、macOS 和 Linux 的 x86_64、aarch64 均有 MXU 和 MFA。[桌面文件名](../../tools/release/__init__.py)包含系统、架构、版本和客户端。[Android 文件名](../../tools/android/__init__.py)使用 arm64-v8a、x86_64 或 universal。
3. 演练只生成 Actions 产物。推送与源码版本相同的 `v*` 标签才会公开发布。资源检查作业只把项目实际使用的 OCR 模型、字典和说明作为 `ocr-models` 传给各平台，避免重复拉取整个模型子模块。各包共用同一份 MaaFramework 清单，MFA 版还同步 MFAAvalonia 的公开稳定版和校验值。[分发校验器](../../tools/verify_release.py) 检查启动器和原生框架的 CPU、作者、图标、文件权限、资源和 Agent，核对 Android 项目、签名及三包版本号，再生成 `SHA256SUMS`。只有最后的发布作业有写入权限。

#### 其他 MXU 目标

所有 MXU 客户端均由固定的 v2.5.3 提交和同一份源代码补丁构建。在干净的 MXU 源码副本上执行 `python -m tools.release.client <源码目录> <客户端输出目录>`。Windows ARM64 需添加 `--target aarch64-pc-windows-msvc`。除 Windows x64 的内置 Python 包外，使用 `python tools/install.py <版本> <系统> <架构> --client MXU --frontend <客户端输出目录> --build <framework-inputs 目录> --archive-dir dist` 组装。Linux 和 macOS 分架构在原生 Runner 加载 SDK、资源并启动 Agent。Windows ARM64 从 x64 交叉编译，Agent 通过 uv 使用 x64 的 Python 和 OpenCV。macOS 为临时签名，不含 Apple 公证。

#### Android APK

[Android 工作流](../../.github/workflows/android.yml) 也可独立手动执行。使用 [MaaFwApp 配置](../../tools/android/profile.yaml) 和项目专用的应用标识 `io.github.higanoneko.maaxxl`，Android 版本号取主项目提交计数。Python、NumPy 和 OpenCV 随包提供，MaaFramework 绑定和原生库来自同一份构建清单。手机 PI 保留原有任务，只把队尾操作缩小到原生控制器的关闭游戏。全屏预览跟随虚拟屏方向，退出时恢复原方向。打包后会检查 APK 中实际编入的 720×1280 和 1080×1920 两档竖屏预设。更新源默认为本仓库的 GitHub Releases。未配置 Mirror酱资源 ID。

签名作业只下载未签名 APK，使用 Actions Secrets `ANDROID_KEYSTORE_BASE64`（PKCS12）和 `ANDROID_KEYSTORE_PASSWORD`，别名为 `maaxxl`。更新沿用同一密钥。发行证书的公开 SHA-256 见 [CERT_SHA256](../../tools/android/__init__.py)。CI 临时模拟器验证 x86_64 版安装、启动、图像解码及 Agent 握手。没有测试游戏交互或 root、Shizuku 授权。

本地复核整套附件用 `python -m tools.verify_release <附件目录> <版本> --build <framework-inputs 目录> --tools <Android SDK/build-tools/36.0.0 目录>`，需先初始化子模块、安装 `tools/requirements.txt` 并让 JDK 可用。

CI 将提交时间传给 `SOURCE_DATE_EPOCH`，统一发行 ZIP 和 MXU 内嵌 Python 标准库 ZIP 的时间戳。相同版本的工具、原生组件、模型、源码和依赖快照重打包时，可以逐字节比较。要在本机复核，请在运行打包命令前执行 `$env:SOURCE_DATE_EPOCH = git log -1 --format=%ct`。未设置时保留文件修改时间。上游更新、编译器或压缩库不同都可能改变校验值。

## Pipeline 与 Agent

[入口](../../agent/main.py)处理运行时版本、编码、工作目录和 AgentServer 生命周期。[注册层](../../agent/custom)只做参数与框架结果转换，页面跳转、弹窗、超时和终止保留在 Pipeline。把取图、提交或写文件放在模块边界，识别值及方案选择优先写成可直接测试的纯函数。单次任务的运行态通过 [session_of](../../agent/utils/session.py) 管理，任务结束释放。

- [市集](../../agent/market)按页签区分币种，货架、订单和付款当帧分别复核。购物选项见[市集设置](markets.md)。同一商品的不同包装由[打工价目表](../../assets/resource/base/image/market/work_offers.csv)区分。碎片身份来自静态图鉴里的品质和编号，页面只使用局部图标和金额。
- [同屏选品](../../agent/market/items.py)先读当前货架。首格预热模板，最多三个工作线程只做图案比对，价格 OCR 在调用线程按原顺序读取局部图并还原坐标。实测列距 142 和基准 143 使用单尺寸初筛，保留全商品竞争，低分或分差不足时回到全尺寸比对。买完后只复核下一目标格，换货、滑动或复核冲突会重读。[识别对照](../../tools/measure/market_speed.py)可用 `--verify` 或 `--prices`，完整流程用[离线计时](../../tools/measure/market_latency.py)的 `--server`，均需指定新的 `--out` 文件及本机实拍。
- 只有已确认图案和币种的非目标才可延后读价。打工市集保留同名多规格报价，勾选规格不齐时补读单规格以核对周表。碎片按角色与品质排除未选格。每日市集保留零价判断，只有非候选商品同名、同列、同尺寸且价格条逐像素相同时才能复用已读的正价。跨屏重定位文字框，换货时清空。任何延后读价的格子都不能直接开单。
- [市集共用流程](../../assets/resource/base/pipeline/market/common.json)负责等待面板、取消和关闭收据。选品时绑定本市集的验货、货架、跳过和失败出口。每日、打工和碎片市集在[开单](../../agent/market/checkout.py)前复用选品的报价规则，每单只开放自己的提交节点。活动市集独立核价。已收录的常规商品通过[面板标题](../../agent/market/panel.py)核对完整名称，碎片另验图标。提交后没有回执只能收尾。
- [活动市集](../../assets/resource/base/pipeline/market/event.json)从活动页进入，先取消隐藏售罄，收尾还原。[画面识别](../../agent/market/event_vision.py)每轮重新截取首两格的付款图标，并与对方商品图和数量交叉验证。顶栏余额仅作辅助。[跨屏选购](../../agent/market/event.py)按整行图标和报价拼接到末三件商品，先用 `pending_tier` 找到仍有已选商品在售的最高档，再在档内判断红价和本轮提交记录。付款后原货位变红只确认扣款，不解锁下一档。余币单向兑换后重新扫描。自选包与惊喜包共用同档美术，常规商品下单前还须核对五语完整标题。
- 本机证据放在 `DevDocs/evidence/event-market-20261231/`。用 `.venv/Scripts/python.exe tools/measure/event_market.py` 复核价签、面板和模板，用 `.venv/Scripts/python.exe -m tools.measure.event_replay` 在内存控制器上回放入口、订单、失败保护和五语跳转。公开策略测试位于 [test_event_market.py](../../tests/market/test_event_market.py)，不含实拍的检出会跳过本机用例。
- 连续换货共用 [refresh.json](../../assets/resource/base/pipeline/market/refresh.json)。[保留量与扣券顺序](../../agent/market/cycle.py)和[数字识别](../../agent/market/wallet.py)独立测试。初次查券只取消，确认使用一张后必须复核券数和货架变化。最后一张用完后只看货架，不再打开可能改为收费的弹窗。
- 有私有实拍时，`.venv/Scripts/python.exe -m tools.measure.market_cycles --prices` 复核券种、余额和商品。用 `.venv/Scripts/python.exe -m pytest tests/market/test_cycle_replay.py -q -p no:cacheprovider` 做独立内存回放。MXU 包验收器 `tools/check_packaged_goal.py` 支持 `--market-only`，同时指定 `--package`、`--mxu-source` 和新的 `--out`。 如需计时，可单独指定 `--market-timing before` 或 `--market-timing after`，配合 `--package` 和新的 `--out`，按每日、打工、碎片的顺序回放无订单场景。两种模式分别验证旧版翻页和新版首屏售罄后返回。
- [打工](../../agent/work)在收报酬后建立列表。多组完整行重叠时，用上一屏下缘的标题和图标、本屏上缘的奖励数量核对相邻行。残行只参与拼页，用 `.venv/Scripts/python.exe -m tools.measure.work_pages --leading` 核对上缘的数量投影。派遣前验证绿字，派遣后核对目标和相邻行的回执。回执无法唯一确认时重扫，禁止再次提交。官方批量派遣仅可在「全打工」启用，无法逐项确认。
- [公会](../../agent/guild)把三色分配与数字复核分开。公会顶部和密室共用捐赠面板判据，分别检查来源、个人计数和回执。公会每日任务只处理顶部公会卡与本人的金框许愿单。特殊功能的 [会员赠送](../../agent/guild/wishes.py) 按青框和蓝星定位会员卡，用昵称和碎片图核对跨页重叠与赠送面板，按剩余额度分配，用三色余额复核扣减。每行进度要求两次读数一致，只有某个框未读到时才换第三个框补读。读数冲突或进度越界时停止。
- [密室探图](../../assets/resource/base/pipeline/guild/explore.json)独立处理进行期。Pipeline 等待入场和切层动画，核对页面、报价，执行点击、拖动与结算。[地图识别](../../agent/guild/escape_map.py)排除中央金锁及楼层字样，优先识别金色「前往下一层」，用地砖分布和余额核对切层。以石壁和横条判断换向，顶边避开右上角的悬浮球。先全层找亮虚线空格，没找到才重新定位喽啰。卡在原地或多次上移仍看不到顶边时停止，不认作扫完。每次开图或战斗后重新找格。[任务状态](../../agent/guild/escape.py)跨层累计能量，行动前在新画面复核选择，提交后只复查后继。用 `-m tools.measure.escape` 复核本机实拍，`-m tools.measure.escape_replay --agent` 在内存控制器上回放。
- [商城限时金酒铃](../../assets/resource/base/pipeline/market/bells.json) 按底部礼包横幅去重，分别验证三档的库存、货币、金额、包装和件数。选择一档同时开启该档检查与付款，付费档两次读取虹石余额。支付回执后需确认同一格售罄。
- [战斗](../../agent/battle)把主线选关、活动末尾定位、局数管理和结果判定分开。活动刷取在末尾按实拍行距下拉两行，停稳再核对两枚骷髅和普通三星卡。推活动的零体力终点是独立分支。
- [队尾操作](emulators.md)仅处理当前连接和宿主。退出前后都需核对状态。

[同帧识别工具](../../agent/utils/recognition.py)集中检查裁图边界、保留 OCR 参数和还原文字坐标。单行数字沿用当前任务中已生效的节点配置，动态定位只能缩小原范围。候选数、币种、等级、语言和数值意义仍由调用者判断。识别结果不跨帧保存为操作许可。

### 连续任务交接

[生命周期通知](../../agent/custom/lifecycle.py)只记录标识与计时。[下一次识别](../../agent/custom/reco/queue.py)才在当前 Tasker 上查任务详情。通知回调里发起同步查询会阻塞 Agent。来源任务必须正常完成，控制器标识和资源哈希一致，下一项在 200 毫秒内启动，交接凭据自上次结束起 1.5 秒内只用一次。控制器报告点击、滑动、重连等非截图操作就作废。外部手动操作未必产生控制器通知，仍需在当前帧检查页面和遮挡。

- 上一项最后一个节点若为已完成稳定等待的 `Main` 或 `AtHomepage_Template`，新任务用当前帧复核拳头、饮料和遮挡。末节点不符、缺少通知或无法证明时，走完整主页检查。
- [连续市集](../../assets/resource/base/pipeline/market/queue.json)只衔接每日购物到打工购物、打工购物到碎片购物。每项先恢复隐藏已售完商品。当前 Tasker 必须查到紧邻编号、对应入口且未执行过节点的待运行任务。前一项结束和后一项开始分别复核货架与目标页签。刷新、独立运行和不匹配的入口仍走主页。不会交接价格、购买授权或回执。
- [工坊到健身中心](../../assets/resource/base/pipeline/battle/challenge_queue.json)只在确认工坊资源不足且健身中心已排队时返回挑战菜单。准备页和列表逐页核实再返回，前后任务各自确认挑战菜单与健身卡。返回后未见预期页面走通用恢复。健身项目、费用、票数和批量上限由新任务核实。

普通转场按 [恢复规则](../../agent/utils/transition.py)最多复核两轮。默认分别等待 4.5 秒和 6.5 秒。从顶层节点开始到候选识别结束，按轮次计算取图和识别平均耗时。慢帧时尽量留出三轮，额外调整的时限最高 15 秒。候选先核对原后继，全部未命中才重新定位允许复按的控件。打工详情还要确认原列表及目标行。购买、抽牌、领奖、出击、派遣和关机等提交动作只复核后继。签到换轮首格的单次补点由启动流程独立判断。

市集主动读取购买面板、数量和刷新券时，由 [取图函数](../../agent/utils/capture.py)在 10 秒内按需获取最多三帧。每次等待一个截图请求完成，只有成功时才读取缓存。空标题、缺失数量等可重新采集，商品或价格冲突即退出。加量后仍须连续两帧确认增量。

[速通核价](../../agent/custom/reco/material.py)在选量、调量后和确认前分别检查当前帧。次数、总价或余额缺读时，取消分支最多让原候选列表换两帧重新核价。两列 `1/1` 面板的体力宽窗漏读时，同帧用两个窄窗复读，要求左侧空白、两次读数一致且均通过原阈值。确认时仍须与已选批次完全一致。用 `.venv/Scripts/python.exe -m tools.measure.sweep_batch --single` 对照实拍与合成的低分样本。

### 等待画面稳定

先识别页面，再等待影响决策的局部区域保持稳定。`Flow.WaitStable` 按本轮取图识别耗时调整采样时限，单次最多 12 秒。首次未稳定时重新计时采样一次，取消任务时停止。放行后从新截图判断费用、数量、免费资格和按钮状态。没有通过检查时，按该页的失败路径取消、返回或停止。禁止拿等待前的坐标提交。

| 场景 | 连续稳定时间 | 观察位置 |
| --- | --- | --- |
| 启动、主页和培欲列表 | 1.5 秒 | 标题工具栏、主页饮料图标内部、结算按钮 |
| 领取、培欲抽牌、选关和战斗准备 | 1.5 秒 | 领取按钮、PLAY 费用、列表或出击费用数字 |
| 推关手动换药 | 2 秒 | 当前选中的药剂图标，切换后重新计时 |
| 常驻单抽、市集、公会捐赠、培欲兑换和速通 | 1.8 秒 | 单抽价格、市集页签或商品标题、库存、紫券费用、速通扣减区 |
| 公会签到和大厅入口 | 1.5 秒 | 签到弹窗、许愿池入口、公会任务图标 |
| 密室逃脱 | 1.8 秒 | 准备中或进行中状态牌 |
| 许愿池和密室捐赠入口、公会任务奖励 | 2.5 秒 | 可捐或已满、可领或已领按钮 |
| 月卡奖励和打工额度 | 2.5 秒 | 商务护照计时牌 |

普通转场可用 `pre_wait_freezes` 或 `post_wait_freezes`。这两个字段超时后框架仍可能继续。涉及分支和消耗时，在无输入的检查节点使用 [Flow.WaitStable](../../agent/custom/action/stable.py)，显式处理失败。当前配置每 160 毫秒采样，相似度低于 0.95 时重新计时。主页用拳头和饮料联合识别，拳头有动画，只用饮料判断静止。商城入口和月卡页签遇到已识别的 SSL 断线提示时共可确认两次，领取动作仍只查回执。

首次加载保留完整等待。月卡收据关闭后，复核已领标记和下一张卡状态，信息不全再回月卡页等待。免费体力在空架与关闭控件同时出现时收尾，下一份仍复查免费。密室进行中且原大厅仍可见时直接检查公会任务入口。培欲只剩一个无论是否满卡都会入选的舱时直接进入并在舱内复核。秘境先查可领光效，三档均已确认灰暗或锁定时才略过重复等待。

[弹窗与虹石保护](../../assets/resource/base/pipeline/infra/dialogs.json)先在全屏寻找紫色至青绿色的连通边框，先检查青绿色底边排除挑战卡片，再核对标题左侧棋格。以当前弹框为范围匹配虹石图标，忽略价格数字与框外余额。命中后仅转入 `GemDialogCancel`，新帧重新核对弹框与虹石，全屏查找白色取消键。由 [Flow.DialogCancel](../../agent/custom/reco/dialog.py) 过滤框外结果，仅返回框内唯一的左侧取消键，交给 Pipeline 点击。缺失、歧义或画面已改变时停止，不回落到确认。量取方法见[弹窗测量](../../tools/measure/dialogs.py)。

使用范围包括推关补给、培欲次数、打工刷新、困难关卡次数、健身中心与观光工坊次数，以及每日和碎片市集刷新。打工只处理已弹出的窗口，保留派遣奖励预览。购物流程仍按订单授权。新任务中只在禁止花费虹石的分支接入。直接用 `GemDialog` 会在取消后回主页。需要其他出口时，识别同一个 `GemDialog` 并绑定 `GemDialogReturn`，成功后转到 `GemDialogCancel`，明确设置 `on_error: []`。

[动态分流](../../agent/utils/routing.py)从 `attach.routes` 选一个动作。若设置了 `attach.guard`，每次覆盖后继时自动把它放到所选动作之前。静态 `next` 按前置检查、候选动作的顺序声明。反复分流时不要从已改写的 `next` 读取许可范围。

[推关补给](../../assets/resource/base/pipeline/battle/potions.json)默认关闭。普通主线、活动和连续推关沿用红色 10 体力的开窗条件。大小药模板只用于自动选药。首选只尝试一次，用户可手动改选。等待结束后重新确认是药剂窗即可使用当前选择。弹窗内的虹石图标优先触发取消。兑换价格会变，顶栏虹石不参与判断。确认一次后若仍有弹窗，点击左侧取消。随后直接沿用原模式的出击判断，体力仍不足则停止。连续推关根据当前页头分别回到主线或活动准备节点。全程不读药剂库存、恢复量、体力余额或上限。量取方法见[补给图标](../../tools/measure/potions.py)。

紫券兑换确认后，日常培欲和自动抽 XP 卡共用 `SessionAfterVoucher`。先看持有数已变为 1，再关闭兑换窗。回舱后观察 PLAY 费用 1.5 秒，先排查虹石，再用新帧核对余额、单次费用和牌局。此分支没有第二次兑换入口，也不会再次计入 XP 局数上限。

[启动登录](../../assets/resource/base/pipeline/startup.json)在同一帧内读取顶部完整的 `EVENT` 和下方剩余天数。倒计时使用游戏通用文字表第 300 条的五语格式，韩语用单独模型。活动配色、时钟图案、奖励高亮和已领勾不参与判断。每次只点一下底部空白，再检查奖励弹窗、签到、推荐页、主页或下一张 EVENT。连续处理使用同一条分支，每次启动最多关闭 8 张，单独的普通签到仍只领一次。[测量工具](../../tools/measure/event_login.py)可复核两种实拍、换色样本和五语反例。

不要在全局默认项加等待。七日签到、活动签到、战斗结算确认和召唤 SKIP 保留即时识别。打工选人、列表滚动、数量调整和逐项加材料按各自的内容变化与回执确认，避免每次重复长等。

签到换轮的 `COMPLETE` 动画会遮暗第 8 格。首次点击要求四角斜纹、末格亮底和高亮奖励格同时出现。点击后先等回执、已领提示或后续页面。4.5 秒后仍未切页时，只有重新确认签到页、末格亮底和第 1 格亮边才补点一次。补点后只看后继。用 `.venv/Scripts/python.exe -m tools.measure.startup --signin` 核对历史动画和三张超时图。

- `.venv/Scripts/python.exe -m tools.measure.stability_inventory --rows` 列出配置、检查节点和直接输入。
- `.venv/Scripts/python.exe -m tools.measure.stable_regions` 使用本机实拍比较区域。加 `--native` 后逐个运行正式检查节点，在后续操作前停下。
- `.venv/Scripts/python.exe -m tools.measure.stable_decisions --server` 使用独立 Agent 和内存控制器回放中途变价、断续加载及超时。只读本机实拍，无设备输入。
- 设备命令带 `--frames` 时，报告中的 `waits` 记录等待节点、区域、目标时长、实际用时、采样数和结果。采样会受设备截图速度影响。
- 报告的 `timing` 按顶层节点统计各阶段、最慢三段、重复等待和未结束区间。超时保留来源节点，子任务不重复累加。战斗从已发出击到首次识别结算的区间含加载和画面确认。虹石检查区分候选列表和嵌套检查，不跨帧复用阴性结果。
- 用 `.venv/Scripts/python.exe -m tools.measure.handoff --server --scene markets` 重放连续市集。将场景改为 `home`、`challenge`、`short` 或 `gym` 可查主页交接、挑战菜单、两种领取与速通组合或单独的健身速通。依赖本机实拍，内存控制器按输入切帧，耗时不包含游戏网络与动画。

### 打工编队与验证

默认先到商店月卡页，确认页面后等下方商务护照的时钟区域连续稳定 2.5 秒，期间有明显变化会重新计时。随后连续两帧核对下方商务护照的计时牌、按钮和配套图标。两帧必须同时指向生效或未生效，缺读不推定为普通账号。只在任务内保存结果。固定数量与全打工跳过这段。所有模式只进入一次打工页。能领时先领，看到收据且回到灰色领取键后才建表。额度不明仍收报酬，随后停止派遣。

**默认按全天分两班。** 普通 10 项分成 5 + 5，商务护照生效时 12 项分成 6 + 6。上次派出的任务只要还有一项在岗就结束本次检查。单项最长 10 小时，可自行每 12 小时运行一次，或把两班隔开约 11.5 小时后另跑一次收尾。助手不会在后台等待。下一次运行从领取后的真实列表和可见伙伴重算。

[打工列表](../../agent/work/dispatch.py)在首次跨屏采集时边登记边看详情。先核实顶部，结合每屏完整行和上下缘残行对齐重叠区域。每次关闭空队都核对原窗口的内容、行高位置和截断状态，允许实拍中的 1 像素回弹。仅有一个待补名额、单屏、关闭优化和回执重扫仍先判底。预读期间禁止编队与提交，半数模式遇在岗即停止预读。首次拼页缺少重叠或无法唯一确定时，丢弃预读资料，回到顶部只重扫一次。第二趟先复核末屏再打开详情，仍无法唯一拼接则停止。

[候选翻排](../../agent/work/picker.py)从卡片间隙起滑，复核两帧卡片位置。只有本轮亲自确认过空队、随后滑动、意外进入首槽的一人和窗口仍能复认时，才取消该次只读预览。回到原空队后丢弃不完整候选，最多重开一次。首次看到已有成员、换人或换页时停止接管。

[两班排程](../../agent/work/shifts.py)先读取所有可派空队的条件与奖励，复用最后一个可用详情预览选人页，观察最多 8 排候选。取消预览后须再次看到原空队。按行号枚举互补的两班，从不合并同名打工。用霍尔条件检查每组条件位能否找到足够的不同伙伴，再对每个可行班次单独求解。两班间伙伴可复用。所有主奖相同的完整分班先比较全天两班的合计加成，收益相同时让高档主奖先出发。只剩一班或不能排出两班时，优先比较能排满的当班主奖，不派明知缺人的班次。可见伙伴或可读条件有限时，最优性只对这些输入成立。

[固定目标选单](../../agent/work/planner.py)和双班都使用[奖励档位](../../agent/work/offers.py)。特卖型录、观光工坊入场券、征才广告为 T0，贴纸为 T1，培欲房卡和普通入场券为 T2。自动打工不消耗征才广告。每次只扣减已确认派出的伙伴。同屏回执匹配时直接沿预选队列继续，只有位置或内容异常时重新建表。[选人识别](../../agent/work/picker_vision.py)只读取职业、属性、稀有度和同一人的黄绿箭头。[伙伴索引](../../assets/resource/base/data/work_crew.csv)提供 M、L 的专长和默认卡面特征。[换装索引](../../assets/resource/base/data/work_skins.csv)补齐同一编号的其他卡面特征。[任务名表](../../assets/resource/base/i18n/work_titles.csv)按五语标题确定类别。

[整轮分配](../../agent/work/rounds.py)把本次看见的伙伴交给[最小费用流](../../agent/work/allocation.py)，每人只能用于一队。每队分为条件位与自由位。XL、XXL 没有打工技能，只能补职业、属性、星级、稀有度或人数要求。自由位只分给有黄箭头的 M、L。稀有度与箭头冲突的卡不能点击。

1. 先保当前队与整轮条件。多队需要同一属性时，给必须用该属性的队留人，优先拿其他属性补自由位。
2. 达标后，按奖励档位从高到低逐档最大化同一伙伴的双箭头人数，再逐档比较黄箭头人数。黄箭头包括双箭头。低档的多枚箭头不能抵消高档少一枚同类箭头。不按预测掉率评分。
3. 两项加成都相同时，少用 XL、XXL，再比较条件位上的黄箭头和通用贴纸被动。编队时同分优先当前屏幕，减少翻页。
4. 仅 M、L 结合稀有度、职业和属性核对图鉴。先取每个角色各套造型中的最小距离，再比较不同角色。换装不计分，同一角色只能占用一次。XL、XXL 跳过图鉴，只在条件缺人时补位。实际点选和入座仍核对当前卡面。匹配时按满级、满星、满技能预估后续技能。未匹配时保留实测黄箭头，绿箭头只在同类任务复用。不读取个人持有表或练度。
5. 静态表还给出停止搜索的条件。五个位置都必须达标时，若可提供加成的该类伙伴已全部选中，单队无需继续翻页。反过来，首排成队尚有空位、又要把后队双箭头当作单黄使用时，额外检查下一排能否换人。实机仍复核头像、同槽箭头、实际绿字、人数和奖励。视野有限时无法保证未见伙伴也纳入最优解。

离线运行 `tests/work/test_shifts.py`、`tests/work/test_quota.py`、`tests/work/test_allocation.py`、`tests/work/test_rounds.py`、`tests/work/test_skins.py` 验证分配和索引。有本地实拍时，可运行 `python -m tools.measure.work_crew --out report.json` 复核标题、头像和无加成卡，用 `python -m tools.measure.work_picker --healer healer.json` 复核五人治疗队的滑动和绿字，用 `python -m tools.measure.work_allocation` 对照六项实拍的汇总分配。汇总包含后续才出现的卡，只用于离线比较。加 `--frontier` 可以枚举不同补位人数。`python -m tools.measure.work_orders --runs 300` 将同一批候选分组后打乱，模拟逐排可见的队伍分配，不代表游戏里的真实排序。设置 `PYTHONPATH=agent` 后，`python -m tools.measure.work_quota` 复核权益判据，`python -m tools.measure.work_shifts` 对照当班优先和两班联合分配。打工任务不需要额外的网络服务、设备插件或账号档案。

`.venv/Scripts/python.exe tools/measure/work_shift_timing.py` 使用独立 Agent，在内存里按默认半数设置运行到首张派遣回执。可用 `--baseline` 指向含 `agent`、`assets`、`tools` 的历史项目。两版各自按流程重排同一批空队及候选帧，分别统计候选预览前和首笔提交前的列表滑动。候选栏使用组合画面，回执取自实录。回执后的下一次滑动只用于中断回放，不计入输入次数。

只验收打工时，使用带清单的本地构建目录与同级 ZIP。命令会校验文件、解压到临时目录、启动包内 Agent，并将输入发给内存控制器。需要本机实拍和新的输出文件名。覆盖两种权益与交班、候选不足及首笔派遣回执。成功回执后在定位下一项时主动停止，不连接设备。

```powershell
.venv\Scripts\python.exe tools/check_packaged_goal.py --work-only --package debug/MAAXXL-local --out debug/work-acceptance.json
```

## 开发与检查

[load_pipeline](../../tools/pipeline_nodes.py) 合并目录及指定文件，排除编辑器元数据，拒绝同文件重复字段和跨文件重名节点。优先使用页面特有图标或多图标联合识别，文字判据同步[五语游戏词表](../../assets/resource/base/i18n/recognition.csv)和公开测试数据。截图、昵称、设备标识、私人笔记和运行日志只放在本机的 `DevDocs/` 或 `debug/`。

### 无设备检查

在 Windows 可运行 `./tools/check_pipeline.ps1`。手动执行时按下列顺序检查，遇到失败先修复。新克隆未包含实拍，使用已提交的识别依据摘要和 [CI 筛选条件](../../tests/ci.txt)。

```powershell
$env:npm_config_cache = Join-Path $PWD '.gate-npm-cache'
$env:MAAFW_VERSION = .venv\Scripts\python.exe tools/maafw_release.py verify
.venv\Scripts\python.exe tools/clean_mpe.py
.venv\Scripts\python.exe tools/validate_refs.py assets/resource
.venv\Scripts\python.exe tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --interface-files assets/interface.json
node tools/app_icon.mjs
npm run maa:prepare
npx --no-install @nekosu/maa-tools check
$env:MAAXXL_CI_EVIDENCE_INDEX = '1'
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider '@tests/ci.txt'
.venv\Scripts\python.exe tools/check_interface.py
.venv\Scripts\python.exe tools/pipeline_catalog.py --check
Remove-Item Env:MAAXXL_CI_EVIDENCE_INDEX
```

- 有本机实拍时，移除上面设置与清除 `MAAXXL_CI_EVIDENCE_INDEX` 的两行，把 pytest 参数 `'@tests/ci.txt'` 换成 `tests`。也可用 `tests/work` 或 `tests/market` 只跑一个模块。原生回放使用内存控制器，不消耗游戏资源。
- 用 `@pytest.mark.evidence` 仅标记依赖本机原图或记录的测试。未标记的测试自动加入 CI。公开数据放在 `tests/fixtures`。有证据目录时缺失样本仍应报错，更新实拍摘要必须有原图。
- MPE 画布如需保留先单独备份，再用 `tools/clean_mpe.py --write` 清除编辑器配置。变更任务时同步 [validation.json](../../tools/catalog/validation.json)，运行 `.venv/Scripts/python.exe tools/pipeline_catalog.py --write` 并检查生成的差异。

### 量取与回放

修改 ROI、颜色或阈值时，在 [tools/measure](../../tools/measure) 保留可复核脚本，记录对应的实拍或识别结果。市集的 [grid.py](../../agent/market/infra/grid.py) 保存格子坐标与缩放关系，[layout.py](../../agent/market/infra/layout.py) 根据图像定位货架。可从仓库根目录运行以下命令。

```powershell
.venv\Scripts\python.exe -m tools.measure.market_layout
.venv\Scripts\python.exe -m tools.measure.market_price --out debug/price-bars
.venv\Scripts\python.exe -m tools.measure.market_coin_templates
$shots = Get-ChildItem DevDocs/evidence/daily-market/market-grid-*.png | Select-Object -ExpandProperty FullName
.venv\Scripts\python.exe -m tools.measure.market_image_coverage @shots --output debug/coverage.json
```

受限队列由 [replay_preset.py](../../tools/replay_preset.py) 编排。选项、允许的操作、回放结果分别见 [policy.py](../../tools/replay/policy.py)、[guards.py](../../tools/replay/guards.py) 和 [reports.py](../../tools/replay/reports.py)。实机与离线回放的差异见[连接设备](#连接设备)。

### 日志

界面进度由 Pipeline 的 `focus` 提供，Agent 的 `Status.result` 补充用户需要知道的结论。`warn` 输出可处理的告警，两秒内连续相同的告警只显示一次。`note` 默认写入 `debug/agent.log`，每份 4 MiB，最多保留两份旧文件。默认关闭 `debug` 级别记录。

排查问题时在启动客户端的终端中临时设置 `$env:MAAXXL_LOG_LEVEL = 'INFO'`，需要更细的信息时用 `'DEBUG'`。关闭该客户端并执行 `Remove-Item Env:MAAXXL_LOG_LEVEL`，下次启动恢复默认。分享日志前请检查截图、账号、配置和设备地址。

## 首次启动队列

[PI 预设](../../assets/interface.json)依次为日常、日常Lite、推图、特殊功能。MXU 按界面语言命名标签页，先初始化每项的默认值，再覆盖两套日常队尾的「关闭模拟器」。限时金酒铃、赠送许愿碎片和密室逃脱探图仅加入「特殊功能」预设，均显式关闭。没有用户配置时首次创建，写入 `presetInitialized` 后再次启动不重建。缺少该标记的早期配置可能被 MXU 视为尚未初始化，升级前请备份。

[配置检查](../../tools/default_profiles.py)审核顺序和覆盖项。[MXU 验证工具](../../tools/check_mxu_options.mjs)在内存中执行上游创建标签、应用预设和重启分支。发行包不包含用户配置目录、实例 ID、设备地址、历史标签页或定时设置。

## 连接设备

设备发现和单节点调试使用 `maafw-cli==0.1.6`。连续校验不同版本时，已有会话可能保留已移除的节点。核对节点集合时请用独立的新会话，结束后只关闭该会话。多开时只连接已核对的地址，依次执行需要原生运行时的工具。含 Custom 的流程用 [device.py](../../tools/device.py) 绑定项目注册表。

下列三个名称仅用于开发回放，与客户端的四个队列分开。回放禁用购买、刷新、用卡和队尾关机。「扩展日常」仍会捐赠许愿星及派遣。先查看计划，确认设备、选项和资源消耗后才传 `--execute`。

```powershell
.venv\Scripts\maafw-cli.exe --json device adb
.venv\Scripts\python.exe tools/replay_preset.py 免费日常
.venv\Scripts\python.exe tools/replay_preset.py 扩展日常
.venv\Scripts\python.exe tools/replay_preset.py 市集仅领免费
```

## 检查旧队列

退出客户端，备份 `config` 和 `userdata`，解压新版本到独立目录。下列命令只读取旧配置并输出检查报告，不修改队列。

```powershell
.venv\Scripts\python.exe tools/check_mxu_queues.py <旧版目录>\config\mxu-MAAXXL.json
```

根据[迁移表](tasks.md#旧队列迁移)处理重复或已移除入口，重新核对场次、购买和用药开关。报告可能含自定义任务名，请妥善保存在本机。
