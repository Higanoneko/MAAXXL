# 关闭游戏、模拟器和助手

「日常」和「日常Lite」的最后一项会关闭 XXL 和当前模拟器，保留 MAAXXL。如果还要在模拟器中继续操作，请先取消「关闭模拟器」。

手动添加「关闭游戏」时请放在队尾。三个选项独立，下表列出单独添加时的默认值。执行前无需回到主页。

| 选项 | 默认 | 作用范围 |
| --- | --- | --- |
| 关闭游戏 | 开 | 在当前 ADB 连接上检查并停止 `com.nightfun.xxlwoofia`，已经停止时跳过 |
| 关闭模拟器 | 关 | 关闭当前 Windows 本机实例，其中其他应用也会停止 |
| 关闭 MAAXXL | 关 | 退出发起本次任务的客户端，会影响它的全部队列。先保存设置 |

## 模拟器适配

请在控制器中选择模拟器自带的 ADB。独立 Android SDK、无线设备、转发到远端的 ADB 和不能核对身份的管理器均不支持自动关闭。多开时不用手填编号。

| 模拟器 | 同目录管理器 | 读取实例 | 只关闭目标编号 N | 验证范围 |
| --- | --- | --- | --- | --- |
| MuMu | `nx_main` 或 `shell` 下的 `MuMuManager.exe` | `info -v all` 和 `info -v N` | `control -v N shutdown` | Windows 实机关机，旧目录用模拟数据 |
| 雷电 | `ldconsole.exe` 或旧版 `dnconsole.exe` | `list2` | `quit --index N` | 多开模拟数据 |
| 夜神 | `NoxConsole.exe`，配合 `nox_adb.exe` | `list` | `quit -index:N` | 多开模拟数据 |
| 逍遥 | `memuc.exe` | `listvms` | `stop -i N` | 多开模拟数据 |

[实例核验](../../agent/finish/emulator.py)在关游戏之前固定连接和 PID。MuMu 以管理器报告的本机地址、端口和运行状态核对唯一实例。雷电、夜神和逍遥先按常见本机端口找到候选，再通过厂商的定向 ADB 与当前控制器比较 Android 启动标识。系统不提供该标识时要求返回的 ADB 序列号完全一致。雷电接受 `emulator-N` 形式的本机连接，有额外的安装路径、编号或虚拟机 PID 时必须一致。

提交前复查连接、实例列表和进程，最多提交一次关闭命令。关机后最多轮询 30 秒，只有管理器确认目标停止才继续退出客户端。断线、编号重复、实例重启、任务取消或未知返回值都会停止后续操作，不会按进程名批量结束应用。非标准端口和自定义安装布局可能无法识别。遇到这类情况可只打开「关闭游戏」。

## 已验证范围

MuMu 实机从游戏主页执行，5.75 秒内确认游戏、播放器和 Android 均停止。其他八个实例的运行状态保持不变。[命令测试](../../tests/runtime/test_emulator.py)覆盖多开、连接切换、错误地址、PID 变化、取消和回执丢失。其他三家尚未在真实安装环境下关机。

[宿主动作](../../agent/finish/plan.py)使用 MXU 的 `MXU_KILLPROC_ACTION` 或 MFAAvalonia 的 `KillProcessAction`。前者请求退出，后者直接结束自身进程。[隔离测试](../../tests/runtime/test_finish.py)确认动作和参数，只验证宿主收到请求。宿主不认识该动作时会保留客户端。

## 实现依据

关闭命令参考 [MAA 的模拟器管理实现](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/b0bc1f3057811b81ed0006f7d48d66ba5856b8f8/src/MaaWpfGui/Helper/EmulatorHelper.cs)。各厂商的命令格式见[雷电控制台](https://help.ldmnq.com/docs/LDPlayer-ming-ling-hang-kai-fa-zhe-shi-yong-shuo-ming/n)、[雷电定向 ADB](https://www.ldmnq.com/forum/30.html)、[夜神命令行](https://support.yeshen.com/zh-CN/qt/adb)和[逍遥 MEMUC](https://www.memuplay.com/blog/memucommand-reference-manual.html)。
