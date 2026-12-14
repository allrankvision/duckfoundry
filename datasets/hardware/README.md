# M1.5 硬件健康档案

[打开脱敏汇总数据](observations-v1.json) · [查看 0x02 复盘](../../docs/m2-encoder-diagnostics.md)

这是单台 XGO Duck 的离线观测。硬件档案独立于动作结果。第 13 轮成功落座只用作比较，不代表所有舵机已确认健康。第 15 轮倒地后仍需检查，未授予起立能力。

## 离线复核

在仓库根目录使用 Python 3.10 以上版本，以下命令只依赖标准库，不连接设备。输出应使用未占用的文件名。

```sh
python3 experiments/hardware_panel.py datasets/hardware/observations-v1.json health.html
python3 -m unittest discover -s experiments -p 'test_hardware*.py'
```

在浏览器中打开生成的文件，可按舵机和采集批次查看错误、覆盖率及报警窗口。可选浏览器测试需要 Node、playwright-core 和 Chrome。将面板生成为指定目录中的 index.html，再运行 `node experiments/verify_hardware_panel.cjs 目录`。通过 CHROME 指定本地浏览器可执行文件。

## 数据边界

|项目|本次记录|
|---|---|
|输入|45 份 trace.json 与两份相互重叠的卸力 JSONL|
|反馈|132,135 条输入，去重后 76,667 帧，合并成 31 组|
|有效时长|累计上力 241.628 秒，其中 177.538 秒具备连续报警码观测|
|报警码缺失|9,994 帧，保留缺失，不填零|
|历史事件|24 次 BIT1 上升沿，涉及 12 个编号，没有完整暴露时长|
|轨迹事件|5 次带载 BIT1，4 次与历史日志的序号、编号、状态和代码相匹配|
|健康判定|12 路待排查，14、20、23 号为未知。未认定任何一颗已损坏|

批次编号仅代表导入顺序。batch-11 对应第 13 轮，batch-13 对应第 15 轮。两类事件不相加，跨重启的序号可能复用。所有五次报警下一反馈均清零，两次板端采样间隔超过 100 毫秒。下一帧清零无法证明异常只持续了一个控制周期。三次在连续的 51 帧窗口里反馈位置不变，一次有四个位置读数，另一次仅有两个上力帧。单靠位置不足以归因。

- 以主机单调时钟、启动区间、反馈序号和板端采样时钟去重。同键但观测冲突时中止。单次导入只允许一台设备，旧数组轨迹依赖清单声明的 15 路顺序。
- 分母仅累计同一段里连续、同上力状态、板端间隔小于 75 毫秒且该舵机两端在线的区间。报警暴露还要求两端具备报警码。跨段不插值。主机延迟另记。
- 每小时折算值仅描述本批短窗口。样本由动作测试与故障退出构成，不能外推到长期故障率。跟踪误差取上力时绝对误差的第 95 百分位，动作阶段和目标变化都会影响它。
- 启动快照中的电压、温度与报警时刻分别保存。仅第 15 轮具备同一应答的 ERROR 与寄存器 65 对照。根因保留空值，待有换件对照或厂商证据再更新。

## 本地数据与准入边界

原始档案只在本地保留。采集端将同一台设备的相对路径列入清单，包含 device、motor_ids、sources、survey_files、fixtures、reference_sha256、paired_trace_sha256 和 fall_review。现有构建器专门核对本案例的启动快照、参考轮和同帧记录，不能直接把其他机器套入本案例。

```sh
python3 experiments/hardware_health.py --inventory datasets/hardware/duck-01.json --output runs/hardware/duck-01
python3 experiments/hardware_summary.py runs/hardware/duck-01/health.json summary.json
```

第一条需要本地清单和完整私有归档。生成按来源分组的 telemetry.jsonl.gz、带来源哈希的 health.json 及离线 index.html。第二条导出固定测量字段和批次别名，仍须人工审核。公开目录不包含原始轨迹、设备串号或现场影像。

hardware_gate.assess 只提供额外的阻断理由。缺失、错配、超期、待排查、未知或仅有历史归档时均阻止新的起立预检。当前归档工具不签发放行记录，别名由操作环境指定，未自动绑定物理设备。必须另做现场检查、标定、有效期内的能力复核及原有实时保护。不要手改历史状态解除故障。

[供电与姿态汇总](supply-and-posture-v1.json)分开记录历史 BIT1 前序、缺失的独立电压观测、主机模拟的支撑丢失与外力反例。成对数值按最小值和最大值排列。电机指标按轴秒统计，机身与膝部汇总按整机秒统计。姿态模拟按单轮记录，不能计入真机连续验收。详见[复核方法](../../docs/m2-encoder-diagnostics.md)。

[落座支撑敏感性](seated-support-sensitivity-v1.json)仅含主机模拟。两个方案在不同的被动摩擦参数附近各复核八组条件。自由体跨轮连续，判据允许坐姿时躯干分担载荷，继续下一轮仍需模拟接触力。另列原严格判据及原恒定摩擦对照，均未通过。
