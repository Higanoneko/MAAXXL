# MAAXXL 功能清单

「添加任务」有 **8 组、24 个独立入口**。下表按客户端顺序排列，点击入口可查看 Pipeline 源码。
默认值适用于新添加的任务，升级后请在运行旧队列前重新核对任务与资源消耗。仅支持 9∶16 竖屏。

**运行前先检查消耗。** 每日市集单独添加时默认开启金币和折扣购买，折扣可能消耗虹石。只要免费品请关闭两项。
自动抽取 XP 卡默认可用完紫券。复刷默认批量速通。缺票时体力和挑战次数都足够才转逐场，手填总场数仍生效。各素材任务最多 3 场。

实测指官服设备上的记录，回放指由框架在离线控制器上执行。仅核价或预览的分支没有实际提交。测试范围与复核方式见[开发指南](development.md)。

## 启动与结束（2）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **🚀 启动与登录**<br>[`Startup`](../../assets/resource/base/pipeline/startup.json#L560) | 启动游戏，处理已识别的签到、活动和推荐页。在主页可直接完成。地区受限或重试耗尽时停止。登录逾时会返回标题页，重新登录一次。 | — | 实测标题页、签到、公会弹窗及从标题进入打工。登录逾时确认后旧主页会短暂闪现，已用实拍拼接验证必须重进标题。未知公告待补样。 |
| **🛑 关闭游戏**<br>[`EndSession`](../../assets/resource/base/pipeline/finish.json#L2) | 请放在队尾。依次执行已选操作，默认只关闭 XXL。无需回到主页。 | 关闭游戏 · 开启<br>关闭模拟器 · 关闭<br>退出 MAAXXL · 关闭 | MuMu 实测先关闭游戏再关闭所连实例，另 8 个实例状态不变。雷电、夜神、逍遥以多开模拟数据验证。MXU 和 MFAAvalonia 仅验证宿主退出请求。 |

## 日常领取（4）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **📬 领取邮件**<br>[`CheckHomepage_Mail`](../../assets/resource/base/pipeline/rewards/checkmail.json#L2) | 进入信箱一览，只在领取按钮亮起时领取一次，保留邮件。 | — | 已实测一键领取和空邮箱。不会删信。 |
| **⚡ 领取体力**<br>[`CheckHomepage_Energy`](../../assets/resource/base/pipeline/rewards/energy_sausage.json#L2) | 每次查看香肠伯柜台，按所选方式领完所有可用的免费体力，含月卡额外机会。默认掷骰。 | 体力领取方式 · 掷骰 20～180 | 按免费柜台领取至收摊。分两次实领 45 和 75，新版已串接回放连领。固定 50 仅模拟，新版无入口跳过已实测。 |
| **🎟️ 每日免费单抽**<br>[`CheckHomepage_Gacha`](../../assets/resource/base/pipeline/rewards/free_gacha.json#L2) | 每次查看常驻池。确认免费才单抽一次，需券时提示“今日已抽取”并跳过。不消耗抽卡券或虹石。 | — | 已实测常驻免费单抽、开木门和关闭结果。新版每次重新核价，需券时已实测跳过。 |
| **🛡️ 公会每日奖励**<br>[`GuildDailyRewards`](../../assets/resource/base/pipeline/rewards/guild.json#L2) | 首次进入时核对公会签到，再到公会任务领取达标档位。不许愿、不捐赠。 | — | 三件与四件签到收据均已识别。实测签到后回家、重进领奖和 15 人档。不含捐赠、公会战。 |

## 任务与活跃度（2）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **☀ 领取每日任务体力**<br>[`QuestDailyEnergy`](../../assets/resource/base/pipeline/rewards/quests.json#L2) | 建议刷关前运行。提前领取已完成的每日任务奖励，日活满 20 可领 20 体力。游戏会一并领取已解锁的后续宝箱。体力已领或活跃度不足时跳过。 | — | 实机已领时直接跳过。用 75 活跃的合领实拍回放首档，未满 20 的灰态用合成图验证。游戏会一并领取其他已解锁宝箱。 |
| **🎁 领取奖励**<br>[`QuestRewards`](../../assets/resource/base/pipeline/rewards/quests.json#L87) | 依次领取每日、每周的任务和活跃度宝箱、里程碑、已激活月卡的每日奖励及当期活动任务奖励。不补活跃度，不购买或续费月卡。 | — | 实机已连查常规三页、双月卡和活动。日周、两张月卡和活动任务有实领记录，整段已回放。里程碑亮态为合成回放。通行证未开放。 |

## 打工与市集（3）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **💼 自动打工**<br>[`WorkAuto`](../../assets/resource/base/pipeline/daily/work_auto.json#L2) | 先领报酬，默认补到 5 项在岗。特卖型录与观光工坊入场券并列优先，其次是好宝宝贴纸、金框、紫框，蓝绿补位。同档优先分散条件，难配的先派。只给选中的任务一键编队。派遣会占用伙伴，不换人、不刷新、不加速。 | 在岗目标 · 在岗 5 项<br>一键打工 · 关闭 | 实机从标题登录，只进一次打工页。收取 3 份报酬，预读 7 项空队条件，编队 3 次，在岗 2→3→4→5。双票优先用含两种票的历史实拍验证。少人编队为合成回放。 |
| **🛒 每日市集购物**<br>[`DailyMarket`](../../assets/resource/base/pipeline/market/daily.json#L34) | 单独添加时金币和折扣购买默认开启，折扣可能消耗虹石。只领免费品请关闭两个开关，或使用「市集仅领免费」预设。免费商品须确认价格为 0。按名单购买至限购上限，跳过原价虹石商品和无法核对的商品。临时取消隐藏售完，正常结束时恢复。提交后未确认奖励会停止购买，请核对游戏内结果。 | 购买打折商品 · 开启<br>打折商品 · 金酒铃<br>购买金币商品 · 开启<br>金币商品 · 金酒铃、银酒铃、培欲房卡、观光工坊入场券、特卖型录、征才广告 | 免费实领并恢复隐藏售完。收费品仅核价、取消，未实购。 |
| **🏪 打工市集购物**<br>[`WorkMarket`](../../assets/resource/base/pipeline/market/work.json#L14) | 默认只浏览。开启兑换并勾选商品后，每个符合条件的商品格都兑换到上限。同名商品可能价格不同。 | 兑换打工商品 · 关闭<br>打工商品 · 金酒铃、虹石 | 实机确认浏览列表，核价与取消已回放。兑换提交未实测。 |

## 培欲与 XP 卡（2）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **❤️ 日常培欲**<br>[`SessionDaily`](../../assets/resource/base/pipeline/daily/session.json#L2) | 先领取放置奖励，补空舱并将 MAX 伙伴换成非 V 伙伴。默认自动选舱，用 1 次已有 XP 卡机会（PLAY）。未满卡连续三次选中间，已加速则直接结算。只领取不换人、不用卡。不花虹石。 | 培欲处理 · 自动选舱抽一次<br>允许兑换一次 PLAY · 关闭 | 实测三间都加速时选择契合度 1 级的第一间并直接结算。另有 MAX 换人、补位与固定第三间实测。 |
| **🃏 自动抽取XP卡**<br>[`SessionXP`](../../assets/resource/base/pipeline/daily/session.json#L15) | 请先打开目标舱室，任务直接从当前舱开始并留在舱内。会连续消耗 XP 卡机会（PLAY）。默认在 PLAY 用完后逐张兑换，可能用完所有紫券。每局三回合都选中间卡。只剩三张仍可能需要再抽，以「加速培欲」为准。达到局数上限、遇虹石、无券或费用不明时停止。 | 允许紫券兑换 · 开启<br>本次最多新开几局 · 直到满卡 | 连续抽中间卡曾实测。新入口只认当前舱，留舱停止与兑换保护已离线回放。 |

## 关卡复刷与素材（5）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **🔁 主线刷取**<br>[`StoryFarm`](../../assets/resource/base/pipeline/battle/story_daily.json#L2) | 自动选取三星战斗关，也可指定章节和关卡。按所选难度核对费用。默认速通到体力或关卡机会不足，缺速通票转逐场战斗。 | 主线难度 · 普通<br>主线选关 · 自动选择已通关三星<br>日常通关方式 · 速通<br>刷取限制 · 当前体力上限 | 指定普通 1-3、首领 1-18、困难 11-4 实机定位。普通实测拖条后取消，困难实测零次且体力足够时跳过。 |
| **🎪 活动关卡刷取**<br>[`CheckHomepage_Daily_Event_Battle`](../../assets/resource/base/pipeline/daily/daily_event_battle.json#L2) | 选最下方活动，在末尾挑战关上方找最后一个完整的普通三星关，每场 10 体力。默认优先速通，每场用 1 张速通票，缺票后逐场战斗。两种方式默认都刷到体力不足。未获三星即停，不买票、不补体力。 | 日常通关方式 · 速通<br>刷取限制 · 当前体力上限 | 简中实机轻拉后保留 2 个挑战，点中出包-4，体力不足回家。旧版五语选择 7/7 后取消，旧版有三星实战和速通记录。批量提交和缺票切换用回放验证。 |
| **🎯 重复刷当前关**<br>[`SweepFarmSelected`](../../assets/resource/base/pipeline/battle/sweep.json#L518) | 先选普通关卡和队伍，停在准备页。每场需 10 体力。默认先用速通票，缺票转逐场战斗。仅三星才继续，素材关请用各自入口。 | 日常通关方式 · 速通<br>刷取限制 · 当前体力上限 | 从 10 体力关准备页进入。实机核价后取消，手填和默认上限使用批量窗口回放。 |
| **🛠️ 日常观光工坊**<br>[`BattleWorkshopPreview`](../../assets/resource/base/pipeline/battle/challenge.json#L192) | 玩具和果冻共用工坊券，每场消耗 20 体力和 1 张入场券，最多 3 场。默认先用速通票，缺票转逐场战斗。 | 工坊分类 · 按开放情况选择<br>日常通关方式 · 速通<br>素材刷取限制 · 当前体力上限 | 实战 1 场。五语定位果冻锁标，实测未开放及挑战次数用尽分别提示跳过。批量费用与末票转逐场用回放验证。 |
| **🏋️ 日常健身中心**<br>[`BattleGymPreview`](../../assets/resource/base/pipeline/battle/challenge.json#L414) | 五种训练共用健身券，每场消耗 20 体力和 1 张入场券，最多 3 场。默认先用速通票，缺票转逐场战斗。 | 健身分类 · 按开放情况选择<br>日常通关方式 · 速通<br>素材刷取限制 · 当前体力上限 | 实战 1 场，另实机一次速通 3 场。分两次运行完成结算和零次回家。柔术、飞轮、心肺、瑜伽锁定实测跳过。 |

## 主线与活动推关（3）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **📖 普通主线推图**<br>[`CheckHomepage_Auto_Main_Story`](../../assets/resource/base/pipeline/battle/auto_main_story.json#L6) | 查找普通主线的 NEW，跳过剧情。三星才推进，直到没有可见新关、体力不足或低星。用药默认关闭。 | 是否使用体力药剂推关 · 关闭 | 实机跳过剧情。只找当前屏 NEW，困难首次推图未接入。 |
| **🚩 活动推图**<br>[`CheckHomepage_Auto_Event_Story`](../../assets/resource/base/pipeline/battle/auto_event_story.json#L6) | 选最下方活动，按入口文字进关并跳过剧情。只推 10 体力关，三星才继续。遇 0 体力关或没有可见 NEW 时结束。用药默认关闭。 | 是否使用体力药剂推关 · 关闭 | 实战 17 场三星。0 体力收尾已实测，活动关卡入口只认五语文字。 |
| **⚔️ 连续推关**<br>[`CheckIfAtBattleLevel_Auto_Battle_Only`](../../assets/resource/base/pipeline/battle/auto_battle_only_level.json#L19) | 请先选关并编队，停在战斗准备页。适合纯战斗挑战关。三星才进入下一关，直到没有下关、体力不足或低星。用药只支持已确认的 10 体力主线和活动关。 | 是否使用体力药剂推关 · 关闭 | 战斗准备和三星续关已实测。1 星仅有局部组合回放。 |

## 挑战与秘境（3）

| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |
| --- | --- | --- | --- |
| **🗺️ 秘境探险推关**<br>[`BattleExpedition`](../../assets/resource/base/pipeline/battle/expedition.json#L2) | 野露冰原使用当前队伍挑战可见的零体力新关。三星才继续，结束后自动检查 20、40、60 星宝箱。日志显示楼层与通关状态，第 21 层才是终点。 | — | 野露冰原 03～21 实战三星，40、60 星实领，20 星手领。新入口实测 21 层 63 星日志与回家，战后接领奖已回放。 |
| **🧗 全能试炼推关**<br>[`BattleTrialClimb`](../../assets/resource/base/pipeline/battle/trial_climb.json#L2) | 先选起始层并停在准备页。沿用当前队伍，挑战零体力关卡。仅三星才去下一层。到顶、低星或战败即停。 | 允许试炼三人队出击 · 关闭 | 从准备页验证 0、2、3 星分支。首战需手选起始层。 |
| **🗼 集结之塔推关**<br>[`TowerTeams`](../../assets/resource/base/pipeline/battle/tower_climb.json#L2) | 请先配置两支队伍，进入一次战斗再退出，回到准备页后启动。每层复核两队各满 5 人和零体力费用，三星才继续，不调整阵容。 | — | 实测已通关楼层连续两层。首次通关弹窗待补样。 |

## 共用模块

以下节点由上面的入口调用，任务列表不会重复显示。

- 公共主页识别 [`AtHomepage_Template`](../../assets/resource/base/pipeline/infra/mainpage.json#L2)
- 已知奖励弹窗 [`RewardPopupClose_Template`](../../assets/resource/base/pipeline/infra/rewardpopup.json#L2)
- 游戏内断线提示，核对 SSL 原文后最多重连两次 [`NavSslRetry`](../../assets/resource/base/pipeline/infra/mainpage.json#L81)
- 核对公会签到收据并关闭，支持三件和四件奖励 [`NavGuildSignClose`](../../assets/resource/base/pipeline/infra/mainpage.json#L293)
- 取消已识别的购买面板 [`NavCancelPurchase`](../../assets/resource/base/pipeline/infra/mainpage.json#L270)
- 转场重试与耗尽报错 [`FlowRetryFirst`](../../assets/resource/base/pipeline/infra/recovery.json#L2)
- 战前页面确认 [`BattlePreparePage`](../../assets/resource/base/pipeline/battle/prepare.json#L120)
- 结算分星，仅三星继续。低星、失败和未知结果停止 [`BattleThreeStars`](../../assets/resource/base/pipeline/battle/result.json#L100)
- 推关遇到剧情时跳过并复核 [`StorySkipMenu`](../../assets/resource/base/pipeline/battle/adventure.json#L2)
- 推关补体力，默认关闭。先小后大，耗尽停下，不使用虹石。小药实测，大药仅预览 [`StoryPotionMainOpen`](../../assets/resource/base/pipeline/battle/potions.json#L213)
- 逐项搜索、编队和派遣 [`WorkDispatch`](../../assets/resource/base/pipeline/daily/work_dispatch.json#L2)
- 普通任务开始前返回主页 [`CheckHomepage_Template`](../../assets/resource/base/pipeline/infra/mainpage.json#L35)
- 独立的日周活跃度诊断，仅用于开发核对 [`QuestAudit`](../../assets/resource/base/pipeline/rewards/audit.json#L2)
- 秘境结束后检查并领取星箱 [`ExpeditionRewards`](../../assets/resource/base/pipeline/battle/expedition.json#L386)
- 首场和后续速通、战斗共用场次计数 [`FarmReserve`](../../assets/resource/base/pipeline/battle/farm_count.json#L16)
- 指定主线章节和关卡，按编号翻页复核 [`StoryTargetChapterScan`](../../assets/resource/base/pipeline/battle/story_target.json#L2)

## 旧队列迁移

本地打包保留原配置。**首次启动前请备份原配置。** MXU 2.5.3 加载时会过滤失效的任务名和选项，同名任务会保留有效设置并补入新默认值。旧版的单场限制和仅预览可能失效，用药开关仍可能开启。

可以先做[只读队列检查](development.md#检查旧队列)，再按下表处理改名和合并。

| 旧功能 | 新版操作 |
| --- | --- |
| 体力与免费单抽 | 分别添加领取体力、每日免费单抽，直接查看游戏状态。旧的复查开关已移除 |
| 每日、每周、里程碑、活动任务、商城月卡 | 队尾仅添加一次「领取奖励」。只领取已激活月卡，不续购。通行证尚未开放，暂未接入 |
| 刷关前领取每日任务奖励 | 可单独添加「领取每日任务体力」。日活满 20 可领 20 体力，游戏会合领已解锁的后续宝箱 |
| 按需补日活、检查日周活跃度 | 不再自动补任务。进度检查仅用于内部诊断 |
| 领取打工产出、打工派遣 | 自动打工先领取再补到在岗目标，默认 5 项。没有只领取或预览模式 |
| 打工市集、培欲日常 | 改为打工市集购物、日常培欲。自动抽取 XP 卡须先打开目标舱室 |
| 普通或困难主线刷取 | 添加主线刷取，选择难度和选关方式。默认普通、自动选三星、用当前体力 |
| 观光工坊、健身中心 | 改为日常观光工坊、日常健身中心。启动即执行，最多各 3 场 |
| 准备页出击、全能试炼预览 | 对应连续推关、全能试炼推关，从准备页执行。推关不再设置场次上限 |
| 秘境探险星级奖励、回到主页 | 并入相关流程。秘境结束会检查星箱并输出楼层记录 |

目录由 [PI](../../assets/interface.json) 和[验收说明](../../tools/catalog/validation.json)生成。更新后运行 `.venv/Scripts/python.exe tools/pipeline_catalog.py --write`。
