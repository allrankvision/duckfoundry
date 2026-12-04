# 软件架构与主要功能链路

三个仓库共用运动策略契约。训练仓负责产生权重，机端负责仲裁行为和安全驱动，浏览器提供可交互的物理环境。以下框图按[本地版本](README.md)绘制。

```mermaid
flowchart TB
    subgraph TRAIN["训练与分发"]
        MODEL["MJCF 身体、接触与 BAM 舵机"] --> RL["mjlab / MuJoCo Warp / PPO"]
        RL --> EX["导出 ONNX，嵌入归一化"]
        EX --> HUB["Hub 模型与 manifest"]
    end
    subgraph ROBOT["机端 Rust 服务"]
        PAD["手柄 padd / netpadd"] --> RPC["控制意图 · Unix socket / JSON-RPC"]
        BLE["手机 BLE 经 btd、本地 robotctl"] --> RPC
        WEB["WebRTC 控制台"] <--> MEDIA["mediad 相机、音频、检测"]
        MEDIA --> RPC
        AUTO["autod 行为决策"] --> RPC
        RPC --> RD["robotd 仲裁意图、选择策略"]
        MEDIA -->|球或光点方向| RD
        RD --> LOOP["50 Hz 观测与推理"]
        LOOP --> SAFE["安全检查、舵机写入"]
        SAFE --> BODY["机器人身体"]
        BODY -->|关节与躯干反馈| LOOP
        T["tofd 深度"] --> MAP["mapd / maploc"]
        RD -->|状态与里程计| MAP
        T --> AUTO
        MAP --> AUTO
        BLE --> CFG["configd 配网、身份与配对"]
        BLE --> UP["updaterd 验证、安装与回滚"]
        UP -->|健康检查| RD
    end
    HUB -->|安装策略| RD
    EX --> SIM["浏览器：ONNX Runtime Web + MuJoCo WASM"]
    SIM --> UI["Three.js 画面、键盘与手柄交互"]
```

图中 RPC 表示统一协议。每个服务监听自己的 Unix socket；控制台通过媒体服务转发控制请求，检测结果也可由独立订阅读取。设备配置和更新服务可在运动进程故障时继续提供恢复入口。浏览器仓按版本携带模型和策略资产。[服务职责与通信](../../microduck/docs/design/architecture.md) · [浏览器游戏循环](../../microduck-simulator/app/src/game/game.js)

## 手柄行走：从速度意图到关节目标

手柄输入经 padd 或 netpadd 转为速度、转向和头姿意图。robotd 仲裁后，每 20 ms 组织一次观测，在本机推理，再通过安全层写运动总线。策略输入的索引和语义必须与训练和浏览器一致。

| 输入索引（含两端） | 长度 | 含义 |
|---|---:|---|
| 0–5 | 6 | 躯干角速度三轴和躯干系投影重力三轴 |
| 6–19 | 14 | 相对 home 姿态的关节角 |
| 20–33 | 14 | 同一顺序的关节速度 |
| 34–47 | 14 | 上周期策略输出 |
| 48–60 | 13 | 速度与转向 3、头颈目标 4、身体姿态槽位 6；身体 x、y、yaw 在此布局中固定为零 |

输出给 14 个受策略控制的关节，喙走独立命令。安全层拒绝非有限值、限制目标行程；速度意图超时后归零，跌倒与恢复由运动状态处理。若加载成功却走姿异常，可沿关节顺序、参考姿态、观测归一化和反馈时序检查。[观测定义](../../microduck/duck-control/src/obs.rs) · [安全层](../../microduck/duck-control/src/safety.rs) · [控制设计](../../microduck/docs/design/robotd-design.md)

## 视觉足球：从像素到一次盲踢

mediad 筛出紫色像素，结合连通区域、面积与形状筛球，输出方向。robotd 结合相机几何和已知球半径估计位置，依次搜索、转向、接近、选脚、对齐。最后几步球可能被喙遮住，机端用里程计更新短时记忆中的位置。站定后将左右踢之一加入动作队列；策略执行踢击时只接收标准观测。由此可以将识别错误、站位偏差和踢击失稳分别追到视觉、行为控制和策略。[球检测](../../microduck/mediad/src/ball.rs) · [足球逻辑](../../microduck/robotd/src/soccer.rs) · [踢击训练任务](../../microduck_rl/src/mjlab_microduck/tasks/microduck_ball_kick_env_cfg.py)

## 训练与部署：从机械模型到可加载技能

训练按动作选择 MJCF 接触模型，例如翻滚和起身要模拟躯干触地，轮滑要加入被动轮。BAM 模拟 XL330 的电压驱动和摩擦，训练对电压、带载压降、延迟与摩擦作随机化；齿隙变体还模拟输出端的机械游隙。PPO 训练后，导出器将观测归一化嵌入 ONNX，发布工具检查形状与数值行为，写入技能类型、时长或退出规则等元数据。机端安装模型后按槽位加载连续步态，或按技能名执行限时动作；拾取等分阶段动作还需要机端配合喙和姿态切换。[训练流程](../../microduck_rl/README.md) · [导出器](../../microduck_rl/scripts/export.py) · [清单协议](../../microduck/docs/policy-manifest.md)

## 自主、建图与运维

- **自主与地图。** autod 根据能量状态、声音、障碍和目标选择行为并发送意图。足端里程计以支撑脚为锚点，结合正运动学和躯干 IMU 估计机身位移。mapd 订阅状态与深度，maploc 在停步时聚合扫描，匹配关键帧、优化位姿图并形成占据栅格。[自主状态机](../../microduck/autod/src/brain.rs) · [里程计](../../microduck/odometry/src/lib.rs) · [地图算法](../../microduck/maploc/src/lib.rs)
- **媒体。** mediad 在相机管线上同时提供 WebRTC、快照和检测。检测有独立执行线程和频率限制，减少图像推理造成的热降频对步行的影响。[检测实现](../../microduck/mediad/src/detect.rs)
- **升级与恢复。** updaterd 验证签名，安装完整发布目录，切换当前版本，重启并查询健康状态；失败可恢复此前版本。configd 管理身份、配网和配对。[更新设计](../../microduck/docs/design/updater-design.md)

## 三种仿真各能验证什么

| 入口 | 运行内容 | 适合验证 |
|---|---|---|
| [训练与推理工具](../../microduck_rl/scripts) | GPU 并行训练、CPU MuJoCo 策略推理、执行器对比 | 奖励与动作效果，策略对物理参数变化的敏感度 |
| [浏览器模拟器](../../microduck-simulator/README.md) | 本地标签页运行物理和策略；多人模式同步姿态，各自计算球的物理 | 用户交互、腿／轮切换、浏览器内策略表现 |
| [机端集成仿真](../../microduck/docs/robot/simulation.md) | 真实 daemon 连接 MuJoCo 身体 | RPC、动作状态机和策略加载经过真实服务后的行为 |
