# 资料来源与复核入口

资料核对日期为 2026-11-27。有关“本地实现了什么”的判断，以[版本表](README.md)中固定的提交为准；官网、模型列表、Space 和社区索引随上游更新。下列链接按其能回答的问题组织。

## 运行时、模型与实机证据

| 来源 | 用途 |
|---|---|
| [官方产品页](https://pollen-robotics.com/microduck/) · [官方实机演示](https://www.youtube.com/watch?v=szW7N_7B3tU) | 核对整机规格、附件及已展示行为。视频可确认特定动作曾在硬件上执行，无法据此推算成功率。 |
| [机端固定快照](https://github.com/pollen-robotics/microduck/tree/56424efe58b7de40efcf3b2d3a5cd169ee83a182) · [本地设计文档](../../microduck/docs/design) · [默认配置](../../microduck/deploy/robotd.toml) | 查服务边界、协议、设备参数与启用条件。遇到早期设计草案时，回到同一提交的实现与配置复核。 |
| [训练固定快照](https://github.com/pollen-robotics/microduck_rl/tree/0daab160d3fb1c2cbaba16a4a19052f36709dd9e) · [模拟器固定快照](https://huggingface.co/spaces/pollen-robotics/microduck-simulator/tree/efedf47f4d4ae52d17ad2e108a5b8795d41537a3) | 查任务注册、模型与策略接口，核对浏览器内置资产。 |
| [0.23.1 发布说明](https://github.com/pollen-robotics/microduck/releases/tag/daemon-v0.23.1) · [本地至上游差异](https://github.com/pollen-robotics/microduck/compare/56424ef...4024f6ee43) | 分辨本地代码、正式发布和主线新增能力。 |
| [官方策略快照](https://huggingface.co/pollen-robotics/microduck-policies/tree/236d1835b03ac7b45d962efbf2fe3a6940206112) · [本地浏览器策略](../../microduck-simulator/app/public/policies) | 核对不同分发渠道所含文件、模型 revision 与 manifest。 |

## 硬件、镜像与训练依赖

- 原型 HAT 的原理图、PCB 和生产资料可在电路工程复核；定制板外设、镜像和板级启动问题可查 Yocto 工程。媒体插件仓提供 Rockchip 平台的 GStreamer 支持。[HAT 电路工程](https://github.com/pollen-robotics/elec_RPI_Robot_HAT) · [Yocto 系统镜像](https://github.com/pollen-robotics/microduck_yocto) · [beta 板级文档](https://github.com/pollen-robotics/microduck_yocto/blob/main/docs/agents/beta-board.md) · [媒体插件](https://github.com/pollen-robotics/microduck-gst-plugins)
- mjlab 提供训练框架，BAM 提供执行器动力学，onshape-to-robot 将 CAD 几何导出到仿真模型。复用 RL 仓内 STL 时应核对模型许可，其条款为 CC BY-NC-SA 4.0。[mjlab](https://github.com/mujocolab/mjlab) · [BAM](https://github.com/Rhoban/bam) · [几何导出工具](https://github.com/Rhoban/onshape-to-robot) · [本地模型许可](../../microduck_rl/LICENSE-MODELS.md)

## 感知、表达与应用

- 同类鸭检测可追溯到模型和训练数据；表情方向另有数据集和独立仓库。[检测模型](https://huggingface.co/pollen-robotics/microduck-duck-detector) · [检测数据集](https://huggingface.co/datasets/pollen-robotics/microduck-duck-detector-dataset) · [表情数据集](https://huggingface.co/datasets/pollen-robotics/microduck-emotions) · [表情仓库](https://github.com/pollen-robotics/microduck_emotions)
- 官方 Spaces 分别提供浏览器体验、设备控制、策略交互、外部视觉计算示例和设备记录。[Simulator](https://huggingface.co/spaces/pollen-robotics/microduck-simulator) · [Console](https://huggingface.co/spaces/pollen-robotics/microduck-console) · [Policy Playground](https://huggingface.co/spaces/pollen-robotics/microduck-policy-playground) · [Vision Demo](https://huggingface.co/spaces/pollen-robotics/microduck-vision-demo) · [Vetbook](https://huggingface.co/spaces/pollen-robotics/microduck-vetbook)
- 挑战仓提供冲刺、爬坡、轮滑、拔河、表演、取袜等训练任务。Arena 提供按赛事规则执行的服务端评测，可用于比较提交的策略。[挑战任务](https://github.com/pollen-robotics/microduck-challenges) · [Arena 源码](https://github.com/pollen-robotics/microduck-arena) · [在线 Arena](https://huggingface.co/spaces/pollen-robotics/microduck-arena)

## 社区补充

社区目录有助于发现复刻、替代硬件、外围工具和历史资料。将社区方案用于我们的硬件判断前，需要核对作者使用的板型、舵机、策略和时间。[awesome-microduck](https://github.com/joeynyc/awesome-microduck) · [复刻项目生态索引](https://github.com/fanhao375/microduck-replica/blob/master/docs/ecosystem.en.md)
