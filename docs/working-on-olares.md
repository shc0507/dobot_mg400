# 在 Olares 上使用实验室

[English](working-on-olares.en.md)

AI 智能体运行在 Olares 上，这台计算机控制整个实验室。你在终端里说明要做什么。智能体用 `labctl` 操作设备，并检查每个结果。
网页同时保持打开。用网页观察实验室、手动操作设备和停止设备。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/how-we-work-dark.svg">
  <img src="images/how-we-work.svg" width="960" alt="你在终端里向 Olares 上的 AI 智能体提出要求，或者在浏览器中打开 Console。智能体把 labctl 命令发给 Console。Console 把命令发给操作设备的服务。">
</picture>

| 我想要…… | 使用 |
| --- | --- |
| 运行实验、搜索特征、搬运芯片 | [智能体](#启动智能体) |
| 查看相机、温度和设备状态 | 浏览器中的[主 Console](http://100.64.0.1:8080/) |
| 手动移动 1 台设备、校准、设置转塔零点 | 浏览器中的[主 Console](http://100.64.0.1:8080/) |
| 试用新版本 Console | [测试 Console](http://100.64.0.1:8082/)。它操作同一套真实设备 |
| 停止所有运动 | 网页中的 **STOP ALL MOTION**，或 `sudo labctl all stop` |
| 停止加热和气体 | 网页中的“停止加热和气体”，或 `sudo labctl furnace stop` |

## 当前不使用的功能

这些功能仍然保留在网页和代码中，但不属于当前的工作方式。

| 网页中的功能 | 现在使用 |
| --- | --- |
| “账户”：用户和会话 | 你自己的 Olares Linux 账户 |
| “账户”：API 密钥、用量和费用 | 你自己在 Olares 上的 Claude 登录 |
| “样品转移”→“芯片搬运” | 向智能体提出要求。它运行[实验台脚本](bench.md) `chip_transfer.py` |
| “智能体连接”和本地智能体门户 | Olares 上使用 [`labctl`](agent-cli.md) 的智能体 |

“样品转移”的其他部分仍在使用。`labctl transfer` 把位移台移动到你在那里保存的位置。

## 系统结构

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/system-layers-dark.svg">
  <img src="images/system-layers.svg" width="960" alt="浏览器和 AI 智能体连接主 Console 或测试 Console。两个 Console 使用同样的设备服务和同一套设备。labctl 的停止命令还会直接发给设备服务。">
</picture>

- **Console**：显示实验室状态，记录事件。同一时间只让 1 个人或智能体控制一台设备。
- **服务**：每台设备有 1 个程序。它保持设备连接，并检查限位。
- **共用设备**：两个 Console 使用同样的服务。在测试 Console 上发出命令，真实设备也会动作。
- **停止**：不需要控制权。使用主 Console 时，`labctl` 的停止命令还会直接发给服务。Console 无法使用时，它仍然有效。

职责分工见[系统设计](system-design.md)，全部服务见[部署](deploy.md)。

## 智能体如何操作设备

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/one-command-dark.svg">
  <img src="images/one-command.svg" width="960" alt="你提出要求。智能体选择命令。它的工具用 labctl 发送一次命令。Console 检查控制权。服务检查限位、移动设备并读回结果。智能体报告结果和读数。">
</picture>

- 智能体从不直接连接设备。
- 工具把每条命令只发送 1 次。如果结果未知，智能体先读取状态。
- 只有读数证明结果时，结论才是 `confirmed`。其他结论是 `unconfirmed`、`refused`、`failed` 和 `error`。
- 对于完整操作，例如芯片搬运或加热，智能体运行[实验台脚本](bench.md)。脚本也使用 `labctl`。
- 加热、通气和机械臂运动前，必须取得所有者同意。见[实验台入口脚本](bench.md)。

## 文件位置

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/olares-folders-dark.svg">
  <img src="images/olares-folders.svg" width="960" alt="你的 home 中有仓库克隆、工作树和 Claude 登录。拉取请求和部署把修改送到 /opt。已安装的 Console 把校准、记录和设置保存在 /var/lib/mg400 和 /etc/mg400。">
</picture>

你的仓库克隆：

```text
dobot_mg400/
├── agents/furnace/     # 智能体
│   ├── CLAUDE.md       # 智能体的说明
│   ├── skills/         # firing、sample-search
│   ├── tools/          # console、bench、wait、record
│   └── runs/           # 智能体的记录，不进 Git
├── src/                # 设备服务、labctl 和 Console
├── scripts/bench/      # 完整操作
├── config/             # 设置
├── deploy/             # 安装
├── firmware/           # Arduino 程序
├── docs/               # 指南
└── tests/              # 自动检查
```

不要编辑 `/opt` 或 `/var/lib/mg400` 中的文件。修改你的克隆，再通过拉取请求和部署更新。

## 设置你的账户

你需要 Olares 上的 Linux 账户、已登记的 SSH 密钥和 LarePass VPN。可以让智能体替你设置，也可以手动设置。

### 设置提示词

填写开头的 5 项信息。把提示词粘贴给编程智能体，它可以在你自己的电脑上，也可以在 Olares 上。
你自己在浏览器中登录 Claude 和 GitHub。智能体给出命令，并检查结果。

```text
Set up my development environment on Olares, the computer that controls our lab.

My details:
- Linux account on Olares: USER
- Name for commits: YOUR NAME
- Email for commits: YOUR EMAIL
- GitHub username: GITHUB USERNAME
- Email of my Claude account: CLAUDE EMAIL

Rules:
- Ask me for each detail that is still a placeholder. Do not guess.
- I do each sign-in myself, in my own terminal and browser. Give me 1 command at a time and wait. Then check the result.
- Never ask for, open, print or copy a password, a token, a private key or a login file.
- Work only in my home folder, /olares/home/USER. Do not change other accounts, /opt, /etc or running services.
- Do not operate equipment and do not take control of a device. The only lab command in this task is the check in step 7.
- If a step is already done, check it and continue. Do not overwrite existing files, clones or settings. Ask me first.

Steps:
1. Connection. If you are not on Olares, ask me to turn on the LarePass VPN. Then test: ssh USER@100.64.0.1 whoami
   The account accepts only SSH keys. If access is denied, show me my public key, or help me make a key pair. A person who manages Olares must add the public key. Stop until the test works.
   Run each later command on Olares in a login shell: ssh USER@100.64.0.1, then bash -l. Without it, claude, gh and uv are not found.
2. Rules of the lab. Read /olares/home/START.md on Olares and follow it.
3. Programs. Check claude, gh, uv and git. If 1 is missing, tell me the official installation command for my own account. Run it after I agree.
4. Claude account. Ask me to run: claude auth login
   Then run claude auth status. The email must be the email of my Claude account.
5. GitHub account. Ask me to run: gh auth login --hostname github.com --git-protocol https --web
   Then run gh api user --jq .login. It must show my GitHub username.
   Set git config --global user.name and user.email to my details, then read them back.
6. Code. Run gh repo clone shc0507/dobot_mg400 ~/dobot_mg400, then uv sync --locked in that folder.
   Run gh api repos/shc0507/dobot_mg400 --jq .permissions.push. If it is false, tell me to ask the repository owner for access.
   Read AGENTS.md and docs/working-on-olares.en.md in the clone.
7. Lab connection. Run sudo labctl all session. It moves nothing. The page must be agent-USER.olares.

At the end, show a table with each step, the value that you checked and the result. List what I must still do.
Then tell me how to start the lab agent. Do not start it.
```

### 手动设置

把命令中的 `USER` 换成你的账户名。

1. 打开 VPN，然后登录：

   ```bash
   ssh USER@100.64.0.1
   ```

2. 登录你自己的 Claude 账户。如果没有 `claude`，[安装 Claude Code](https://code.claude.com/docs/en/setup)。

   ```bash
   claude auth login
   claude auth status
   ```

3. 登录你自己的 GitHub 账户。如果没有 `gh`，[安装 GitHub CLI](https://cli.github.com/)。设置提交使用的姓名和邮箱。

   ```bash
   gh auth login
   git config --global user.name "YOUR NAME"
   git config --global user.email "YOUR EMAIL"
   ```

4. 获取代码并安装依赖。如果没有 `uv`，[安装 uv](https://docs.astral.sh/uv/)。

   ```bash
   gh repo clone shc0507/dobot_mg400 ~/dobot_mg400
   cd ~/dobot_mg400
   uv sync --locked
   ```

5. 检查与实验室的连接。这条命令不移动任何设备。`page` 必须显示你的账户名。

   ```bash
   sudo labctl all session
   ```

VS Code 和 Claude 桌面版可以使用同一个 SSH 地址。

## 启动智能体

```bash
cd ~/dobot_mg400/agents/furnace
claude --plugin-dir .
```

先提出只读取状态的要求：

> 读取所有设备的状态并报告。不要发送控制命令。

然后说明你要的结果：

> 从 5x 到 50x 搜索特征“flake 7”。

- 你要求搜索特征后，智能体会切换物镜并移动位移台。这个要求也表示物镜不会碰到样品。
- 如果要在没有设备的情况下练习，要求智能体使用模拟 Console。见[炉子智能体](agent-cli.md#炉子智能体)。
- 每个智能体使用自己的会话名。默认名称为 `furnace-agent-USER`。

## 修改代码

1. 在单独的目录中创建分支：

   ```bash
   cd ~/dobot_mg400
   git fetch origin
   git worktree add -b USER/my-change ~/console-work/USER/worktrees/my-change origin/main
   cd ~/console-work/USER/worktrees/my-change
   uv sync --locked
   ```

2. 在这个目录中启动 `claude`，说明要修改什么。它会读取 [AGENTS.md](../AGENTS.md) 中的规则。
3. 用模拟设备测试。见[开发检查](development.md#开发检查)。
4. 推送分支，然后创建合并到 `main` 的拉取请求。
5. 合并不会改变实验台。[部署](deploy.md)是单独的步骤。部署前必须取得所有者同意，并确认没有人在使用设备。
