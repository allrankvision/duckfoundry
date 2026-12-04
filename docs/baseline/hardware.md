# 硬件架构与板型差异

整机约 25 cm 高、800 g。计算主板使用 RK3566，运动总线连接十五个舵机和躯干 IMU 转接板。头部另有摄像头、深度和惯性传感器。[官方规格](https://pollen-robotics.com/microduck/) · [设备配置](../../microduck/deploy/robotd.toml)

```mermaid
flowchart TB
    P["电池与供电管理"] --> CPU["RK3566 Linux 主板"]
    P --> MOT["舵机供电"]
    CPU <-->|UART · Dynamixel 2.0 · 1 Mbps| BUS["运动总线"]
    BUS <--> BODY["躯干 IMU 转接板 imu_to_dxl"]
    BUS <--> S["15 个 XL330 舵机"]
    MOT --> S
    S --> LEG["左腿 5、右腿 5"]
    S --> H["头颈 4"]
    S --> J["喙 1"]
    LEG --> F["脚底／可拆卸被动轮"]
    CAM["头部 RGB 摄像头"] --> CPU
    TOF["头部 8×8 ToF"] -->|I²C 或 SPI| CPU
    IMU["头部 IMU"] --> CPU
    NFC["NFC 读卡器"] --> CPU
    CPU <--> A["麦克风、扬声器"]
    CPU <--> R["Wi-Fi、蓝牙"]
    CPU --> L["面部指示灯"]
```

## 运动与感知

每条腿有髋偏航、髋侧摆、髋俯仰、膝和踝五个关节。头颈有颈俯仰、头俯仰、头偏航和头侧倾四个关节。标准策略按左腿五路、头颈四路、右腿五路输出目标；第十五个舵机由机端单独控制喙。轮滑附件增加四个被动轮，推进动作仍来自腿部舵机。[运动总线](../../microduck/duck-control/src/bus.rs) · [总线参数](../../microduck/duck-control/src/model.rs) · [训练模型与关节顺序](../../microduck_rl/README.md)

躯干 IMU 经运动总线提供身体姿态反馈，参与 50 Hz 闭环。头部 IMU 随活动头部运动，驱动和默认启用状态取决于板型。8×8 ToF 提供近场分区深度，摄像头提供彩色图像，两者各有独立数据路径。[闭环输入](../../microduck/duck-control/src/obs.rs) · [ToF 接口](../../microduck/tof/src/link.rs)

## 修订对照

| 部件 | zero3 · 修订 1 | beta · 修订 2 | face-board-v1 · 修订 3 |
|---|---|---|---|
| 计算板 | Radxa Zero 3W + 原型 HAT | Seeed RK3566 定制主板 | 沿用 beta 主板，更新面板 |
| 摄像头 | IMX219，安装旋转 90° | GC2093，正向安装 | 同 beta |
| 深度 | HAT 上 I²C，支持 VL53L5CX／VL53L8CX | SPI3 上 VL53L8CX | 同 beta |
| 头部 IMU | BMI088；tofd 读取，CPU 融合，默认关闭 | LSM6DSV16X；robotd 读取，芯片融合，默认开启 | 同 beta |
| 音频 | TLV320AIC3104 编解码器 | RK809 播放路径与面板麦克风 | 延用 beta 主板音频路径 |
| 面板 | 原型 HAT，灯驱动型号待核 | PCA9535 控灯 | AW21009、AW2023 控灯，增加按钮 |

板型枚举同时决定更新器使用的硬件修订号、摄像头选择与方向。定位相机或 IMU 问题时，应先确定板型，再选择驱动、配置段与坐标变换。[板型定义](../../microduck/robotd-params/src/board.rs) · [头部 IMU 与默认值](../../microduck/deploy/robotd.toml) · [beta 板级说明](https://github.com/pollen-robotics/microduck_yocto/blob/main/docs/agents/beta-board.md)

图中供电线表示功能关系。原型的供电轨、连接器、PCB 和生产文件可在公开 HAT 工程复核。定制板的电源细节及本项目设备的实际配置尚待相应版本的电路资料与实物确认。[原型 HAT 电路工程](https://github.com/pollen-robotics/elec_RPI_Robot_HAT) · [版本范围](README.md)
