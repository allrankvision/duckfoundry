# MicroDuck M2 通信评审

2026-12-21 · 对照本机 `reports/xgo-duck/index.html`《XGO-Duck 的 10 毫秒》与项目指导 1.2、2.1、2.2、2.4、3.2、4.1、5.2、7.1、7.2。本文是源码评审与历史证据复核。没有新增实测，没有更改控制参数或验收条件。

**建议先查板载 Linux 派发和 Bridge 发送窗口，单独验证舵机短写，SPI3 保留为对照方案。** 近期沿用 MCU 100 Hz 和主机 50 Hz。M2 的板载起坐轨迹由 MCU 执行，主机 50 Hz 的任务随模式变化，不能把每个时隙都算成一次模型推理。

| 想改善什么 | 现有证据 | 优先动作 |
|---|---|---|
| 主状态偶发缺号 | 第 157155 帧发前两次可写空间为零 | 查队列、确认、对端额度和调度。缩短舵机写包对该轮无效 |
| 状态齐全，控制仍漏时隙 | 约 20 秒静止记录中状态连续，Linux 漏 18 个控制时隙 | 同帧跟踪采样、收包、派发、MCU 采纳。优先复核高频状态查询和线程干扰 |
| 带力动作余量 | 15 路完整目标写可省 60 B | 保留同步读和保护字段，单独验证只写位置是否等效 |
| IMU 重复和头摆 | 原程序短窗中 2,003 对相邻帧有 140 对使用同一时间戳 | 将驱动同步、量程、滤波和任务相位分开对照，另测真实摆角 |

## 1　先看哪一段在等

Mac 通过 USB 或 Wi-Fi 观察板载应用。机器人内部还有两条独立的线。

- **板载 Linux ↔ STM32**　Linux 应用经 Router 和可靠串口链路传递指令与反馈。UART 是物理传输方式。Bridge 还负责消息调用、会话和路由。换 SPI 只直接作用于板内传输。
- **STM32 ↔ 15 路 HD-1910**　Serial1 使用 1 Mbps 半双工总线，目标写、状态读和扭矩操作占用同一条线。这里短写 60 B 不会把 Bridge 上的 262 B 主状态变小。

**实机卸力，12 月 19 日。** rt01 和 rt02 各 180,001 拍，15 次主状态首发受阻，14 次重试恢复。rt02 的第 157155 帧是唯一最终未发的主状态。两次检查都已取得锁并核过会话，均因可写 0 B 拒绝，合计耗时 4,099 µs。只知道两个检查时刻的空间，不能断言期间一直是零，也没有证据把事件认定为 Mac 断网、板间断连或 UART 误码。rt02 全程强制卸力，无位置目标写入。见本机 `runs/m2-controller-20261219-p0-rt02/probe01/` 下的 `detail.json`、`sketch/sketch.ino` 第 840–864 行和指导 2.2。

**实机原程序，12 月 20 日。** 20.029917 秒内主状态 2,004 帧无缺号，Linux 漏 18 个时隙。编号 4968 在 37 帧中重复回显，按 MCU 采样时间首尾相隔约 360 ms。回显不能证明该指令一直在输出。最后一次快照至末检另漏 14 个时隙，约 203 ms 的回调间隔发生在该段，需分开统计。见 `runs/m2-goal-p0return-20261220/README.md`。

**为什么同时看新鲜度。** 指导 2.1 记录过指令生效 59.9 ms、反馈来源已老化到 79.9 ms 的情况。后者越过项目 75 ms 时限。46 组离线回放中，7 组状态齐全仍过期，11 组有缺帧却按时通过检查。验收时同时统计缺帧、指令被覆盖、未调度和过期。保留原有时限与停机保护。

## 2　SPI3 能省多少

原报告第 03 节将 SPI3 列为定位瓶颈后的备选，顺序合理。以下只算原始字节的移位时间，UART 按 8N1，SPI 按 20 MHz 连续时钟。

| 数据 | UART 2 Mbaud | UART 4 Mbaud | SPI 20 MHz |
|---|---:|---:|---:|
| 240 B 基础反馈 | 1.200 ms | 0.600 ms | 0.096 ms |
| 80 B 基础指令 | 0.400 ms | 0.200 ms | 0.032 ms |

