# 鸭造项目协作

## 每个会话都要做

- 每个会话开始工作前，先阅读[项目设计指导](docs/design-guide.md)，核对相关条目的适用范围、未解决问题和最近观察。此要求适用于整个项目。
- 工作中发现新问题、取得实验观察、提出或验证解决方案时，及时更新同一份 Markdown。沿用已有条目和编号。新问题在对应大类下新增条目，标明范围、状态和资料日期。
- 每轮实验单独追加日期、实际代码版本、条件、观察和证据位置。把判断与事实分开，写明方案、验证结果或下一步。保留失败和反例，按证据更新状态，区分仿真、回放与实测。
- 更新后运行 `python3 docs/reader/guide/build.py` 和 `python3 docs/reader/guide/build.py --check`，将 Markdown 与生成的 HTML 一起提交。浏览器内的个人笔记仅供讨论。原始记录按批次留在本机，仓库只放可分享的摘要和复核方法。

## MicroDuck M2 双线协作

以下分工仅适用于「MicroDuck+General Pose Controller」和「Skydive + MicroDuck v1.0」。开始 M2 工作前还要读取本机共享的 `coordination/STATUS.md` 和对方最近的状态。按分工在各自的 Git 工作树开发，里程碑时只更新自己的协作状态文件。普通进度无需跨会话发消息。
