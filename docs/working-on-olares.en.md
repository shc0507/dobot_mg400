# Work with the lab on Olares

[中文](working-on-olares.md)

The AI agent runs on Olares, the computer that controls the lab. You tell it in a terminal what you want. It operates the equipment with `labctl` and checks each result.
The web page stays open beside it. Use the page to watch the lab, to operate a device by hand, and to stop.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/how-we-work-dark.svg">
  <img src="images/how-we-work.svg" width="960" alt="You ask the AI agent on Olares in a terminal, or open the Console in a browser. The agent sends labctl commands to the Console. The Console sends them to the device services, which operate the equipment.">
</picture>

| I want to… | Use |
| --- | --- |
| Run an experiment, search a feature, transfer a chip | [The agent](#start-the-agent) |
| Watch cameras, temperatures and device states | The [main Console](http://100.64.0.1:8080/) in a browser |
| Move 1 device by hand, calibrate, set the turret zero | The [main Console](http://100.64.0.1:8080/) in a browser |
| Try a new Console version | The [test Console](http://100.64.0.1:8082/). It moves the same real equipment |
| Stop all motion | **STOP ALL MOTION** in the page, or `sudo labctl all stop` |
| Stop heat and gas | **Stop heat and gas** in the page, or `sudo labctl furnace stop` |

## Features that we do not use now

These features are still in the web page and in the code. They are not part of the current work.

| Feature in the web page | Use this now |
| --- | --- |
| **Account**: users and sessions | Your own Linux account on Olares |
| **Account**: API keys, usage and cost | Your own Claude login on Olares |
| **Sample Transfer** → **Chip Transfer** | Ask the agent. It runs the [bench script](bench.en.md) `chip_transfer.py` |
| **Agent Connect** and the local Agent Portal | The agent on Olares with [`labctl`](agent-cli.en.md) |

The other parts of **Sample Transfer** stay in use. `labctl transfer` moves the stage to the positions that you save there.

## How the system is built

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/system-layers-dark.svg">
  <img src="images/system-layers.svg" width="960" alt="The browser and the AI agent reach the main Console or the test Console. Both Consoles use the same device services and the same equipment. A stop from labctl also goes directly to the device services.">
</picture>

- **Console**: shows the lab, records events, and lets 1 person or agent at a time control a device.
- **Services**: 1 program for each device. It holds the connection and checks the limits.
- **Shared equipment**: both Consoles use the same services. A command on the test Console moves the real device.
- **Stop**: needs no control. With the main Console, a `labctl` stop also goes directly to the services. It works when the Console is down.

See [system design](system-design.en.md) for the responsibilities and [deployment](deploy.en.md) for all services.

## How the agent operates a device

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/one-command-dark.svg">
  <img src="images/one-command.svg" width="960" alt="You ask. The agent chooses the command. Its tool sends the command once with labctl. The Console checks the control. The service checks the limits, moves the device and reads it back. The agent reports the result with the reading.">
</picture>

- The agent never connects to a device directly.
- A tool sends each command 1 time. After an unknown result, the agent reads the state first.
- The result is `confirmed` only when a reading shows it. The other results are `unconfirmed`, `refused`, `failed` and `error`.
- For a complete operation, for example a chip transfer or a heating step, the agent runs a [bench script](bench.en.md). The script also uses `labctl`.
- Heating, gas flow and arm motion need the owner's yes first. See [Bench entrypoints](bench.en.md).

## Where the files are

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/olares-folders-dark.svg">
  <img src="images/olares-folders.svg" width="960" alt="Your home folder holds your clone, your worktrees and your Claude login. A pull request and a deployment bring a change to /opt. The installed Consoles keep calibration, records and settings in /var/lib/mg400 and /etc/mg400.">
</picture>

Your clone of this repository:

```text
dobot_mg400/
├── agents/furnace/     # the agent
│   ├── CLAUDE.md       # its instructions
│   ├── skills/         # firing, sample-search
│   ├── tools/          # console, bench, wait, record
│   └── runs/           # its records, not in Git
├── src/                # device services, labctl and the Console
├── scripts/bench/      # complete operations
├── config/             # settings
├── deploy/             # installation
├── firmware/           # Arduino programs
├── docs/               # guides
└── tests/              # automated checks
```

Do not edit files in `/opt` or `/var/lib/mg400`. Change your clone, then use a pull request and a deployment.

## Set up your account

You need a Linux account on Olares with your SSH key, and the LarePass VPN. An agent can do the setup for you, or you can do it by hand.

### Setup prompt

Fill in the 5 details at the top. Paste the prompt into a coding agent on your own computer or on Olares.
You sign in to Claude and GitHub yourself in the browser. The agent gives you the commands and checks the result.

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

### Setup by hand

In the commands, replace `USER` with your account name.

1. Turn on the VPN. Sign in:

   ```bash
   ssh USER@100.64.0.1
   ```

2. Sign in to your own Claude account. If `claude` is missing, [install Claude Code](https://code.claude.com/docs/en/setup).

   ```bash
   claude auth login
   claude auth status
   ```

3. Sign in to your own GitHub account. If `gh` is missing, [install the GitHub CLI](https://cli.github.com/). Set the name and email of your commits.

   ```bash
   gh auth login
   git config --global user.name "YOUR NAME"
   git config --global user.email "YOUR EMAIL"
   ```

4. Get the code and install its packages. If `uv` is missing, [install uv](https://docs.astral.sh/uv/).

   ```bash
   gh repo clone shc0507/dobot_mg400 ~/dobot_mg400
   cd ~/dobot_mg400
   uv sync --locked
   ```

5. Check the connection to the lab. This command moves nothing. `page` must show your account name.

   ```bash
   sudo labctl all session
   ```

VS Code and the Claude desktop app can use the same SSH address.

## Start the agent

```bash
cd ~/dobot_mg400/agents/furnace
claude --plugin-dir .
```

Start with a request that only reads:

> Read the state of all devices and report it. Do not send control commands.

Then name the result that you want:

> Search the feature "flake 7" from 5x to 50x.

- Your request to search a feature starts the lens changes and the stage moves. It also says that the lenses clear the sample.
- To practice without equipment, ask for the simulated Console. See [Furnace agent](agent-cli.en.md#furnace-agent).
- Give each agent its own session name. The default is `furnace-agent-USER`.

## Change the code

1. Make a branch in its own folder:

   ```bash
   cd ~/dobot_mg400
   git fetch origin
   git worktree add -b USER/my-change ~/console-work/USER/worktrees/my-change origin/main
   cd ~/console-work/USER/worktrees/my-change
   uv sync --locked
   ```

2. Start `claude` in this folder and describe the change. It reads the rules in [AGENTS.md](../AGENTS.md).
3. Test with simulated devices. See [Development checks](development.en.md#development-checks).
4. Push the branch and open a pull request into `main`.
5. A merge changes nothing on the bench. A [deployment](deploy.en.md) is a separate step. It needs the owner's yes. Before it starts, make sure that nobody uses the equipment.