[官方报文定义](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/protocol.h#L51-L76)允许异常状态附加 19 或 21 B。常规基础负载在 2 Mbaud 时约占上行 12%、下行 2%。本机 rt02 经 RPC 封装后常规状态 262 B、命令 98 B，对应 1.31 ms 和 0.49 ms，仍未含可靠层帧头、确认、诊断与重发。两方向可并发，发送频率不同。不能把两个时间相加当成每个控制周期都能省下的时间。[状态接口](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/controller.py#L2482)的 `bridge_baud` 写死为 2000000。本机两次档案同样缺协商实值，见 `runs/m2-goal-p0baud-20261220/README.md`。

**最值得先查的是窗口。** 262 B 需要两个 256 B 段，尚余一段也可能拒发。若只剩 0 B，缩小几字节仍发不出。离线注入停顿的第二批 96 轮里，方法名缩短使 262 B 变为 255 B，两组各 3,072 拍。未发从 122 降至 86，旧依据过期从 128 降至 118，取用前被覆盖的指令却从 0 增至 8。这个反例适用于该模拟负载，不是 SPI 实验。见 `runs/m2-goal-p0isolate-20261220/bound/totals.txt`。

**硬件具备条件，软件还需验证。** 本项目构建使用的 [Arduino Core 1.0.0](https://github.com/arduino/ArduinoCore-zephyr/blob/1.0.0/variants/arduino_uno_q_stm32u585xx/arduino_uno_q_stm32u585xx.overlay#L221-L227) 已有 SPI3 从机节点，[Router 配置](https://github.com/arduino/arduino-router/blob/1278094/debian/arduino-router/var/lib/arduino-router/config/10-imola.conf#L5-L7)仍指向串口。`/dev/spidev0.0` 在目标 Linux 镜像是否可用尚待核对。[Arduino 示例](https://github.com/arduino/ArduinoCore-zephyr/pull/383)请求最高 20 MHz，读 512 B 的纯移位下限为 204.8 µs。MCU 要预装应答，Linux 必须发起时钟。每 10 ms 异步轮询一次就可能额外等待近 10 ms。同一事务不能返回基于刚收到的完整包计算出的结果。板上 RDY 与[启动握手](https://github.com/arduino/ArduinoCore-zephyr/blob/1.1.0/loader/main.c#L250-L273)共用，不能直接改作反向就绪信号。

**何时值得做。** 若逐段记录显示 UART 传输或确认持续挤占时限，先让 MCU 在独立任务中双缓冲同一份状态，SPI 只读，UART 保留唯一命令入口。带版本、序号、采样时间、长度和校验，比较同一序号何时可用，统计轮询相位、错包、重启恢复、CPU 占用和 MCU 超期。先测镜像本身的开销。若收益被轮询或 Linux 排队抵消，就保留 UART。

## 3　EasyDuck 值得借用哪一部分

[陆吾同步写](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/scs_bus.h#L126-L142)从地址 42 连写 6 B，位置之后的四字节每次写零。[EasyDuck 同步写](https://github.com/jlckfb/easyduck/blob/abe5a59bbfda8b7e6ebd19ecdb3f5a9a07fd83f7/runtime/duck-control/src/scs.rs#L267-L288)只改 42–43。两者相差 15 × 4 = 60 B。在 1 Mbps、8N1 下，每次完整目标写少 0.60 ms，相当于 10 ms 的 6%。这是线路余量，能否提前完成同一拍还取决于任务何时取样。

| 一次稳定使能写加一次完整读 | 写目标 | 读请求 | 回包 | 理论下限 |
|---|---:|---:|---:|---:|
| 陆吾 0.3.10，每只读 7 B | 113 B | 23 B | 195 B | 3.31 ms |
| 陆吾读法，位置短写 | 53 B | 23 B | 195 B | 2.71 ms |
| M2 扩展读，每只读 10 B | 113 B | 23 B | 240 B | 3.76 ms |
| M2 扩展读，位置短写 | 53 B | 23 B | 240 B | 3.16 ms |
| EasyDuck 逐只读取 15 B | 53 B | 120 B | 315 B | 4.88 ms |

- 每组同步写为 8 + 15 × (1 + 写入宽度)，同步读请求为 8 + 15，每只回包为 6 + 读取宽度。[EasyDuck 常规读](https://github.com/jlckfb/easyduck/blob/abe5a59bbfda8b7e6ebd19ecdb3f5a9a07fd83f7/runtime/duck-control/src/scs.rs#L440-L465)逐只读取 56–70，另有电压温度慢读。表格比较相同次数的读写，未计慢读、转向、间隔、解析、切换扭矩和错误重试，不能据此给整机速度排名。
- 本机 `experiments/m2_status_survey.py` 第 109 行和 rt02 的 `sketch/scs_bus.h` 第 324 行表明，实际调用读 56–65。不能只看配置头中的 7。该路径保留电压、温度和状态等诊断。rt02 卸力常规路径每拍另有 8 B 关扭矩广播，加 23 B 请求、240 B 应答为 271 B，恰巧也为 2.71 ms，与表中短写场景不同。
- [回包计时](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/sketch.ino#L795-L820)从读请求发送完开始，6 ms 是轮询退出阈值。完整应答包含在窗口中。循环内休眠 100 µs，循环后还会解析，实际可能越过阈值。漏回时估算 7.36 → 6.76 ms，短写后仍超过 150 Hz 的 6.67 ms 周期。200 Hz 只有 5 ms。先保留 100 Hz 和完整反馈。
- [HD-1910 寄存器表第 2 页](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/HLS_HD-1910_Memory_Table_v2026.12.02_zh.pdf#page=2)将 44–45 列为目标电流，46–47 列为运行速度。上电值和软件写零可能不同，手册中的零速描述还需和具体位置模式、固件行为核对。仅写位置会保留旧值。先核对模式、冷启动、重连、重新使能前后的读回，再在独立受控条件下验证限流、速度、跟踪、过冲、异常退出。未证明等效就保留长写。可借鉴[使能前预写与读回](https://github.com/jlckfb/easyduck/blob/abe5a59bbfda8b7e6ebd19ecdb3f5a9a07fd83f7/runtime/duck-control/src/scs.rs#L379-L399)，保留 M2 已有首目标和扭矩核对。
- 原报告第 05 节的两路 1.84 ms、三路 1.21 ms 适用于 7 B 读取和独立并行硬件。按 M2 的 10 B 读取，最忙一路 8 只和 5 只，长写下限分别为 2.08 ms 和 1.36 ms。插座数量不能证明有独立 UART 和收发器。[原装型号规格](https://wiki.xgorobot.com/uploads/downloads/hardware/actuators/HD-1910-C001_Datasheet_v2026.09.07.pdf#page=4)最高列到 1 Mbps，暂不升波特率或改板。

## 4　陆吾上游有哪些遗漏

核对时 [runtime 主线](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/tree/6186a14d53d3c4631651c33c76942721df454c82)仍为 2026-12-08 的 0.3.10，与原报告一致。本机 12 月 7 日归档的 `version.txt` 是 0.3.9，控制器、报文、IMU 和总线关键源文件与该版本匹配。M2 有自定义修改，归档不能证明当前板上运行版本。[两版差异](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/compare/c6457d288dd3a9b2869747665000f0164d61cc0c...6186a14d53d3c4631651c33c76942721df454c82)没有将 Bridge 改成 SPI，也未采用两字节目标写。[开放 PR](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/pulls)中未发现已可直接采用的传输修复。

### 先复核 Linux 上的三个改动

1. [高频内部状态查询](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/motion_access.py#L973-L1023)改用 [lease_status](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/controller.py#L2396-L2422)，降低控制权续期和语音检查的锁内工作量。普通网页查询仍可能走完整状态。M2 已有轻量外部查询，需再查内部调用者、频率和持锁时间。先核对精简前后所有保护判断是否一致。
2. [主程序线程分配](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/main.py#L37-L51)试图隔开策略与 Web、Bridge 等线程。本机 rt02 的 `host/controller.py` 第 2238–2262 行会在姿态或影子模式下切换核心。移植前检查每个线程实际可用的核，避免继承单核限制或把控制和回调放回同一核。已有 1 ms 的 Python 切换间隔与串口服务线程的 1 ms 休眠是两处不同设置。
3. [空闲模型预热](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/controller.py#L2336-L2375)在非动作准备期最多 5 Hz，且要求剩余预算超过 12 ms。M2 的 `experiments/firmware/posture_controller.py` 已在 `posture_v1` 和卸力观察期跳过预热。先查普通空闲和策略模式是否实际执行，再比较尾延迟与首次动作延迟。不能据此解释历史漏槽。

### 传感器、故障和动作应分别移植

- **IMU。** [新版驱动](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/qmi8658.h#L132-L205)启用同步读、约 24.2 Hz 低通和 ±8 g。[DQS2 版本 3 解码](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/wire.py#L102-L124)按 4096 LSB/g，旧版按 16384。M2 的 `experiments/firmware/m2_local_entry.h` 和归档 `measured_seat_session.h` 仍有 16384，`m2_time_echo.h` 还检查版本 2。若仅替换驱动且沿用旧比例，1 g 会变成 0.25 g。先核 MCU、主机、记录与回放的版本、姿态和 1 g 标准帧。再分测采样相位、滤波延迟和饱和。M2 已有复位回读和全零恢复，[全零故障报告](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/issues/9)、重复时间戳和真实头摆是三个不同问题。
- **故障显示与校准。** [更新记录](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/docs/CHANGELOG.md#L3-L11)区分短时与持续编码器告警，新增低电提醒和调整低压保护。可借用逐 ID 提示与[校准后使能前回读](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/sketch.ino#L303-L373)。有效应答但位置越界只在校准中单独识别，不扩大正常控制的有效范围。总线电压和延时提醒不替代逐路低值、带载瞬态和停机判断。保留 M2 的命令时效检查，[上游普通命令](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/sketch/protocol.h#L51-L58)不会单靠 TTL 过期。
- **动作。** 两版的 getup、sitstand、roulade 权重变化，walk 未变。[起立判据](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/python/controller.py#L1975-L2012)有连续稳定和超时两条退出路径，应用结束不能自动计为 M2 验收成功。[仰卧失败个案](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/issues/11)涉及颈部 30 号舵机抵地。新旧模型应按同一起姿、地面接触、颈部负荷、保护和延迟对照，单列退出原因。迁移前按关节 ID、零位、方向、单位复核，注意左右腿顺序差异和 34 号喙部。
- **训练与机身。** [训练仓库问题](https://github.com/LuwuDynamics/xgoduck_rl/issues/1)涉及旧配方下的关节限位，[改动提案](https://github.com/LuwuDynamics/xgoduck_rl/pull/2)尚未合并。可在起坐和翻身评估中增加持续抵限、低速高负载时间，保留固定机械限位对照。[硬件仓库](https://github.com/LuwuDynamics/xgoduck_hardware/blob/082243a2bc5dbabfc5103d01311c696b5ea846b4/README_CN.md#L79-L124)分别标注扩展板和机身版本。使用仿真模型前核对质量、质心、IMU 安装和实际载荷。
- **通信反例。** [官方历史复核](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/blob/6186a14d53d3c4631651c33c76942721df454c82/docs/ai-validation.md#L12-L19)曾通过修正重复注册兼容性消除周期重连。[Issue 8 的跟进](https://github.com/LuwuDynamics/xgoduck_runtime_arduino/issues/8#issuecomment-7222543616)中，另一台机器报告的测试条件有 1 Mbaud 和停用 ADB，较长时间无错误后仍有异常。不同版本、症状和变量不能直接归因于线速。若出现解码错或断连，单独检查串口错误、供电、版本和重连。

## 5　下一轮如何最快作决定

1. **复用已有诊断。** 先核对实际运行文件、Router 参数与协商值、复位和重连计数。复用 M2J2 已准备的卸力记录，列清仍缺的时间点。按序号记录 MCU 采样、写前队列和确认、Linux 回调进入及锁内完成、选取反馈与提交、MCU 入槽与取用。各端用自己的单调时钟，跨端按序号关联。保留异常前后短窗，停采后导出。
2. **一次只动一项。** 用相同负载比较无读回、完整查询、轻量查询，随后分别比较线程分配、模型预热、串口事件唤醒。若主机晚发，先减锁内工作。若已入槽却晚取，先查控制线程相位。若确认或窗口持续受限，再做 SPI 只读对照。不要同时换线、改线程和换 IMU。
3. **单独评估短写。** 先核寄存器等效，再在同一姿态和同一负载下比较 6 B 与 2 B 写法。记录请求完成、首末回包、完整掩码、超时、输出时刻、位置误差和保护行为。卸力且不发位置目标的记录不能验证这项收益。
4. **验收看尾部。** 每组同时列样本数、P50、P99、P99.9、最大值及异常原始计数。以来源年龄、采纳间隔、过期与覆盖、漏调度、保护触发和 MCU 周期超限决定取舍。短窗只定位，稳定性再用同条件长窗复核。所有方案均待独立验证。

原报告第 01–02 节的关节映射、单一控制权和动作回退值得保留。第 03–06 节的理论预算应分别注明封装层、实际启用的读取宽度、使能状态与时钟。当前结论不改变任何反馈采纳状态、部署许可或带力测试条件。
