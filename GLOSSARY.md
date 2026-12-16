# Glossary / 术语表

Use these terms in project documentation and interfaces. / 项目文档和界面使用下列术语。

| Term | 术语 | Definition | 定义 |
| --- | --- | --- | --- |
| **System and responsibilities** | **系统与职责** | | |
| AI Chemistry Console | AI Chemistry Console | The lab's shared dashboard, orchestration, Agent Connect, and supporting device services. | 实验室共用的界面、编排器、Agent Connect 和设备服务。 |
| agent operator | 智能体操作方 | A separate application that interprets requests and selects Console actions. It can combine code, a language model, and human choices. | 解释请求并选择 Console 操作的独立应用。它可以结合代码、语言模型和人工选择。 |
| Agent Portal | 智能体门户 | This repository's local agent client. It executes 1 catalog action per instruction and follows command status. | 本仓库的本地智能体客户端。每条指令执行 1 项目录操作，并跟踪命令状态。 |
| Agent Connect | 智能体连接 | The Console interface for agent access, structured observations, supported commands, and independent Stop. | Console 向智能体提供的连接、结构化观测、受支持命令和独立停止接口。 |
| service | 服务 | A process that owns device access or a lab capability and exposes state and commands. | 管理设备访问或实验室能力，并提供状态与命令接口的进程。 |
| contract | 契约 | A versioned interface and behavior agreement between a service or Console and its clients. | 服务或 Console 与客户端之间的接口和行为约定，带有版本。 |
| control plane | 控制平台 | Shared services and orchestration that coordinate device access, recipes, and run records. | 协调设备访问、配方和运行记录的共用服务与编排器。 |
| asset | 资源 | An external binary or large file installed from a manifest, with size and hash checks. | 按清单安装并校验大小与哈希值的外部二进制或大文件。 |
| **Access and evidence** | **访问与证据** | | |
| invitation | 邀请 | A short, single-use credential that grants connection access. It grants no equipment control. | 用于获取连接权限的一次性短凭据。它不授予设备控制权。 |
| observer | 观察者 | An agent session without an operator grant. Connection alone starts no equipment. | 未获操作授权的智能体会话。建立连接不启动设备。 |
| operator grant | 操作授权 | Explicit permission for 1 agent to send normal commands through a particular Console. Device leases still apply. | 明确允许 1 个智能体通过指定 Console 发送普通命令。设备控制租约仍然生效。 |
| lease | 控制租约 | Time-limited control of a device service by 1 client, renewed through heartbeat requests. | 1 个客户端限时持有的设备服务控制权，通过心跳请求续期。 |
| catalog action | 目录操作 | A supported Agent Connect command with defined parameters, units, limits, and availability. It can invoke an existing composite operation. | Agent Connect 支持的命令，规定参数、单位、限值和可用条件。它可以调用现有组合操作。 |
| command result | 命令结果 | The reported result of a specific command. Acceptance, command completion, and completion of the experiment are separate facts. | 指定命令的报告结果。命令已接受、命令已完成和实验已完成是不同事实。 |
| service instance | 服务实例 | The source-process identity in `instance`. Device reconnection preserves it. Service restart changes it. Missing identity leaves process continuity unknown. | `instance` 中的来源进程标识。设备重连保留该标识，服务重启更换该标识。缺少标识时，无法确定进程连续性。 |
| boot identity | 启动标识 | A scoped Console identity in `boot_id`. Read-stream and command-control identities are separate. Commands use status `command_boot_id`. | `boot_id` 中带作用域的 Console 标识。读取流与命令控制使用独立标识。命令使用状态中的 `command_boot_id`。 |
| control epoch | 控制权版本 | The exact `control_epoch` string for current Console ownership. Ownership changes replace it. It is independent of device identity and calibration. | 当前 Console 控制权对应的 `control_epoch` 字符串原值。控制权变化会更换它。它与设备标识和校准独立。 |
| digital twin | 数字孪生 | The machine-readable account of reported lab state, including units, timestamps, faults, and availability. It does not prove physical outcomes. | 供程序读取的实验室状态记录，包含单位、时间戳、故障和可用状态。它不能证明物理结果。 |
| Twin workspace | 实时台面工作区 | The Console's read-only 3D bench view. It maps encoder rotations to stage geometry only for an axis with fresh feedback and completed Auto calibrate. Other axis positions are unknown. | Console 的只读三维台面视图。只有反馈新鲜且已完成自动标定的轴，才按编码器转数映射到位移台几何模型。其他轴的位置未知。 |
| sample evidence | 样品证据 | A claim marked observed, reported, inferred, or unknown. Saved history alone does not establish current location or holder. | 标为观测、报告、推断或未知的结论。仅凭历史记录不能确定当前位置或持有方。 |
| **Samples and records** | **样品与记录** | | |
| chip | 芯片 | The sample moved, heated, and imaged by the lab. Wafer is a project synonym. Use chip in documentation. | 实验室搬运、加热和成像的样品。wafer 是项目中的同义词。文档统一使用 chip。 |
| crucible | 坩埚 | The container that holds the chip and travels into the furnace on the stage. | 承载芯片并由位移台送入炉内的容器。 |
| furnace window | 炉顶窗口 | The transparent opening above the chip through which the microscope images it inside the furnace. | 芯片上方的透明窗口，显微镜通过它观察炉内芯片。 |
| tray | 托盘 | A modeled arrangement of slots for identified chips. | 按模型排列槽位、用于放置已识别芯片的载具。 |
| slot | 槽位 | An addressed location in a tray for chip pickup or placement. | 托盘内具有地址的芯片取放位置。 |
| chip passport | 芯片档案 | Saved records for an exact chip identifier. They do not establish current physical state. | 与完整芯片标识对应的历史记录。它们不能确定当前物理状态。 |
| artifact | 产物 | An output associated with recorded work, such as an image or recording. | 与已记录工作关联的输出，例如图像或录像。 |
| recipe | 配方 | A versioned TOML definition of parameters and ordered skill steps, including timeouts and failure actions. Agent Connect does not dispatch recipes. | 带版本的 TOML 定义，包含参数、有序操作步骤、超时和失败处理。Agent Connect 不支持配方调度。 |
| skill | 操作单元 | A named orchestrator operation invoked by a recipe step with parameters. This term differs from a coding-agent instruction skill. | 由配方步骤携带参数调用的具名编排器操作。此处不指编码智能体的指令技能。 |
| run | 运行 | An execution of a recipe with recorded step results, artifacts, and chip identities. | 配方的 1 次执行，记录步骤结果、产物和芯片身份。 |
| rehearsal | 演练 | Recipe execution against demo services with simulated devices. Its results do not establish physical outcomes. | 使用模拟设备在演示服务中执行配方。演练结果不能证明物理结果。 |
| **Coordinates and motion** | **坐标与运动** | | |
| stage rotation | 位移台转数 | Measured shaft rotation used by the active encoder stage. X means Top, Y means Bottom, and Insert is the insertion axis. | 当前编码器位移台使用的实测轴转数。X 为 Top，Y 为 Bottom，Insert 为插入轴。 |
| calibration | 校准 | A measured mapping or reference that relates sensor or actuator coordinates to lab geometry. | 将传感器或执行器坐标对应到实验室几何位置的实测映射或参考。 |
| reference revision | 参考版本 | Tracks stage coordinate-reference and related configuration changes within a service instance. It does not measure calibration or establish valid feedback. | 跟踪同一服务实例内位移台坐标参考及相关配置变化的版本号。它不测量校准结果，也不能确定反馈有效。 |
| pose | 位姿 | A robot position and rotation, or a named combination of stage-axis positions. | 机械臂的位置与旋转，或带名称的位移台各轴位置组合。 |
| station | 工位 | A named, taught fingertip pose with an approach height, optional via stations, and a zone. | 带名称的示教指尖位姿，附接近高度、可选途经工位和区域。 |
| load position | 装卸位置 | The Insert-axis position where the robot can reach the crucible. | 机械臂可接近坩埚时的 Insert 轴位置。 |
| zone | 区域 | A shared physical space with exclusive ownership and entry conditions for coordinated device motion. | 具有独占使用权和进入条件、用于协调设备运动的共用空间。 |
| tool offset | 工具偏移 | The measured displacement used to convert robot flange poses to fingertip poses and back. | 用于机械臂法兰位姿与指尖位姿相互转换的实测位移。 |
| homing | 回零 | Establishing an axis reference by finding its configured home position. | 寻找配置的原点位置，以建立轴的位置参考。 |
| soft limit | 软限位 | A configured travel boundary enforced from a known axis reference. | 基于已知轴参考位置执行的配置行程边界。 |
| **Microscope** | **显微镜** | | |
| objective | 物镜 | A microscope lens selected by the turret. Direct selection permits any lens order at the current focus height, without prior autofocus. | 由转盘选择的显微镜镜头。可以按任意顺序在当前调焦高度直接选镜，无须先自动对焦。 |
| turret calibration | 转盘校准 | Human-recorded turret shaft rotations: 5x is zero, with separate 10x, 20x and 50x positions. Both motors remain released during calibration. Autofocus starts at the current operator-prepared height. | 人工记录的转盘轴转数。5x 为零点，10x、20x 和 50x 各有记录位置。校准时两个电机均保持释放。自动对焦从操作员准备的当前高度开始。 |
| autofocus | 自动对焦 | A bounded search using microscope-image sharpness. The optional combined sequence advances only after verified focus for the current lens. | 在限定范围内按显微图像清晰度搜索焦点。可选组合序列仅在当前物镜对焦验证通过后继续。 |
| search half-range | 搜索半范围 | The maximum autofocus search distance from its center in each direction, measured in commanded pulses. Each lens has a separate setting. | 从自动对焦搜索中心向每个方向允许搜索的最大脉冲数。每个物镜有独立设置。 |
| movement budget | 移动预算 | The cumulative commanded pulses allowed for an operation. It differs from search range and does not define a physical end stop. | 一次操作允许的累计指令脉冲数。它与搜索范围不同，也不代表机械限位。 |
| clearance | 净空 | Physical space that permits the planned movement without contact. The operator establishes microscope clearance. Image sharpness does not measure it. | 允许计划运动且不发生接触的物理空间。操作者确定显微镜净空。图像清晰度不能测量净空。 |
| clearance position | 避让位置 | A configured focus position used by legacy tools for turret turns. Current Console objective selection stays at the current focus height. | 旧工具用于转盘转动的配置调焦位置。当前 Console 选镜保持当前调焦高度。 |
