# 上游来源与许可

DuckFoundry 的代码和自编文档采用 [Apache-2.0](LICENSE)。本仓库发布的补丁记录了对 Pollen Robotics 上游代码的修改，并保留补丁所涉及的上游代码许可。署名见 [NOTICE](NOTICE)。

| 本地目录 | 上游与固定提交 | 许可 |
|---|---|---|
| `microduck` | [Pollen Robotics / Microduck](https://github.com/pollen-robotics/microduck/tree/56424efe58b7de40efcf3b2d3a5cd169ee83a182) | [Apache-2.0](https://github.com/pollen-robotics/microduck/blob/56424efe58b7de40efcf3b2d3a5cd169ee83a182/LICENSE) |
| `microduck_rl` | [Pollen Robotics / Microduck RL](https://github.com/pollen-robotics/microduck_rl/tree/0daab160d3fb1c2cbaba16a4a19052f36709dd9e) | [代码 Apache-2.0](https://github.com/pollen-robotics/microduck_rl/blob/0daab160d3fb1c2cbaba16a4a19052f36709dd9e/LICENSE) · [指定网格 CC BY-NC-SA 4.0](https://github.com/pollen-robotics/microduck_rl/blob/0daab160d3fb1c2cbaba16a4a19052f36709dd9e/LICENSE-MODELS.md) |
| `microduck-simulator` | [Pollen Robotics / Microduck Simulator](https://huggingface.co/spaces/pollen-robotics/microduck-simulator/tree/efedf47f4d4ae52d17ad2e108a5b8795d41537a3) | [应用代码 Apache-2.0](https://huggingface.co/spaces/pollen-robotics/microduck-simulator/blob/efedf47f4d4ae52d17ad2e108a5b8795d41537a3/LICENSE) |

首版的硬件资料是本项目整理的[架构说明和来源索引](docs/baseline/hardware.md)。上游 CAD、PCB、网格、策略和权重通过原始来源查阅，各自适用其来源的条款。此仓库分发的内容以 Git 中的文档、代码、场景和补丁为准。

## 从新克隆准备本地依赖

在 DuckFoundry 仓库根目录运行下列命令。已有对应开发目录时，使用现有工作副本并先核对版本和改动。

```sh
git clone https://github.com/pollen-robotics/microduck.git microduck
git -C microduck checkout --detach 56424efe58b7de40efcf3b2d3a5cd169ee83a182
git -C microduck apply ../patches/microduck.patch

git clone https://github.com/pollen-robotics/microduck_rl.git microduck_rl
git -C microduck_rl checkout --detach 0daab160d3fb1c2cbaba16a4a19052f36709dd9e
git -C microduck_rl apply ../patches/microduck_rl.patch

git clone https://huggingface.co/spaces/pollen-robotics/microduck-simulator microduck-simulator
git -C microduck-simulator checkout --detach efedf47f4d4ae52d17ad2e108a5b8795d41537a3
git -C microduck-simulator apply ../patches/microduck-simulator.patch
```
