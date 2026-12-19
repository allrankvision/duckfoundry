# 逐窗对照外部串口记录与 DQO2

[离线工具](../experiments/m2_wire_review.py)比较同一次同步读中，外部分析仪观察到的应答与控制板锁存的字段。它只读取传入的数据，不访问设备。当前验证使用合成字节和模拟串口，尚无可配对的独立实机线缆记录。历史 0x02 根因仍未知。

## 运行合成示例

在仓库根目录执行。仅需 Python 标准库和仓库内的诊断模块。

```sh
PYTHONPATH=experiments python3 -B - <<'PY'
from m2_wire_review import review
from test_m2_wire_review import example

result = review(example())
print(result["comparison"], result["differing_axes"])
PY
python3 -I -S -B -m unittest discover -s experiments -p 'test_m2_wire_review.py'
```

示例预期输出 `agree 0`。这份样例特意让两边的同一完整包都出现 0x02，因此字段一致仍可能包含故障。

## 准备真实记录

按[输入样例](../experiments/test_m2_wire_review.py)构造 `duckfoundry.wire-window/v1` 字典，调用 `review(record)`。每次只选一个已锁存的 DQO2 槽和一个独立测点。三个槽可能对应不同事件。不要将合成样例的时间或确认标志填入真机记录。

- `mcu` 与 `external` 必须共享采集标识、时钟纪元和事件帧号。用 `window_seq` 匹配事件。较晚的 `report_seq` 只标识上传时刻。
- `mcu` 提供 152 字节锁存包的连续十六进制字符串、槽名，以及从同步读请求前到最后一次解析后的实测采集边界。主机收到数据的时间和标称超时值不足以确定边界。
- `external` 提供覆盖整个窗口的独立对时和收发方向证据。所有边沿时间须转换到同一已展开的控制板微秒时基，给出包含时钟漂移、采样和窗口边界误差的上界。逐字节保留连续索引、起止时刻、方向与值，方向以控制板为准。保留校验和错误的包。丢字节、帧错误、边界模糊或无法确认方向时，保留未知。

## 解读结果

|字段|含义|
|---|---|
|`comparison`|两边每轴都有完整应答时，按锁存字段给出 `agree` 或 `different`。证据不足时为 `unknown`，原因见 `reason`。|
|`retained_fields_comparison`|即使某轴缺完整包，也可核对该窗口保留的短包、重复、可疑回显和校验异常。|
|`axes`|按既有轴顺序从零编号。逐轴列出应答分类、错误头、寄存器 65 和差异字段。重复完整包或缺包时，单包寄存器比较保留未知。|
|`wire_first_full_in_request_order`|仅描述外部各轴首次有效完整回复与请求次序是否相同。缺轴时为空。板端没有保存跨轴回复顺序。|

仅在同一完整包中同时置位的位才计入 `common_bits_same_packet`。两个不同包分别置位，或读指令回显中的 0x02，都不能证明两处同时报警。校验和通过也无法确认应答来自哪一条请求。

工具无法核实外部证据的真实性，不能凭字段一致排除传输异常，不能据此判定供电、线束、实物或固件责任，也不授予动作许可。原始记录应留在本地。结果省略了采集标识、时刻、原始字节流和姿态向量。
