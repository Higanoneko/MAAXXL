# MAAXXL 项目开发指引

本仓库是 MaaFramework **ProjectInterface V2** 资源项目，目标应用 `com.nightfun.xxlwoofia`，控制器为 Android ADB，Pipeline 基线 `720×1280`（设备物理画面 `1080×1920`，MaaFW 按短边 720 缩放）。

领域词汇（市集 / 打工 / 加成 / 免费项目的完成记录）见 [CONTEXT.md](CONTEXT.md)。架构选择与设计规格见 [开发指南](docs/zh_cn/development.md)。

## 仓库现状

从 MaaPracticeBoilerplate 派生。`agent/` 包含 AgentServer、Custom 注册、市集及打工业务和通用转场恢复。测试按业务分在 `tests/{battle,daily,market,work,runtime,resources,release}/`，私有实拍在被 Git 忽略的 `DevDocs/evidence/`，公开测试数据在 `tests/fixtures/`。项目没有独立的 `tasks/`、`i18n/` 或 `pnpm format/test/check` 脚本。任务与选项内联在 `assets/interface.json`。功能以 [任务清单](docs/zh_cn/tasks.md)为准。

根目录执行 `uv sync --locked` 和 `npm ci`。CI 和本机打包默认取最新公开发布的 MaaFramework，并同步 Python 包。运行时使用该次构建的依赖快照。手动更新用 `.venv/Scripts/python.exe tools/maafw_release.py sync`，详见[构建说明](docs/zh_cn/development.md#初始化与构建)。设备工具仍为 `maafw-cli==0.1.6`。源码态 Agent 从 `assets/` 执行 `uv run --locked --project . python ../agent/main.py`。先看[开发指南](docs/zh_cn/development.md#开发与检查)，其中包含面向新克隆仓库的检查与本机实拍回放说明。

任务由 PI 的 `group` 和 `task.group` 组织。每个入口归到一个组，Emoji 写在五种语言的 `label` 里，保留稳定的 `name`。更新 [功能验收说明](tools/catalog/validation.json) 后运行 `.venv/Scripts/python.exe tools/pipeline_catalog.py --write`。

`agent/main.py` 已重写并按 [Agent 入口](agent/main.py) 落地：版本闸门 → stdout UTF-8 → CWD 归一 → `register_all(AgentServer)` → `start_up/join/shut_down`。样板 demo 已移出运行目录。

## 工程约束

**每个识别参数都必须能追溯到截图或一次保存的识别结果。** 没有 ROI、模板或跳转证据时，只建立带明确待采集项的骨架。**量取脚本要放在 `tools/`（如 `tools/measure/market.py`），不要留在 gitignore 的 `debug/`**——否则换台机器就无法复核常量。

**Pipeline 节点名全局唯一。** 同一个 bundle 内重名会让资源加载直接失败。新增节点前先用 `tools/validate_refs.py` 或全局搜索确认不冲突。

**先问「这是图还是字」再选识别算法。** 徽标、图标、按钮是图 → `TemplateMatch`；
真正的文字才用 `OCR`；`FeatureMatch` 只在模板够大够有纹理时才是选项（协议建议 ≥64×64，
本项目实测 22×22 的金币图标用三种检测器都 0 命中）。用 OCR 认图会逼你写一堆容错，用错
模板匹配又会得到「永远不命中」。`tools/verify_templates.py` 用来复核模板可分辨性与特征点数。

**`attach` 是浅合并一层**：嵌套键整体替换，不是递归合并。业务参数只用扁平键，而且 `attach` 只能写在**节点顶层**（写在 `recognition.param` 里会被丢掉）。

**加成判定用 RGB 颜色**（基础加成与额外加成各有其颜色）。界面上的加成箭头曾实测因图像精度不足而不可靠。

**换页/到底判据用内容指纹。** 画面哈希会被游戏内的动画和倒计时干扰，不能作为「已到底」的证据。列表是否到底必须由内容确认。

**`override_next` 的目标必须是动作节点**，不是动作之后的确认节点，否则动作不会执行。收工可以在同一节点上清空自己的 `next`（空 `next` 是官方终止条件之一）。

**流程骨架留在 Pipeline，Python 只做框架字段表达不了的判断。** 页面跳转、弹窗关闭、加载等待、`next`/`on_error` 分流都属于 Pipeline；Python 负责单屏内的复杂识别、跨屏状态累积、组合取舍。

**例外（本仓库已落地的取舍）**：市集模块把「页面身份复核」「残留购买面板清理」放进 `agent/market/infra/page.py`，「购买规则合并」放进 `agent/market/rules.py:rules_from_attach`。理由是这些判断与同帧识别耦合，用节点表达要额外引入互补节点对（`on_error` 不是 `else`，见下文）；代价是它们不出现在 MPE 图里。搬到 Python 前先读[框架分支语义](docs/zh_cn/development.md#pipeline-与-agent)。

## 代码分层（2026-09-20 起）

市集类的 Python 分两层，详见 [市集模块](agent/market)：

- **`agent/market/infra/`**：任何「一张图 + 一组格子」的任务都能用的基础设施（商品框与行列检测、按颜色分界定位价格框、徽标模板匹配、格子点击中心、页面身份、OCR 文本判据、两帧比较）。**只往下依赖，不 import 上层**。
- **`agent/market/*.py`**：市集业务（逐格读商品 `items`、商品清单缓存 `catalog`、购买规则 `rules`、每日市集流程 `daily`、Custom 动作实现 `actions`）。
- **`agent/custom/`**：只留注册用的薄壳（`reco/daily_market.py` 把结果转成 `AnalyzeResult`，`action/market.py` 再导出）。
- **`agent/utils/`** 存放框架级辅助函数（`params` / `session` / `status` / `transition`）。

写法取 FunctionalProgramming 取向：`infra/` 全是纯函数 + 不可变数据，框架交互只出现在边界上，所以测试可以直接对证据图跑，不需要设备。

**跨任务状态存 `attach`**，节点 `enabled` 标志用于开关整段流程。**一次 `task_id` 内的运行态**（本轮试过哪些、刚点开哪一件）用 `agent/utils/session.py`——任务结束即失效，不要为它另建一套与 PI 选项平行的配置。

**页面锚点与业务条件分开。** 通用待处理提示（如感叹号）只说明「有内容待处理」，不能代替业务判据（如 `Free` 文案、未用尽的限购次数）。

**识别成功后立即确认新状态，再执行下一个动作**（`识别A → 点击A → 识别B → 点击B`）。一次识别后连点多个目标会在弹窗或加载插入时点错位置。

**超时与明确失败分开处理。** 普通超时走 [两轮转场复核](agent/utils/transition.py)。付款、开局、领奖、出击和派遣等提交动作只复核后继，禁止重复提交。已有明确终止语义的失败动作显式设 `on_error: []`，避免接管。默认行为沿用 `default_pipeline.json`，新增可复按控件须有实拍和点击丢失测试。

**等待画面稳定用 `pre_wait_freezes` / `post_wait_freezes`**，或在中间插入确认节点。`default_pipeline.json` 的 `"Default"` 段现为 `pre_delay: 0` / `post_delay: 0` / `rate_limit: 0` / `timeout: 10000`（原先 MPE 模板遗留的 500ms 全局硬延迟已去掉），新节点显式写自己的超时。

## 已实测的框架行为

以下四条来自本项目上一代与本轮的实机回放（原图保存在本机，见 `DevDocs/evidence/`），会影响所有识别节点的写法：

**负的 `roi` / `target` 坐标从右/下边缘起算**（负 `w`/`h` 取绝对值并把 `(x, y)` 视为右下角）。负的 `roi_offset` 是单纯的偏移量，但偏移后的绝对坐标仍按上述语义解释——`名称框.x + dx < 0` 时 ROI 会跑到屏幕另一侧。

**`inverse` 只在节点级生效，`And` / `Or` 的子识别里会被静默忽略。** 子识别里写 `inverse` 不会报错，只是不生效。

**OCR 是子串匹配且区分度低**：`金酒铃` 会命中 `金酒铃小福袋`、`金酒铃迷你包`。同时必须用页面标题锚点确认当前是哪个市集，否则会在错误的市集按商品名命中。

**`ColorMatch` 的 `lower` / `upper` 是真 RGB**（`method: 4` 默认 BGR→RGB），`count` 是命中像素数下限。用单点精确色（`lower == upper` 且无 `count`）等于要求某个像素精确等于该值，真实截图几乎不会命中——用带容差的区间加 `count`。

## 质量闸门

从 Git 克隆的项目不含本机实拍。无原图时按[开发指南](docs/zh_cn/development.md#开发与检查)使用 `tests/ci.txt`。只有依赖私有实拍或识别记录的用例才标 `@pytest.mark.evidence`，其余测试由 CI 自动发现。提交前运行 `.venv/Scripts/python.exe tools/clean_mpe.py`。需要保留的 MPE 布局应先在本机备份，再传 `--write` 清理。

改完一轮按顺序执行，任一失败即停下修：

```powershell
.venv\Scripts\python.exe tools/validate_refs.py assets/resource
.venv\Scripts\python.exe tools/validate_schema.py --schema-dir deps/tools --resource-dirs assets/resource --interface-files assets/interface.json
$env:npm_config_cache = Join-Path $PWD '.gate-npm-cache'
$env:MAAFW_VERSION = .venv\Scripts\python.exe tools/maafw_release.py verify
node tools/app_icon.mjs
npm run maa:prepare
npx --no-install @nekosu/maa-tools check
.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider
.venv\Scripts\python.exe tools/check_interface.py     # PI 选项与商品池自洽
.venv\Scripts\python.exe tools/pipeline_catalog.py --check
```

`tools/validate_refs.py` 检查跨文件重名节点、悬空 `next` / `on_error`、缺失的模板图。
`tools/check_interface.py` 检查「池 == 两份名单的 case 集合」这类跨文件一致性。

**用 `.venv\Scripts\python.exe` 而不是裸 `python`**：本机的 `python` 可能落到 WindowsApps
占位程序（没有 `jsonschema`）。`pytest` 必须带 `-p no:cacheprovider`——受限环境里
`pytest` 自建的缓存目录会被拒绝。

## 设备探索与回放

默认不做实机验证，也不用为已在其他 Pipeline 落地的操作重新截图。复用已有逻辑时，先对照原流程检查状态、分支和提交条件，按改动范围选用现有测试或历史画面离线回放，无需逐项重测。用户明确要求设备排查时，按指定实例和范围操作。

设备操作走**钉住版本**的 `maafw-cli`（装在 `.venv` 里，见[连接设备](docs/zh_cn/development.md#连接设备)）。
会话名包含端口，一次会话只绑一台设备：

```powershell
.venv\Scripts\maafw-cli.exe --version                    # 必须是 0.1.6
.venv\Scripts\maafw-cli.exe --json device adb
.venv\Scripts\maafw-cli.exe --on maaxxl-<port> --json connect adb <address>
.venv\Scripts\maafw-cli.exe --on maaxxl-<port> --json screenshot
.venv\Scripts\maafw-cli.exe --on maaxxl-<port> --json ocr --roi x,y,w,h
.venv\Scripts\maafw-cli.exe --on maaxxl-<port> --json reco TemplateMatch "template=<绝对路径>" threshold=0.9
.venv\Scripts\maafw-cli.exe --json pipeline validate assets/resource/base/pipeline
```

三个实测坑：

- **`reco TemplateMatch` 的 `template=` 要给绝对路径**：给相对路径会静默返回空结果
  （不报错），看起来像「模板没命中」。
- **`custom load` 只发现「定义在该文件里」的类**：本项目的 Custom 分散在 `custom/reco/`
  与 `custom/action/` 里，直接 load 一个也发现不了。`tools/maa_customs.py` 是为此准备的
  单文件导出桶，`custom load tools/maa_customs.py` 按 `agent/custom/` 的两份登记表加载。
- **`pipeline run` 不执行 Custom 节点**：它没有把注册过的 Custom 带进执行用的 Resource
  （实测 Custom 节点的识别没有回调、任务提前结束）。**要回放带 Custom 的入口，用
  `tools/device.py run <入口节点>`**——它把同一份注册表挂到 Resource 上，走的才是
  Client 的路径。maafw-cli 仍用于：设备发现、截图、OCR、直接识别、点击/滑动、Pipeline
  校验、无 Custom 的入口回放。

daemon 若报 `Toolkit is not available in AgentServer context.`（上一次 `custom load` 之后
残留的状态），`--json daemon restart` 即可恢复。

## 按需文档

- **判断一项功能该写 Pipeline 还是 Agent、或新增一个模块**：先读 [CONTEXT.md](CONTEXT.md) 确认模式归属，再读 [分层约定](docs/zh_cn/development.md#pipeline-与-agent) 与 [Agent 入口](agent/main.py)。
- **实现或修改市集类功能**：读 [市集模块](agent/market)（每日市集；打工市集与精华市集共用同一套识别模块）。
- **修改关闭游戏、模拟器或客户端**：读 [队尾操作](docs/zh_cn/emulators.md)。
- **实现或修改打工**：读 [打工模块](agent/work)。
- **从 M9A / MaaEnd 搬运模式或代码片段**：先核对上游版本与协议。**搬运前必须先改写为目标仓库的节点格式**——参考项目内部 V1（`"recognition": "OCR"`）与 V2（`"recognition": {"type": "OCR", "param": {...}}`）混用，本仓库统一 V2。
- **核对协议字段、类型与默认值**：以 `MaaFramework/docs/zh_cn/` 的官方文档和 `deps/tools/*.schema.json` 为准。Pipeline 节点读 `3.1-任务流水线协议.md`，PI V2 读 `3.3-ProjectInterfaceV2协议.md`，Custom/Agent 读 `1.3-Custom&Agent.md`。本地 DevDocs 与官方文档冲突时按官方文档纠正，并在 DevDocs 记录差异。
- **启动前环境校验、AgentServer 注册与依赖管理**：读 [Agent 入口](agent/main.py)。

## 完成标准

相关界面证据应可在 `DevDocs/modules/` 或证据目录中找到，复用既有操作时可沿用已有证据。保持 Pipeline / Agent 的职责边界，检查受影响的逻辑和失败路径，写明已知限制。PI 选项、i18n、Pipeline 与文档对同一能力给出一致描述。五条质量闸门在本地离线执行，复用既有流程时 pytest 可只跑相关测试。
