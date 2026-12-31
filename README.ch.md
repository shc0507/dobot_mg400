[English](README.md)

# AI Chemistry Console

这套实验室控制系统运行在 Olares 上。它连接 Dobot MG400 机械臂、位移台、相机、显微镜、炉和气体控制器。
Olares 上的 AI 智能体替你操作设备。网页面板显示实验室状态，并提供手动控制。

Console 开发提供更好的工具。智能体开发提供更好的操作者。

Console 用明确编写的程序实现驱动、检查和操作。智能体是独立实体，结合代码、语言模型和人的指导。
双方依据通信契约持续开发。更好的工具与操作者共同支持更好的实验。

[系统设计](docs/system-design.md)说明双方职责、通信通道和独立开发流程。

## 现在的工作方式

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/how-we-work-dark.svg">
  <img src="docs/images/how-we-work.svg" width="960" alt="你在终端里向 Olares 上的 AI 智能体提出要求，或者在浏览器中打开 Console。智能体把 labctl 命令发给 Console。Console 把命令发给操作设备的服务。">
</picture>

- **向智能体提出要求**：运行实验、搜索特征和搬运芯片。它在 Olares 上你自己的账户中运行，使用 `labctl`。
- **打开网页**：观察实验室、手动操作设备和停止设备。

**[在 Olares 上使用实验室](docs/working-on-olares.md)**说明系统、目录和 1 条命令的过程。先[设置你的账户](docs/working-on-olares.md#设置你的账户)，再[启动智能体](docs/working-on-olares.md#启动智能体)。你自己的智能体可以用[设置提示词](docs/working-on-olares.md#设置提示词)完成设置。

网页中仍有“账户”及其 API 密钥、“芯片搬运”和“智能体连接”。[当前不使用这些功能](docs/working-on-olares.md#当前不使用的功能)。

## 从这里开始

| 我想要…… | 阅读入口 |
| --- | --- |
| 设置我的 Olares 账户，使用智能体 | [在 Olares 上使用实验室](docs/working-on-olares.md) |
| 了解架构和设计目标 | [系统设计](docs/system-design.md) |
| 在浏览器中操作实验室 | [Console 指南](docs/dashboard.md) |
| 接入自己的智能体（当前不使用） | [外部智能体接入](docs/agent-connect/README.md)和[下方适配提示词](#连接外部智能体) |
| 使用现有本地智能体门户（当前不使用） | [Agent Connect 指南](docs/agent-connect.md) |
| 不连接设备，开发或测试修改 | [开发参考](docs/development.md)和[配方演练](docs/orchestrator.md) |
| 安装、更新或排查 Olares | [部署](docs/deploy.md)和[主机维护](docs/olares.md) |

远程访问实验室时，开启 LarePass VPN。主 Console 地址为 `http://100.64.0.1:8080/`。
开发 Console 地址为 `http://100.64.0.1:8082/`。两者使用同一套设备，操作前须协调控制权。
操作硬件前，请阅读对应指南的前提条件和停止说明。

## 设备与工作流程

| 范围 | 详细指南 |
| --- | --- |
| 机械臂、吸盘、压力、报警和恢复 | [机械臂服务](docs/control-panel.md) · [硬件](docs/hardware.md) |
| 3 轴位移台运动、编码器转数和限位 | [位移台控制器](docs/stage-panel.md) |
| 样品转移、命名位置、相机和 Twin 视图 | [Console 工作区](docs/dashboard.md) |
| 物镜选择、调焦、校准和录像 | [显微镜](docs/microscope.md) |
| 固定窗口搜索、物镜对准与图像标定 | [样品搜索操作手册](docs/sample-search.md) |
| 温度、气体流量、程序和恢复 | [炉](docs/furnace.md) |
| 热成像测量与区域 | [热成像相机](docs/thermal.md) |
| 芯片检测、托盘几何和相机校准 | [视觉](docs/vision.md) |
| 配方、运行、芯片记录和模拟执行 | [编排器](docs/orchestrator.md) |
| 终端操作与诊断 | [智能体命令行](docs/agent-cli.md) |
| 通气、加热、芯片转移和部署的实验台脚本 | [实验台入口脚本](docs/bench.md) |

## 连接外部智能体

当前不使用这个接口。[Olares 上的智能体](docs/working-on-olares.md)使用 `labctl`。

人先启动适配，再让智能体操作设备。先读[项目知识](docs/agent-connect/project-knowledge.md)，再读[通信契约](docs/agent-connect/communication-contract.md)。
前者介绍实验室。后者规定消息、单位、控制、结果和兼容性。

<details>
<summary>复制此提示词给编程智能体</summary>

让编程智能体能访问本仓库和外部智能体的仓库。

```text
Adapt my external agent to this AI Chemistry Console in the external agent's own repository.
Read docs/agent-connect/project-knowledge.md first, then docs/agent-connect/communication-contract.md in the Console repository.
Use the first file for operating context and the second for the required communication behavior.
Include the relevant project rules in my agent's runtime instructions.
Read linked source files only when an implementation detail is unclear. Ask me for missing experimental goals or physical context.
Implement state reads, compatibility checks, pairing, operator control, commands, result tracking and independent Stop as documented.
Keep the Console authoritative. Do not change its code to fit my agent.
Complete adaptation and simulated checks before operation. This task does not authorize equipment commands or live Stop tests.
At runtime, check definitions and read current values. If the interface is unsupported, report it for human-directed adaptation instead of rewriting code during operation.
Report the changed files, supported interfaces, checks and remaining gaps. Never put credentials in source files or model prompts.
```

</details>

## 开发系统

设备行为和可复用操作由 Console 实现。实验推理和规划由智能体实现。
双方共同审核接口修改，再分别测试和发布。参见[开发](docs/development.md)、[部署](docs/deploy.md)和[设计指南](docs/system-design.md#双方持续开发)。

开发者和编码智能体请阅读[产品范围](PRODUCT.md)、[界面约定](DESIGN.md)、[共用术语](GLOSSARY.md)和[工作说明](AGENTS.md)。

| 位置 | 用途 |
| --- | --- |
| [src/](src/) | 设备服务、共用服务接口、编排器和 Console |
| [scripts/](scripts/) | 本地智能体门户、预览、校准工具和检查 |
| [firmware/](firmware/) | 微控制器程序和接线指南 |
| [config/](config/) · [deploy/](deploy/) | 服务配置和 Olares 安装工具 |
| [recipes/](recipes/) · [tests/](tests/) | 已定义流程、模拟器和自动检查 |
| [docs/](docs/) · [架构决策](docs/adr/) · [术语表](GLOSSARY.md) | 操作指南、接口决策和共用术语 |

## 许可证

本仓库采用 [GNU Affero 通用公共许可证 v3.0](LICENSE)（AGPL-3.0），与视觉模型和 `ultralytics` 的许可证相同。随仓库提供的第三方文件保留各自的条款：`src/thermal_cam/_vendor/` 采用 Apache-2.0，`src/toupcam_camera/toupcam.py` 来自 ToupTek SDK。
