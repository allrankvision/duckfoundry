# MicroDuck M2 研发里程碑

2026-12-21 · [研发计划](../../docs/project-progress.md) · [设计指导 308](../../docs/design-guide.md) · [上游优化评审](../../docs/m2/xgo-duck-review.md)

本分支从上游主线 a842c78 建立，提供可公开的研发源码、图解和研究摘要。项目仍在验证中。真机连续受控起坐最好 2/5。独立停机与控制链路仍待验证，带力测试暂停。此分支没有真机放行结论。

| 目录 | 本地来源版本 | 用途 |
|---|---|---|
| [experiments](experiments/) | 2b3e458 | 控制、通信、舵机、感知与回放实验 |
| [guide/experiments](guide/experiments/) | 7bad6b8 | 实时观测与复核工具，独立保留同名脚本的不同版本 |

最新 Mac 卸力模拟中，完整导出每次读取 6000 条事件。原字典队列和紧凑队列在同一进程整批编码时，各有两轮旧依据达到 75 毫秒。独立进程两轮共 3378 条可判定指令均赶上下一拍。只测了事件数组和本地管道，未测真实 HTTP 负载和板载资源。24 次离线策略回放中 11 次进入退出锁定，不代表硬件已停机。

## 公开副本复核

在仓库根目录、Python 3.12 和项目测试依赖就绪的环境中执行。下列 28 项仅覆盖时序边界、记录编码和队列行为。

```sh
python3 -B docs/reader/guide/build.py --check
PYTHONPATH=research/m2/experiments:experiments python3 -B -m unittest \
  test_m2_live_export.Bodies test_m2_live_export.Timing test_m2_live_export.Protection.test_local_before_expiry test_m2_live_export.Protection.test_frozen_source \
  test_m2_queue_clock.Timing test_m2_trace_ring.Accounting test_m2_trace_ring.QueueTests \
  test_m2_trace_ring.Storage.test_roundtrip test_m2_trace_ring.Storage.test_bounded_order \
  test_m2_trace_ring.Storage.test_future_or_mismatched_fields_are_retained \
  test_m2_trace_ring.Storage.test_gc_cleanup_on_error test_m2_trace_ring.Storage.test_install
```

本地研究回归使用归档代码、设备观测和外部依赖。源码保留原有路径和摘要校验，本分支不含完整重放环境。指南中的本地版本号和 runs 目录仅用于追溯。原始批次、设备身份、私人台账和未发布回执保留在本机。公开版沿用主线已公布的意见，后续讨论以技术结论呈现。
