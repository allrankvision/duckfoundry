# MicroDuck M2 研发里程碑

2026-12-21 · [研发计划](../../docs/project-progress.md) · [设计指导 309](../../docs/design-guide.md) · [上游优化评审](../../docs/m2/xgo-duck-review.md)

本分支从上游主线 a842c78 建立，提供可公开的研发源码、图解和研究摘要。项目仍在验证中。真机连续受控起坐最好 2/5。独立停机与控制链路仍待验证，带力测试暂停。此分支没有真机放行结论。

| 目录 | 本地来源版本 | 用途 |
|---|---|---|
| [experiments](experiments/) | ae8e23e | 控制、通信、舵机、感知与回放实验 |
| [guide/experiments](guide/experiments/) | 4e002ac | 实时观测与复核工具，独立保留同名脚本的不同版本 |

Mac 卸力模拟共 11 轮。导出独立进程停读、慢回、断开或取消时，控制仍继续。18578 条可判定指令都赶上模拟端下一拍，固定节拍复算有 1 条迟到。另有一次在首次导出前就漏发一个时隙。主动取消工况的请求全程最长约 252 毫秒。44 次离线回放与独立判定一致。未验证板端资源、真实 HTTP 负载和独立物理停机。

## 公开副本复核

在仓库根目录、Python 3.12 和项目测试依赖就绪的环境中执行。下列 40 项仅覆盖时序边界、记录编码和队列行为及本地故障处理。

```sh
python3 -B docs/reader/guide/build.py --check
PYTHONPATH=research/m2/experiments:experiments python3 -B -m unittest \
  test_m2_bounded_export test_m2_live_export.Bodies test_m2_live_export.Timing test_m2_live_export.Protection.test_local_before_expiry test_m2_live_export.Protection.test_frozen_source \
  test_m2_queue_clock.Timing test_m2_trace_ring.Accounting test_m2_trace_ring.QueueTests \
  test_m2_trace_ring.Storage.test_roundtrip test_m2_trace_ring.Storage.test_bounded_order \
  test_m2_trace_ring.Storage.test_future_or_mismatched_fields_are_retained \
  test_m2_trace_ring.Storage.test_gc_cleanup_on_error test_m2_trace_ring.Storage.test_install
```

本地研究回归使用归档代码、设备观测和外部依赖。源码保留原有路径和摘要校验，本分支不含完整重放环境。指南中的本地版本号和 runs 目录仅用于追溯。原始批次、设备身份、私人台账和未发布回执保留在本机。公开版沿用主线已公布的意见，后续讨论以技术结论呈现。
