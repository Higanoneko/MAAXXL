# 开发指南

MAAXXL 使用 MaaFramework ProjectInterface V2。游戏包名为 `com.nightfun.xxlwoofia`，当前支持官服、Android ADB 和 9∶16 竖屏。图像坐标按短边 720 缩放到 720×1280。

## 目录

| 路径 | 职责 |
| --- | --- |
| [assets/interface.json](../../assets/interface.json) | 分组、任务入口、选项、默认值和预设 |
| [assets/i18n](../../assets/i18n) | 客户端五语文案 |
| [assets/resource/base](../../assets/resource/base) | Pipeline、图标、识别词表和 OCR 模型 |
| [agent](../../agent) | 自定义动作及识别，按业务模块组织 |
| [tools](../../tools) | 校验、构建与设备命令。采集、量取、回放分在 `capture`、`measure`、`replay` |
| [tests](../../tests) | 单元测试、原生回放与去除账号信息的测试数据 |
| [任务清单](tasks.md) | 从 PI 和[验证说明](../../tools/catalog/validation.json)生成，包含入口、默认值及实测范围 |

## 初始化与构建

在仓库根目录执行。示例使用 Windows PowerShell。需要 Git、uv、Node.js 和 npm。

```powershell
git submodule update --init assets/MaaCommonAssets
uv sync --locked
npm ci
.venv\Scripts\python.exe tools/configure.py
.venv\Scripts\python.exe tools/maafw_release.py sync
```

构建时解析最新公开发布的 MaaFramework，包含预发布版。Python 绑定、原生组件和校验 Schema 使用同一份构建快照。详情见[依赖解析](../../tools/maafw_release.py)和[分发工作流](../../.github/workflows/install.yml)。Windows 本机可运行 `.venv\Scripts\python.exe tools/package_local_mxu.py --zip`。更新已有便携包前退出客户端并备份配置。

## Pipeline 与 Agent

[入口](../../agent/main.py)处理运行时版本、编码、工作目录和 AgentServer 生命周期。[注册层](../../agent/custom)只做参数与框架结果转换，页面跳转、弹窗、超时和终止保留在 Pipeline。把取图、提交或写文件放在模块边界，识别值及方案选择优先写成可直接测试的纯函数。单次任务的运行态通过 [session_of](../../agent/utils/session.py) 管理，任务结束释放。

- [市集](../../agent/market)将格子定位、价格、页面判定与商品规则分层。模板先确认页面，再复核目标格的币种、价格、数量和限购信息。
- [打工](../../agent/work)进列表后先收报酬，按在岗总数补缺。先按条件预选，再逐项检查编队和加成。每次提交后复扫列表。一键派遣可能超额时回到逐项模式。
- [战斗](../../agent/battle)把主线选关、活动末尾定位、局数管理和结果判定分开。活动刷取在末尾按实拍行距下拉两行，停稳再核对两枚骷髅和普通三星卡。推活动的零体力终点是独立分支。
- [队尾操作](emulators.md)仅处理当前连接和宿主。退出前后都需核对状态。

普通转场按 [恢复规则](../../agent/utils/transition.py)最多复核两轮。候选识别不命中会继续看后续候选，超时或动作失败才走 `on_error`。购买、抽牌、领奖、出击、派遣和关机等提交动作只复核后继，不重复提交。

## 开发与检查

优先选页面特有图标或多图标联合识别。按钮使用文字时同步[游戏内词表](../../assets/resource/base/i18n/recognition.csv)和五语测试数据。原始截图、昵称、设备标识、日志与开发笔记仅保存在本机忽略的 `DevDocs/` 或 `debug/`。调整 ROI 和阈值要保留对应截图及可复核的量取代码。

```powershell
.venv\Scripts\python.exe tools/clean_mpe.py
.venv\Scripts\python.exe tools/validate_refs.py assets/resource
.venv\Scripts\python.exe tools/pipeline_catalog.py --write
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests/test_emulator.py
```

使用 MPE 保存后如需保留画布，请单独备份。运行 `tools/clean_mpe.py --write` 清理编辑器配置，脚本会核对运行字段与节点顺序。改动入口后更新验证说明并重新生成清单。

新克隆的仓库可按 [CI 清单](../../tests/ci.txt)执行不需要私有截图的检查。清单中的摘要与识别源必须一一对应。缺图模式下仍校验已存在的每张图，更新摘要时必须有原图。

```powershell
$env:MAAXXL_CI_EVIDENCE_INDEX = '1'
.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider '@tests/ci.txt'
.venv\Scripts\python.exe tools/check_interface.py
.venv\Scripts\python.exe tools/pipeline_catalog.py --check
Remove-Item Env:MAAXXL_CI_EVIDENCE_INDEX
```

具备本地实拍时可运行 `./tools/check_pipeline.ps1`。单独量取活动关卡可用 `.venv\Scripts\python.exe -m tools.measure.event_list <帧目录>`。原生回放使用内存控制器，不消耗游戏资源。

## 连接设备

设备发现和单节点调试使用 `maafw-cli==0.1.6`。多开时只连接已核对的地址，依次执行需要原生运行时的工具。含 Custom 的流程用 [device.py](../../tools/device.py) 绑定项目注册表。先查看计划，确认设备、选项和资源消耗后才传 `--execute`。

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
