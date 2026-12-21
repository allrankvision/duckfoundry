# MicroDuck M2 研发里程碑

2026-12-21 · [研发计划](../../docs/project-progress.md) · [设计指导 307](../../docs/design-guide.md) · [上游优化评审](../../docs/m2/xgo-duck-review.md)

本分支从上游主线 a842c78 建立，提供可公开的研发源码、图解和研究摘要。项目仍在验证中。真机连续受控起坐最好 2/5。独立停机与控制链路仍待验证，带力测试暂停。此分支没有真机放行结论。

| 目录 | 本地来源版本 | 用途 |
|---|---|---|
| [experiments](experiments/) | 4fbca13 | 控制、通信、舵机、感知与回放实验 |
| [guide/experiments](guide/experiments/) | 03ecb68 | 实时观测与复核工具，独立保留同名脚本的不同版本 |

最新 Mac 模拟中，原记录最慢回调在队列解锁后仍等待至少 6.936 毫秒。紧凑记录降低这一轮的峰值，但 P99 较高。另测完整记录的锁外还原，持锁 P50 从 7.947 降到 0.023 毫秒，完整读取仍用 8.237 毫秒。下一步检查并发导出对取指的影响。两组测试均不能代替 Linux 或 MCU 实测。

## 公开副本复核

在仓库根目录、Python 3.12 和项目测试依赖就绪的环境中执行。下列 15 项仅覆盖时序边界、记录编码和队列行为。

```sh
python3 -B docs/reader/guide/build.py --check
PYTHONPATH=research/m2/experiments:experiments python3 -B -m unittest \
  test_m2_queue_clock.Timing test_m2_trace_ring.Accounting test_m2_trace_ring.QueueTests \
  test_m2_trace_ring.Storage.test_roundtrip test_m2_trace_ring.Storage.test_bounded_order \
  test_m2_trace_ring.Storage.test_future_or_mismatched_fields_are_retained \
  test_m2_trace_ring.Storage.test_gc_cleanup_on_error test_m2_trace_ring.Storage.test_install
```

本地研究回归使用归档代码、设备观测和外部依赖。源码保留原有路径和摘要校验，本分支不含完整重放环境。指南中的本地版本号和 runs 目录仅用于追溯。原始批次、设备身份、私人台账和未发布回执保留在本机。公开版沿用主线已公布的意见，后续讨论以技术结论呈现。
