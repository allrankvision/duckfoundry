# 系统基线 · 2026-11-27

本页固定这次分析所指的代码和模型版本。要查具体功能，请读[能力图](capabilities.md)；要查设备差异，请读[硬件架构](hardware.md)；要追踪数据和控制流，请读[软件架构](software.md)。[资料索引](references.md)收录上游原始材料。

本页保留初次核对时的上游版本及证据范围。工作区后续实现和电脑仿真验收见[当前系统架构与开发记录](../development.md#总体架构)。

## 版本快照

| 对象 | 本地分支、提交日期 | 本地快照 | 当日上游 |
|---|---|---|---|
| 机端运行时 | main，11-18 | [56424ef](https://github.com/pollen-robotics/microduck/tree/56424efe58b7de40efcf3b2d3a5cd169ee83a182)，合入 0.23.0 | 最新发布为 11-23 的 [daemon-v0.23.1](https://github.com/pollen-robotics/microduck/releases/tag/daemon-v0.23.1)；main 为 11-25 的 [4024f6e](https://github.com/pollen-robotics/microduck/tree/4024f6ee4373d38ac0a60a79157bcfb57642be9c) |
| 强化学习 | develop，11-10 | [0daab16](https://github.com/pollen-robotics/microduck_rl/tree/0daab160d3fb1c2cbaba16a4a19052f36709dd9e) | 与当日 develop 一致 |
| 浏览器模拟器 | main，11-06 | [efedf47](https://huggingface.co/spaces/pollen-robotics/microduck-simulator/tree/efedf47f4d4ae52d17ad2e108a5b8795d41537a3) | 与当日 Space main 一致；仓内有九个 ONNX 策略文件 |
| 官方策略库 | 独立发布的模型资产 | 实机已安装版本未知 | [236d183](https://huggingface.co/pollen-robotics/microduck-policies/tree/236d1835b03ac7b45d962efbf2fe3a6940206112)，十个 ONNX 文件，包含浏览器内置集合之外的 velstand.onnx |

0.23.1 增加了 daemon 与 OS 更新协调、ONNX Runtime 版本检查及舵机检查工具。坐姿起动技能的入口姿态声明随后合入上游主线，在阅读本地技能代码时须留意这个版本差。更新运行时、更新策略包和更新系统镜像各有独立版本。[版本差异](https://github.com/pollen-robotics/microduck/compare/56424ef...4024f6ee43) · [坐姿技能变更](https://github.com/pollen-robotics/microduck/pull/621)

## 证据范围

三个本地子仓在核对时工作树干净。板型覆盖 zero3、beta、face-board-v1，依据是驱动、配置与板级资料。团队实际设备的板型、镜像、已安装策略与启用选项尚待读取；文中“默认”均指此快照的默认值。

能力页分别记录官方实机展示、可定位的实现、训练环境和本项目验证状态。本轮完成了静态核对，尚无本项目的训练、仿真运行、台架或实机测量结果。后续引用某次实测时，应能对应到该次板型、镜像、运行时和模型 revision。
