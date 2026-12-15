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

[连续会话与真机卸力诊断](observed-session-v1.json)将两段只读采集、历史故障注入和模拟分开。时间均为相对间隔。三种异常窗口可以重合。五轮连续模拟使用同一控制器，额外时序对照未计入主表。主机超期与 MCU 超期独立计数。详见[诊断方法和局限](../../docs/m2-encoder-diagnostics.md)。

[启动字节与五轮落座复核](boot-and-landing-v1.json)把一次卸力启动、模型摘要、板端 Linux 只读回放和按坐姿选择的后验实验分开。C00–07 为八个坐姿，C08–11 为延迟变化，C12–13 为头部时间常数，C14–21 为摩擦变化。分类 screen 表示通过摘要检查，entry 表示复起入口不符合，load 表示脚载不足，both 表示两者同时出现。每条分别报告轮数和最小脚载比例。单次启动重复上报只算一次。模型数值通过不代表实机验收。详见[采集、评分与失败案例](../../docs/m2-encoder-diagnostics.md)。

[正常卸力后的第二种模拟坐姿](simulated-restart-v1.json)保留两组前后配对的判定和首轮脚载歧义。retrospective 为已分析的 16 组，new 为固定规则后新增的 16 组。分类沿用前表。dual_stream 来自独立评分过程，控制与观测来自同一物理模型。force_ambiguity 中仅观察跨度取自实机卸力状态，脚载全部为模型值。

## 固定模型与卸力后复起

[固定标定汇总](fixed-calibration-v1.json)与[复盘](../../docs/m2-encoder-diagnostics.md)记录模型修正、双流核验、反馈拒绝、延迟送达和备选方案失败。各批次复用部分起点与模型。请按组阅读，不能相加估算真机成功率。

- `neck_history` 是历史反馈和短时模拟的回顾性比较。静态假设 1297、1296 与瞬时极值 1277 是颈俯仰编码值。
- `previous_model` 的 record 为原模型。neck、sole、knee 分别只固定颈部、脚底、膝部。lower、upper、observed 对应 65.934°、66.198°、67.692°。tau040 只把头部接触时间常数改为 40 毫秒。
- `fixed_model` 为固定标定后的条件计数。off_support 表示已观察到卸力后承重不足。short_series 表示记录未达到五轮。两类按独立评分的首次失败计数。
- `veto_replay` 只使用存档反馈。另用 `veto_closed_loop` 记录重新执行闭环的结果。两类实验均限于仿真。
- `paired_model` 的 screened 为参与筛选的摩擦网格，withheld 为未用于选择的交错网格。original、alternative 分别指保留方案与未采纳备选。remaining_false_candidates 只覆盖本次配对实验中跑满五轮且评分不合格的序列。
- `delivery` 只扰动模拟反馈送达时刻。linux_replay 为板端 CPU 回放。wire_parser_synthetic 为[串口字段比较](../../docs/m2-wire-review.md)的模拟测试。均不代表实机动作或独立线路测量。

## 首轮自由准备与历史报警关联

[首次起立与复起](free-start-v1.json) · [两次正常卸力回放](passive-release-v1.json) · [报警和整机反馈配对](alarm-linkage-v1.json) · [方法与边界](../../docs/m2-encoder-diagnostics.md)

- 首次起立数据来自仿真。after_settling 包含参与选择的条件，new_conditions 在参考固定后生成。stress 为保留的压力测试。eligible 只表示模拟入口条件满足。five_free_cycles 按完整序列计数。原始帧计数包含对照和中断，不能据此估计实机成功概率。
- 回放中的漂移为相对首次卸力时刻的编码增量。正值代表原码增加。四轴顺序为两侧髋俯仰和膝关节，先左后右。拟合样本只有两条相近轨迹，各参数组合反复使用这两条记录。摩擦模型未通过独立实物检验。
- 报警配对中的微秒值为相邻采样或首个卸力反馈的时间差，无法表示报警持续时长。整机同步写入计数不覆盖单轴写入。旧日志配对只补充既有事件的时间关系，不能增加事件总数或补出缺失的逐帧状态字节。

## 准备期回包、启动一致性与复起时序

[复核方法](../../docs/m2-encoder-diagnostics.md) · [准备阶段](preparation-replies-v1.json) · [启动档案](boot-evidence-review-v1.json) · [交接时序](restart-timing-v1.json) · [坐姿几何](seated-geometry-crosscheck-v1.json) · [足高敏感性](static-height-sensitivity-v1.json)

- 准备阶段按原固件和三个候选的顺序列出相同异常下的拦截数。真实档案只提供准备节拍。其余故障与回复延迟来自模拟串口。三类测试可能包含相同故障机理。
- 启动记录中的 14 对模拟时序、20 个附加负例和 6 份同源完整实测档案分别计数。比较通过只表明允许核对字节。实物身份、供电中断和故障根因需要独立证据。
- 两种准备时长的动力学结果对应同一批开发输入。处理时间按微秒记录。帧总数含边界和停止条件。候选生成、独立模型评分、板端执行和真机验收分别计量。
- 几何交叉检查中，误放和误拒按此顺序成对列出。正例为两脚均有正载且合计至少为体重的 90%。静态高度差按左减右计算，单位毫米。静止样本和重复积分不代表同样数量的独立实物实验。

[准备期 IMU 历史证据](preparation-imu-evidence-v1.json)保留逐段统计和模拟迟报结果。[本地否决对照](preparation-imu-v1.json)按候选 3、候选 4 的顺序列出同一批故障下的结果。首批 654 个输入与准备期回包复核重叠。额外 153 个输入包含实物静态快照和运动信号相消反例。实际校准值、逐帧数据和设备身份均未发布。
