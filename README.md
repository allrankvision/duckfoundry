# 鸭造 DuckFoundry

鸭造是基于 Pollen Robotics Microduck 的独立双足机器鸭开发项目。这里分享硬件资料、仿真和控制代码，欢迎通过 GitHub Issues 报告问题或提议功能，并通过 Pull Requests 提交修复。报告问题时请附硬件版本、软件版本和复现步骤。

许可证、上游署名、固定版本和本地准备步骤见 [UPSTREAM.md](UPSTREAM.md)。

当前电脑仿真支持同页切换房间、身体与头部驾驶、自然语言对话、鸭眼视觉问答和短程自主探索。从[当前系统架构](docs/development.md#总体架构)了解一只仿真鸭如何连接机端服务、控制台与本地模型。上游机器人能力与板型依据见[系统基线](docs/baseline/README.md)。

| 想了解什么 | 从哪里读 |
|---|---|
| 项目有哪些设计原则、未解决问题和实验观察？ | [项目设计指导](docs/design-guide.md) · [离线交互版](docs/design-guide.html) |
| 怎样提交一条意见，查看 Codex 的阅读回执和答复？ | [本机指导、GitHub 交接与备份恢复](docs/feedback/README.md) |
| 任务如何分工？目前验证到哪一步？ | [目标架构](docs/target-architecture.md) · [开发进度](docs/project-progress.md) |
| M2 通用姿态控制器真机验证到哪一步？ | [实测报告与离线复核](docs/m2/README.md) · [跨主板与移动指令设计](docs/m2/motion.md) |
| 从选择房间到看到鸭子的反馈，中间发生了什么？ | [一次完整的仿真操作](docs/development.md#一次完整的仿真操作) |
| 我们准备怎样改、进展到哪里、实验遇到了什么问题？ | [自主行为开发记录](docs/development.md) |
| 鸭子能做什么，哪些功能有启用条件？ | [能力图与证据](docs/baseline/capabilities.md) |
| 身体、主板、传感器和舵机怎样连接？ | [硬件架构与板型差异](docs/baseline/hardware.md) |
| 从手柄、相机或训练模型到电机，中间经过什么？ | [软件架构与主要功能链路](docs/baseline/software.md) |
| 去哪里复核规格、设计、模型和演示？ | [资料来源](docs/baseline/references.md) |

## 维护设计指导

每个会话先读[设计指导](docs/design-guide.md)。新发现按条目记录适用范围和证据，具体要求见 [AGENTS.md](AGENTS.md)。交互版在本地浏览器中打开，记录默认只存本机，支持 JSON 导出与合并。

修改 Markdown 后运行 `python3 docs/reader/guide/build.py`，再运行 `python3 docs/reader/guide/build.py --check` 校验同步与本地链接。生成器使用 Python 3.9 或更新版本的标准库。

架构和进度两页由 `node docs/reader/build.cjs` 生成。需要 Python 的 markdown-it-py、Node 的 playwright-core、Chromium 和 Mermaid 浏览器脚本。可分别用 PYTHON、DUCK_PLAYWRIGHT、CHROME_PATH 和 DUCK_MERMAID 指定路径。

## 仓库导航

| 仓库 | 职责 |
|---|---|
| [microduck](https://github.com/pollen-robotics/microduck) | 机端 Rust 服务、设备配置、运动控制、感知、更新与集成仿真 |
| [microduck_rl](https://github.com/pollen-robotics/microduck_rl) | 机器人动力学模型、强化学习任务、训练、评估与策略导出 |
| [microduck-simulator](https://huggingface.co/spaces/pollen-robotics/microduck-simulator) | 浏览器内物理仿真、策略推理与交互体验 |

## 基础回归测试

[GitHub Actions](.github/workflows/ci.yml) 在 PR 创建、重新打开、更新提交和推送到 `main` 时运行。它检查 Python 语法、控制指令与会话、姿态控制和移动请求，再用合成输入运行 M2 的 C++17 状态机和总线故障测试。测试使用本机回环地址和模拟服务，无需真机、私有日志、上游仓库或模型文件。

在 Linux 或 macOS 的仓库根目录，用 Python 3.12 虚拟环境和 Clang 复跑。

```sh
python -m pip install --only-binary=:all: 'numpy>=2,<3'
python -m compileall -q control experiments
python -B -m unittest discover -s experiments -p 'test_*.py' -v
CXX=clang++ python -B experiments/verify_m2_offline.py
```

涉及实际仿真会话的驾驶、场景和硬件验收仍需单独验证。历史固件校验见 [M2 离线复核](docs/m2/README.md#离线复核)。

## 启动交互仿真

在本工作区完成[初次环境准备](docs/development.md#第一版实现与复跑2026-11-27)后，运行：

```sh
(cd microduck-simulator/app && npm ci && npm run build)
.venv/bin/python experiments/rooms.py --vision-python ../.tools/mlx-vlm/bin/python
```

打开终端打印的本机网址，在顶部选择房间。在聊天里输入“观察周围”可得到鸭眼照片和回答；输入“短程探索”可开始行动。驾驶盘可以切换身体与头部。上面的视觉参数使用这台电脑已配置的 MLX 环境；省略它可运行驾驶和快捷指令。[输入到动作的链路](docs/development.md#从一句话到一次动作) · [场景与体验任务](docs/development.md#可复用房间与体验任务)
