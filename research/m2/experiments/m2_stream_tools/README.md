# M2 卸力通信离线联调

在已有 rt02 归档、Python 3.12 虚拟环境、Arduino 库、Bridge 0.5.0 wheel 和本地 Go 依赖缓存的 Mac 上，从项目根运行。Go 输入固定到 [Arduino Router 的公开候选](https://github.com/arduino/arduino-router/tree/471d48f27ef3e6421b843036c7009a4e66406ac3)，不能据此判断设备安装版本。仅使用临时私有 Unix 套接字和匿名管道。禁止将测试端点接入设备。

```sh
out="$(mktemp -d runs/stream.XXXXXXXX)"
sh experiments/m2_stream_tools/build.sh "$out"
.venv/bin/python -B experiments/verify_m2_stream.py "$out/read" \
  --pace "$out/pace" --relay "$out/relay" --at 1050 \
  --cases idle read up25 down25 up65 down65 up95 down95
.venv/bin/python -B experiments/verify_m2_stream.py "$out/sample" \
  --peer "$out/read/peer" --pace "$out/pace" --relay "$out/relay" \
  --at 450 --cases up25 down25 up65 down65 up95 down95
```

- 默认 1、2 Mbps，每字节 10 位，两个方向独立限速。握手也用固定模拟速率。上行 up 指向 Go，下行 down 指向 MCU。数字为冻结该方向的毫秒数。起点自限速进程启动计，用本机单调时钟核对是否与目标阶段重叠。调度和批量传输会影响相位。
- 原接收、派发、重试、回调与卸力取指分支在本机进程中运行。模拟 MCU 每 10 ms 尝试取指和上报，状态字段为合成读数，辅助消息按正常卸力周期生成等长载荷。没有真实传感器、推理、串口排空、独立 RTOS 线程或输出动作。
- 实际记录 3000 至 3063 共 64 拍，冻结后直接跳到 183350，压缩了中间的长时间观测。时效探针逐拍连续计数并映回快照编号。临时附加 MCU 事件见 mcu.csv。try 行含采样前可写字节、排队段、已发段、对端额度、确认及额度更新计数和毫秒时刻。其余 MCU 时刻用进程相对微秒。host.bin 是主机 M2H2 日志，时间为主机单调纳秒。两端按指令编号和反馈来源配对。
- read.json 的 complete 只代表读回和复验成功。trace_ok 表示主机日志可解析。两者成立后才按每个回调查证指令来源，生成 joint.json 和 verified.bin。保留未覆盖的派发、被覆盖指令和拒绝导出的批次。按 MCU 探针单独核对 75 ms 时效、顺序和停机，不由读回或导出成功推定验收通过。
- M2H2 保留所有派发与接收，另记一次停止的请求、信号设置完成、取得原锁、通知开始与返回、释放锁前后时刻。只有同会话、卸力通知正常返回且编号连续，才允许原工作线程在停止后拒绝一次派发，以及信号前已经进入的接收完成一次。旧 M2H1 仍按原规则解码。时间顺序检查不能认证来源。
- 在上面的命令中加 `--late-dispatch` 可将已唤醒的唯一工作线程暂停到停止返回，再让原派发函数检查一次。另用 `--cases read --stop-page 12` 或 `--cases read --stop-page 60` 在该页请求发完、尚未读取回复时执行停止，检查取消和拒绝导出。两种注入互斥。
- read.json 的 terminal 用主机单调纳秒，peer_stop 是模拟 MCU 的微秒与本拍待取条数。按指令编号和来源逐一核对全部回调，最后一条必须为来源零的停止，且下一次取指取到同一编号。batch 大于 1 表示停止替代尚未取用的普通指令。不能把两端时间直接相减，也不能把通知返回当作设备已卸力。
- 日志保留在本机。不要用合成状态、短窗口统计或名义速率预测现场发生概率。

## 固定帧号的分层暂停与短包对照

在完成上方工具编译后执行。两个端点都在私有套接字内，短包组只把方法名从 `duck_state` 换成 `dqs`，DQS2 状态字段、辅助调度规则、重试和保护保持原样。没有修改真实协议，实际使用前仍需要能力协商、兼容性与断线恢复测试。

```sh
.venv/bin/python -B experiments/verify_m2_stream.py "$out/wide" \
  --relay "$out/relay" --pace "$out/pace" --ms 1700 \
  --isolate baseline link router handler up down --trigger 3032 --hold-ms 65
.venv/bin/python -B experiments/verify_m2_stream.py "$out/short" \
  --relay "$out/relay" --pace "$out/pace" --peer "$out/wide/peer" --ms 1700 \
  --isolate baseline link router handler up down --trigger 3032 --hold-ms 65 --short-state
.venv/bin/python -B experiments/m2_stream_review.py "$out"/wide/*-*/ "$out"/short/*-*/ > "$out/paired.csv"
```

每轮只注入一处。实际停点因线程、字节分段和缓冲而有差别，触发序号相同也不能视为完全相同的传输时刻。

|条件|停止推进的对象|可复核位置|
|---|---|---|
|baseline|无暂停|正常调度对照|
|link|模拟 MCU 暂停链路收发和轮询，控制拍与报告任务仍继续|mcu.csv 的 trigger、resume、progress|
|router|Go 路由暂停从 Link 取数据，底层接收与确认继续|router.log 的 router_pause 和接收字节数。router_read_offset_B 从目标包首字节算，可能只读了包的一部分|
|handler|Python 工作线程进入目标回调后，发布状态前等待|read.json 的 handlers，主机单调纳秒|
|up、down|分别暂停 MCU 到 Go、Go 到 MCU 的限速器输出|pace.log 的 wire_pause 和 wire，限速器单调纳秒|

- 先结束所有子进程，随后在 read.json 保存五份原始记录的 SHA-256，防止误混轮次。旧批次不补写。完整性校验不能认证数据来源。读回失败或任何日志不符时，该批不能进入联合比较。
- 复核器按两端各自顺序展开八位段号，配对首次覆盖该段的累计确认，核对冻结区 M2W1、M2C1 和主机记录。检测到重传、确认超前、会话切换或歧义时拒绝配对。限速器用归档协议库校验帧，不保存载荷。停机时的末段可能尚未确认，两个方向各自列明数量。
- 每轮只统计 3000–3063 的 64 拍。lost 是最终未发帧，refusals 按每次失败尝试计数。expired 先检查上一条仍在用的指令来源，incoming_expired 在本拍有新取指时检查新来源，阈值均为 75 ms。overwritten 是回调后同批被替代的指令。辅助发送按实际尝试组计，aux_max_us 是首次尝试到末次返回的最大跨度，包含最终失败的组。
- 在主机单调时钟上逐帧检查回调起止非负、有序，结束不晚于同一状态的发布请求，下一次回调不得早于前次发布释放锁后的打点。线路暂停另用限速器时钟核对。目标主状态须发送成功，上行首段或下行首次覆盖该段的确认帧须满足 `暂停开始 ≤ 首字节进入 ≤ 末字节进入 < 暂停结束 ≤ 首字节送出`。
- 对主状态拒发时已发未确认的最早段去重，up_us、down_us 分别为这些段与覆盖它们的确认帧在限速器的最长停留时间，从帧首字节进入到末字节送出。若 ack_pairs 为零，这两个量无可用样本。overlap_segments 只列这些最早段中符合上述整帧条件的段号，可能与目标首段不同。不能据此将其余拒发归因于线路暂停。
- 保留逐轮结果与反例。不能把模拟缺帧比解释为实机概率，也不能用主机发布完整、延迟缩短或读回成功替代控制时效和实际停机检查。

### 主机提交到执行的等待

仅在 `--isolate` 下加 `--queue-trace`。使用原 262 B 条件可将前述命令的选项设为
`--ms 1700 --isolate baseline handler up down --trigger 3032 --hold-ms 65 --queue-trace`，另起新目录改为 95 ms。默认两档 1、2 Mbps。复核仍用 `m2_stream_review.py`，可混读旧轮，旧轮的新增列留空。

固定 Bridge 0.5.0，仅在本轮实例包装 dispatcher.submit。queue.json 逐行数组字段依次为通知方法、主状态序号、MCU 采样微秒、提交前主机单调纳秒、工作线程回调入口主机单调纳秒、提交是否成功。仅记录 3000–3063 的主状态。原回调及单线程执行次序保留。两次打点之差包含提交开销、等待前序任务和线程调度，无法拆出纯队列驻留，也不含提交前解析时间。探针本身会改变调度。

复核器要求第六份 SHA-256，并逐帧对齐成功发送、handlers 和 host.bin 发布记录。允许下一帧在前一回调内提交，其回调入口须在前一发布释放后、本帧进入处理区前。提交失败、缺记录或时序冲突均拒绝。queue_count 为记录数，queue_max_us 和 queue_peak_seq 为最长等待微秒和对应主状态号，queue_ge_10ms 为等待至少一拍的帧数。旧依据年龄仍用模拟 MCU 自身的时钟。

## 捕捉长窗口第一次异常

在本机用下列命令准备独立的 rt02 无驱动草图，复算虚拟长窗口，再通过私有套接字跑一组短窗口。使用新目录，编译后的程序仅供离线检查。

```sh
src=runs/m2-controller-20261219-p0-rt02/probe01/sketch
out="$(mktemp -d runs/incident.XXXXXXXX)"
.venv/bin/python -B experiments/m2_incident_trace.py "$src" "$out/sketch"
.tools/unoq-bench-build/arduino-cli compile --profile default --config-file .tools/unoq-bench-build/cli.yaml --build-path "$PWD/$out/build" "$PWD/$out/sketch"
.venv/bin/python -B experiments/verify_m2_incident.py "$src" "$out/long"
sh experiments/m2_stream_tools/build.sh "$out"
.venv/bin/python -B experiments/verify_m2_stream.py "$out/paired" --pace "$out/pace" --relay "$out/relay" --ms 1700 --isolate baseline handler up down router link --incident --queue-trace
.venv/bin/python -B experiments/m2_stream_review.py "$out"/paired/*-*/ > "$out/paired.csv"
```

- M2C1 保留第 3000–3063 拍的回调和取指明细。M2I1 从第 3000 拍起另外滚动保存 40 拍，首个触发之后再留 12 拍。早期触发可不足 40 拍。若测量先结束则按实际末拍封存，无触发只留尾段。不会因后来的拒发重新开窗。记录当前取用的指令和同批条数，覆盖项的具体编号只能按其他证据判断。
- 触发原因可叠加。1 为报告线程首次主状态最终拒发已被控制线程看到，2 为同拍多条，4 为旧来源年龄或旧指令沿用时长达到 75 ms，8 为新采纳来源达到 75 ms，16 为指令编号未加一，32 为反馈来源时间未前进。报告拒发帧号和控制线程看到它的拍号分开。末尾拒发可能在最后一拍之后才报告，始终独立核对 M2W1。这个窗口不包含全部故障。
- 草图只增加诊断观察，不调整过期判断、重试和时钟。取指、广播卸力调用前后、采样和监督检查均为 MCU 单调微秒。调用区间包含串口 flush，无法证明舵机接收或机械停稳。本机联调未调用舵机总线，两个时间均以采样时刻占位。长窗脚本使用原监督器和合成 10 ms 输入，不能复现历史缺帧的原因。
- 另在临时草图两个总线发送点按完整字节核对广播卸力及需要的只读查询。非法请求、短写锁存失败，禁止继续绑定或导出有效记录，仍可广播卸力。已经排队的应答不能撤回，程序未调度或串口阻塞时这些检查不能独立停机。不得据此放开带力测试。
- M2I1 在原块之后从字偏移 3253 开始。8 字头后每拍 18 字，最多 728 字。主机使用 Capture(..., with_incident=True) 显式启用。仍在同一 15 秒预算内双读、复查标记和会话，满窗多 38 次分页。新旧联调需要各自匹配的 peer。导出按指令号及来源时刻配对，分开报告未见状态，绝不把导出成功计作验收。

## 加入主机滤波和 50 Hz 策略计算

从项目根目录使用独立的 Python 进程。需要上面的原始归档、CPU 版 ONNX Runtime、本机 m2-independent-emn1auk4 中的 8 个模型与配套库。传感器回放另需 m2-controller-20261218-onsite/diag01。摘要见 [shadow.json](shadow.json) 和 [输入提取器](../m2_shadow_load.py)。不启动 App、外设、设备路由、语音、摄像头或 Web 服务。原始数据和张量留在 runs 下。

```sh
out="$(mktemp -d runs/workload.XXXXXXXX)"
sh experiments/m2_stream_tools/build.sh "$out"
.venv/bin/python -B experiments/verify_m2_stream.py "$out/sample" --relay "$out/relay" --pace "$out/pace" --shadow-load --sensor-replay --queue-trace --incident --ms 1800 --isolate baseline inference handler router link up down --hold-ms 95
.venv/bin/python -B experiments/m2_stream_review.py "$out"/sample/*-*/ > "$out/summary.csv"
.venv/bin/python -B experiments/verify_m2_stream.py "$out/stop" --relay "$out/relay" --pace "$out/pace" --shadow-load --cases read --stop-inference
```

- 去掉 `--sensor-replay` 可用静止合成输入。启用时只取历史 4997–5060 的三轴加速度、角速度与 15 个关节角，映射到本次 3000–3063 拍。速度和反馈目标均置零，使用模拟时钟和本次实际送达顺序，缺帧不补。前后有静态段，未复现真实转换时刻、校准或动力学。
- 启用 `--shadow-load` 的模拟端会生成可解码的辅助包。原控制器逐帧滤波，记录推理、预热和影子提交。每条实际派发另由 IdleClock 选择最新可用状态。进程只允许向本次私有连接发送与最新反馈目标逐字节相符的 DISARM，以及原终止时的零来源 DISARM。模型目标只存档。模拟端仍检查命令与采纳，不能用本机延时或返回值证明实际卸力。
- 主机线程切换间隔 1 ms。CPU、调度器、模型版本与后台服务均不能等同板上环境。推理停顿是在策略锁内定时等待，允许其他线程执行。只在首个到达触发序号后的推理入口注入，可能晚于指定帧。与阻塞接收回调、消耗 CPU 或持有解释器锁的情形分开。停止试验在策略锁内等待停止调用返回，之后放行推理，验证没有迟到的提交。
- shadow.json 存逐步输入、输出、来源、实际推理及预热区间（主机单调纳秒，另记线程 CPU 纳秒）。tape0–2.bin 使用原 M2T1 布局，在本机所有生产者停止后保存，未走板端封存服务。首帧可能早于绑定，旧 RX 记录延后一帧。结合 M2H2 检查时序和来源，拒收混批、错序、缺页、输入与预热不符。时钟窗按来源号计步，换源不代表超期。shadow_max_us 是包含策略锁等待、转换与记录的最长推理区间，单位微秒。idle_skipped 计首末之间跳过的时隙，adopted 还可能包括窗口前送来的第一条指令。

## 区分接收排队、计算和取用

在上节生成的临时目录中另开批次。三种 CPU 负载分别作用于策略推理前、接收回调中和接收回调持有控制器锁期间。按该线程的 CPU 时间计量，解释器仍可切换线程。它们模拟计算占用，不复现目标板模型执行时间。只向本地私有连接发送卸力指令。

```sh
for ms in 65 95
do
  .venv/bin/python -B experiments/verify_m2_stream.py "$out/cpu$ms" --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load --incident --queue-trace --sensor-replay --isolate baseline inference handler policy_cpu rx_cpu locked_cpu --hold-ms "$ms"
done
.venv/bin/python -B experiments/m2_stream_review.py "$out"/cpu*/*-*/ > "$out/cpu.csv"
.venv/bin/python -B experiments/m2_source_age.py "$out"/cpu*/*-*/ > "$out/ages.jsonl"
```

- 对同一指令按反馈帧号、采样时刻、指令编号逐段核对。主机只计算入队、回调、应用接收至派发的单调纳秒，模拟 MCU 只计算采样到命令收到和控制检查时的微秒。禁止跨时钟直接相减。主机入队后已用时间只是端到端年龄的下界。到达后等到下一拍也可能过期。
- 仅统计有提交记录的来源，包括未被取用的发送。selected 为同批最终取用，at_check_us 为取用后控制检查的年龄，覆盖项为 null。它与按控制拍统计的旧依据过期次数含义不同。不得据此丢弃 DISARM 或改动保护阈值。

## 连续时钟的本机长窗

```sh
.venv/bin/python -B experiments/verify_m2_stream.py "$out/long" --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load --incident --queue-trace --rates 2000000 --isolate baseline --sustain 1800
.venv/bin/python -B experiments/m2_sustain_host.py "$out/long/2000000-baseline"
```

- `--sustain` 使用秒，指定 1–1799 仅作预演。预演未满 1800 秒，且尚未过读取门槛时，期望拒绝正式读回。长窗包含约 30 秒启动和结束后继续派发的尾段，按 MCU 自身时钟计量，封存拍计入采纳而不再累计发送。合成静态状态、辅助包和协作式链路轮询不能等同实机独立线程。每轮需为数百 MiB 本机日志和额外内存预留空间。
- M2H2 上限 524288 条。控制器仍保留原滚动记录，另外在同一锁内把 tick、inference、submit 写入定长预分配区，结束时导出 events.bin。每个事件携带周期、单调时间及来源，推理另带 104 个双精度值，提交另带 15 个目标。读回须与 shadow.json、三份 M2T1 和 M2H2 核对。IdleClock 按来源 3000–182999 计数，预演的尾段可能仍在其统计范围。late_starts 最多 128 条，超出后总数单列。
- `m2_sustain_review.py` 可单独核对 MCU 记录。board.bin 不含完整 M2L1，需结合逐拍记录、seal 与 summary。M2C1 仍只保存前 64 拍，M2I1 保留触发附近或结尾，M2W1 最多 96 条异常尝试。任何溢出都须保留并拒收。两个长窗脚本退出码 2 表示证据不一致或缺失，1 表示原始记录自洽但存在拒收原因，0 仅表示未见这些异常。所有本机输出均不可作为实机验收。

### 控制记录本身带来的开销

在上述长窗命令末尾加 `--packed-trace` 做同条件对照。只适用于本机 `--sustain`。入队、主回调和辅助回调各预留每秒 100 条，推理、预热和取用各预留每秒 50 条，另留启动与结束共 90 秒。保持 Python 自动回收和原 75 ms 时效判断。队列允许工作线程在提交函数返回前进入。停机后还原逐条记录，容量另记在 read.json 的 packed_frames 和 shadow.json 的 packed_cycles。越界、重复回调、缺少回调或提交失败均拒绝导出完整记录。对照时分别看回收、入队前后空档、控制时隙与取用时效，不能以一次运行的差异认定原因。

### 只读诊断 M2W4

```sh
.venv/bin/python -B experiments/verify_m2_stream.py "$out/pooled" \
  --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load \
  --incident --queue-trace --isolate baseline link router handler up down \
  --hold-ms 95 --pool-diagnostic
.venv/bin/python -B -m unittest experiments.test_m2_pool_trace experiments.test_m2_pool_reader experiments.test_m2_pool_capture
```

- 只用于本机短窗，要求新编译的模拟端。保留原 DISARM 策略、链路和时效判断。准备临时草图时仅替换异常记录器、添加整组提交点、按 M2W4 固定边界分页。原 M2W1 仍在溢出时拒绝读取，两个格式互不回退。
- 96 个位置共用。主状态从前向后，辅助从后向前。一次主尝试最多移走最近的一组辅助。每类只保留整组前缀，计入重试成功，单次即成功不占位置。主组自身放不下时，之前为它移走的辅助不会恢复。前 8 个字依次为魔数、两类保留数（低字节主、高字节辅）、主辅漏行、主辅漏组、主辅首漏拍。未提交时禁止读取。两端均可能缺失。
- 每页仍须绑定同一标签，最长 40 字。双读 M2Q1 与 M2W4，前后核对 M2B1 和最终魔数。诊断只输出 diagnostic.json，与模拟端冻结副本逐字比对。状态为 diagnostic，禁止联合导出。用 decoded.omitted_rows、omitted_groups 和 first_omitted_seq 分别检查遗漏，顺序均为主、辅。complete_details 只表示异常尝试记录完整。即使没有遗漏，也没有完成命令采纳和独立停机验证。M2W4 本身不含独立的批次号，脱离原绑定和摘要不能证明同源。

### 本机上行交接

用本页开头的方式重新编译限速器。以下对照只用短窗、完整主状态、模拟卸力和同机管道。每次用新目录，不覆盖原始记录。

```sh
for mode in regular early; do
  extra=""
  if [ "$mode" = early ]; then extra="--flush-main"; fi
  .venv/bin/python -B experiments/verify_m2_stream.py "$out/$mode" \
    --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load \
    --incident --queue-trace --ingress --hold-ms 82 $extra \
    --isolate baseline postmain prewrite preread link up handler
  .venv/bin/python -B experiments/m2_stream_review.py "$out/$mode"/*-*/
done
```

- 原版在协作循环中轮询和写出。加 `--flush-main` 后，每次主状态成功入队且链路未暂停时，在辅助数据之前额外写出、轮询并再写出一次。不能抢占已阻塞的线程。postmain 暂停在主状态成功和可选刷新之后，prewrite 在轮询后写套接字之前，preread 在限速器 select 返回后读取之前。暂停会影响同线程其他工作。以复算确认是否命中目标帧，触发失败的窗口不能用于比较。
- ingress.csv 按模拟端微秒记录入队完成和轮询。只对同机进程显式记录的 CLOCK_MONOTONIC 纳秒比较轮询、写入与接收。pace.log 中的 delimiter 和 slice 覆盖握手、确认及载荷的全部编码字节，允许部分写和拆并读取。限速器内部线帧时间单独计算。
- trigger_poll_wait_us 是成功入队后到轮询前的等待。trigger_to_recv_min_us 与 trigger_to_recv_max_us 用首字节所在写调用的前后时刻约束到接收返回的跨度，含调度等待。trigger_until_last_input_us 从首段轮询前计到末字节所在接收返回。收包时间不代表内核可读时刻。读回成功不能证明 75 ms 时限通过。

### 主机停止顺序

下面的命令逐个运行。每个进程从已核对摘要的 rt02 载入真实控制器和模型，使用合成输入和只接受 DISARM 的内存接收端。第一轮必须复现原缺陷，第二轮才检验候选。只在新目录生成差异，保留归档与默认负载原样。

```sh
archive=runs/m2-controller-20261219-p0-rt02/probe01
.venv/bin/python -B experiments/m2_stop_candidate.py "$archive" "$out/candidate"
.venv/bin/python -B experiments/verify_m2_stop_candidate.py "$archive"
.venv/bin/python -B experiments/verify_m2_stop_candidate.py "$archive" --candidate
.venv/bin/python -B -m unittest experiments.test_m2_stop_fence
```

- 一次停止对应一个控制器实例。由独立外层调用 stop，在分配业务指令序号前决定是否接收新发送。已获准的发送可能在停止信号后执行，必须先返回。随后在原锁内取消会话，在锁外尝试退出独占模式并通知一次来源为零的卸力。并发停止共享这次尝试。停止后重新使用需新建实例。
- 不在通知或其同步回调内发起停止。同线程重入会置位并抛错，仍需外层完成停止。跨线程互等、传输不返回或应用清理提前中断时不能保证停止完成。显式异常会传给调用方，Bridge 静默丢弃时仍可能正常返回。sent、failed 只说明主机调用经过，不能据此确认板端取用或机械卸力。原有流量试验会替换停止函数，不能用于验证这里的原始竞态。

### 应用退出顺序与迟到日志

以下命令生成独立候选并测试控制循环、卸力时钟和日志线程。服务和通知用内存替身。不要运行生成目录里的 main.py。默认通信试验仍加载原版。

```sh
archive=runs/m2-controller-20261219-p0-rt02/probe01
.venv/bin/python -B experiments/m2_stop_candidate.py "$archive" "$out/lifecycle" --lifecycle
.venv/bin/python -B experiments/verify_m2_stop_candidate.py "$archive" --lifecycle
.venv/bin/python -B -m unittest experiments.test_m2_stop_lifecycle experiments.test_m2_stop_fence
```

- 仅对经摘要核对的 rt02 后段入口派生。卸力时钟推迟到服务启动时创建线程。启动或 App.run 退出时先发停止信号，再通知恢复服务取消，随后尝试控制器停止和线程回收。已启动的服务按原顺序各自清理。独立保留多个异常。未启动的 IPC 只关监听，避免等待未开始的服务。启动调用本身不返回、初始化途中断、已在传输中阻塞都仍可能妨碍清理。
- 日志入队与关闭共用检查，关闭后拒收并计入 late。满队列由写线程取出一行后自行补上结束标记。超过 2 秒仍未收回时报告超时。drained 只说明消费循环走到关闭文件之后，检查 emit_failures 和 skipped 才能识别部分失败。写线程退出也不能证明已可靠持久化。控制线程超时后仍会尝试断开和停止记录，不能把整个应用视为已退出。
- 只核对主机发起的终止顺序。即使调用正常返回，也没有 MCU 收到、取用、舵机失去力矩或独立支撑的证据。

### 长窗中的主状态停顿

重新编译两个本机工具，给下面的命令指定新的输出目录。全量短窗用来交叉核对，长窗不启用全量上行日志。读回、取指时效和停顿定位分别评分。

```sh
.venv/bin/python -B experiments/verify_m2_stream.py "$out/check" \
  --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load \
  --incident --queue-trace --ingress --gap-trace --rates 2000000 \
  --hold-ms 82 --isolate baseline postmain prewrite preread link handler
.venv/bin/python -B experiments/verify_m2_stream.py "$out/run" \
  --relay "$out/relay" --pace "$out/pace" --ms 1800 --shadow-load \
  --incident --queue-trace --rates 2000000 --isolate baseline \
  --sustain 1800 --packed-trace --gap-trace
.venv/bin/python -B experiments/m2_gap_review.py "$out/run/2000000-baseline"
.venv/bin/python -B experiments/m2_sustain_host.py "$out/run/2000000-baseline"
```

- 各进程在原有观测记录之外，单独预留 512 行循环记录和最多 128 份快照。每行 64 字节。仅计两端额外的行与快照元数据，各 4,229,120 字节。原有 wire、MCU 和队列日志仍随运行时长增长。到结束才将快照写入 peer.gaps 和 pace.gaps。运行时保留全部原保护。
- 主机记录调用提交前的单调时刻。相邻差达到 20 ms、跳号或固定正对照第 3008 帧时，提交返回后通过两条非阻塞私有管道各请求一次快照。按报文而非字节间隔触发。两端各每 32 行处理一次，退出时再读一次。极晚提交可能使最早的关键记录被覆盖，不能据此断言没有停顿。末帧之后的断流需要用封存和停止记录另查。
- 独立重建触发顺序。核对两端采集标识、文件摘要、重叠行、累计确认加排队数、数据段序号与双向确认。按两端分别记录的编码帧绝对偏移配对两段的首末字节，允许不同的拆写和合读。出现漏请求、溢出、窗口不足、未确认、重传、边界错位或跨批时拒绝输出完整定位。短窗另用原 m2_stream_review.py 验证注入。
- 轮询等待用模拟 MCU µs。写前、写入、读前、唤醒和读取使用同机 CLOCK_MONOTONIC 纳秒，结果换算为 µs。read_wait_min_us 是写调用返回到读取开始的非负下界。传输可能在写返回前完成。select 时长不能证明某一字节已可读。after_output_min_us 用相邻两次提交差减去末字节写出间隔上界，在两侧时钟速率相同的前提下估算本帧输出后至提交的最少等待。禁止将 Python、模拟 MCU 和线帧时间原点混用。各区间有重叠，不要相加。

## 区分两次重试判断

在新编译的本机 `--isolate` 试验加 `--retry-trace`。使用 `m2_stream_review.py` 复核清单、失败尝试和重试顺序。每个输出目录的 `mcu.csv.retry` 保存所有通道的失败判断，按帧号、通道、尝试序号关联 `mcu.csv`。短窗主状态统计限定通道 0 和帧号 3000–3063。读回阶段的事件另计。进程结束后写出，超过 32768 行则运行失败。

- pre_us 是第一次判断用到的已耗时间，newer 和 same 表示下一拍是否到期、会话是否仍有效。before 表示第一次判断拒绝，可以同时有多个条件不满足。
- 通过第一次判断后，原因 3 才让出执行。第二次判断按顺序检查下一拍、在线状态、会话、预算。newer、offline、session 表示提前退出，此时 post_us 留空。budget 表示到达预算，again 表示进入下一次尝试。两个耗时来自原表达式中的 MCU 模拟时钟，单位微秒，大包从帧起点算，其余从本次发送起点算。
- 记录会影响本机调度。不要将单线程结果外推为实机信号量或串口确认时序。

## 对齐主机确认与模拟板端处理

从项目根运行，工具使用本机缓存，Go overlay 只替换本次编译输入，归档不变。只支持同一台主机上的短窗。工具与 peer 必须配套。

```sh
out=$(mktemp -d runs/ack.XXXXXXXX)
sh experiments/m2_stream_tools/build.sh "$out" --ack-trace
CXX=clang++ .venv/bin/python -B experiments/verify_m2_stream.py "$out/batch" \
  --relay "$out/relay" --pace "$out/pace" --ms 1700 --isolate \
  baseline link up ackwrite down peerread router handler --trigger 3032 \
  --hold-ms 65 --retry-trace --ack-trace
.venv/bin/python -B experiments/m2_stream_review.py "$out"/batch/*-*/
```

- ackwrite 在触发后首次确认号推进时，暂停 Go 发送线程的写调用。peerread 让模拟板端继续发送和轮询，只推迟读入。link 会暂停整个模拟链路服务。各组均使用原重试和调度规则。
- Go 记录接收数据段、填写累计确认号、开始及完成写入。返回帧允许捎带确认。限速器记录最后一字节的发送调用区间。模拟板端在累计确认推进时记录总数、增量和时刻。日志不含载荷。数组各限 8192 条，超出时试验失败。
- 按连接起点展开序号，核对两端每次推进的前缀和写入次序。存在重传、缺段、记录混用或时钟矛盾的批次拒绝配对。停止后的尾部可能没有处理回执，保留缺口。C++ 两进程使用本机同一 steady_clock。Go 时间用单调差值，以数据到达和确认写回的先后夹住时钟偏移，假设短窗内无跳变且相对速率差不超过 0.1%。clock_span_ns 是参考时刻偏移区间宽度，其他时刻另加漂移余量。
- blocked 各列按主状态尝试次数计数。每次只定位最早未确认的已发段，不能代表整条队列。before_return 和 overlap 保留不确定性。未发段不配对。调用 m2_stream_review.review(folder, inputs=details) 后，details["ack_path"] 含每段与每次失败的证据，输出只用于离线诊断。

### Router 累计统计的对照

在空输出目录用 `sh experiments/m2_stream_tools/build.sh "$out" --stats-trace` 构建，联调仍传 `--segment-trace --ack-trace`。只适用于短时本机单连接。构建时从固定版本的 main.go 提取 serialStats 和 countingStream，在进程内每 5 ms 尝试调用一次 get()。没有统计 RPC 开销。保留调用起止时间，实际间隔随调度变化。先用 m2_stream_review.review 验证完整联调，再用 m2_router_stats.review 对照同批 router.log 中的 snapshot 和逐段记录。

统计快照先取上层已计数字节 R，再取本连接累计接受字节 A。相邻调用互不重叠时，在第 i 次取 A 的时刻，上层累计数介于 R[i] 与 R[i+1]。若 R 含前序连接的固定贡献 B，则 B 至少为 max(0, max(R-A))，至多为首个 R。代码返回已接受但尚未计入上层的字节范围。仅在同一进程、可靠连接代次不变、计数未回绕且没有其他流继续更新 R 时使用。上层可能已读走数据而尚未加计数，不能把差值当成实时窗口或确认延迟。最后一次采样没有后继，不报告范围。

### 双端编号复核

新建的 `--segment-trace --ack-trace` 批次需要用当前 `build.sh --ack-trace` 对应的工具，构建时先传输出目录，再传开关。限速进程在交付并解码 SYN 或 SYN_ACK 后，在对应 wire 行后追加 hello 行。字段依次为方向、类型、发送方编号、回显编号、最大载荷、窗口、支持速率掩码。方向 to_go 的发送方为模拟 MCU，to_cpp 为模拟 Router。只记录握手参数，不写业务载荷。

`m2_stream_review.py` 先按原规则复核累计段号，再核对握手与 Router 两端编号。handshake_matches_router 表示握手配对，mcu_link_snapshots 是有锁内编号的尝试数。零条时无 MCU 第三份对照。老记录没有握手字段时不补发结论。只适用一段从握手起完整可见的本机连接。编号可复用，不能证明启动身份，也不能用来认定已观测真机。
