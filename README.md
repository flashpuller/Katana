# Katana

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Windows | Linux | macOS](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-0078D6.svg)](#what-you-need)
[![tests](https://github.com/flashpuller/Katana/actions/workflows/tests.yml/badge.svg)](https://github.com/flashpuller/Katana/actions/workflows/tests.yml)

An open-source coding agent for local models and OpenAI-compatible APIs, including NVIDIA NIM. It reads and edits your project, runs PowerShell and
Python, searches files and the web, and remembers your chats. Use any model you like: a small one on your own PC or a
big one in the cloud. It works with LM Studio, Ollama, llama.cpp, vLLM, Jan, Strata, a server on another PC in your
network, cloud APIs (OpenAI, NVIDIA NIM, Claude, Gemini, DeepSeek, Groq, Mistral, xAI, OpenRouter ...) or any OpenAI-compatible
URL.

You get three things:

- **Katana app**: its own window with chats, projects, the files of the project, a real terminal, a browser and the
  changes of each chat; the same on Windows, macOS and Linux
- **Katana CLI**: the same agent in any terminal (`katana`), plus `katana --print "..."` for scripts and CI
- **browser extension**: the agent works in your own Chrome / Edge

![Katana app: a chat with the agent's steps, and the chat's changes in the panel on the right](.github/assets/app.png)

| Katana CLI | browser extension |
|---|---|
| [![Katana CLI in a terminal](.github/assets/cli.png)](.github/assets/cli.png) | [![the Katana side panel next to a web page](.github/assets/browser.png)](.github/assets/browser.png) |

## Why Katana

Most coding agents are tuned for one big cloud model. Katana is tuned so that **any** model does good work, and
so that a small local model on a home PC is still useful:

- **Fast on local servers.** The prompt stays byte-identical between requests, so llama.cpp, LM Studio, Ollama and
  vLLM reuse their prompt cache instead of reading the whole conversation again on every step.
- **Small contexts work.** It runs well in a 32k context: compact tool results, a token-budgeted repository map,
  automatic compaction of long chats, and folder docs and rules loaded only when a file is touched.
- **Broken tool calls get fixed.** Malformed JSON, wrong argument names, leaked markup and repeated calls are
  repaired or caught before they waste a step. PowerShell commands are checked before they run.
- **Big models get room.** With a large model and context it plans the work, delegates parts to subagents, checks
  the result with a reviewer and fixes what fails (`ultra` effort).
- **Windows first, the others too.** A persistent PowerShell session, CRLF-safe edits, cp1251 / UTF-8 detection, no
  WSL needed; the app window and its terminal work the same on Linux and macOS, on x64 and ARM64.

Tested with models from small quantized ones (Qwen3 in IQ2/IQ3 on a 32-49k context) up to large ones such as
Qwen 3.8 Flash Next.

### Features

| | |
|---|---|
| **Modes** | Plan, Manual, Accept edits, Auto. Allow / deny / ask rules per tool and command, protected paths |
| **Tools** | read / edit / patch / write files, grep, PowerShell, Python, background tasks, web search and fetch, browser |
| **Voice** | `katana voice`: say "Jarvis" and talk; 32 languages, speech recognition and the voice run on your PC. It can answer only your voice. Turn it on in Settings → General (its models, 320 MB to 1 GB, are installed from there). New, tried on Windows only |
| **Undo** | a checkpoint before every edit: `/undo` and rewind to any earlier message |
| **Memory** | `MEMORY.md` files per project and per user, path-scoped rules, `@imports` |
| **Extend** | skills, custom slash commands, subagents, hooks (7 events), MCP servers |
| **Headless** | `--print` with `text`, `json` or `stream-json` output, `--continue`, `--allowed-tools`, `--max-turns` |
| **Interface** | English or Russian (Settings → General); every text is one row of `agent/katana/texts.csv`, so a language is one more column |
| **Cloud help** | `/cloud` asks a cloud model about a task while the project code stays on your PC |

## What you need

- Windows 10 or 11, Linux, or macOS
- A model server: on this PC (LM Studio, Ollama, llama.cpp, Strata ...), on another PC in your network, or a cloud
  API key. It doesn't have to be running while you install.

## Install

Copy the commands for your system, paste them into a terminal and press Enter. The first block installs what is needed to
build Katana (Git and Node.js 24); skip it if you have them. The second one downloads Katana and installs it.

### Windows

In PowerShell (Start → type "PowerShell"):

```powershell
winget install -e --id Git.Git
winget install -e --id OpenJS.NodeJS.LTS
```

Close PowerShell, open it again, then:

```powershell
git clone https://github.com/flashpuller/Katana.git "$HOME\Katana"
powershell -ExecutionPolicy Bypass -File "$HOME\Katana\install.ps1"
```

Start it: the **katana app** shortcut on the desktop, or `katana app` in a new terminal.

### macOS

In Terminal, with [Homebrew](https://brew.sh):

```sh
brew install git node@24
brew link --overwrite --force node@24
```

```sh
git clone https://github.com/flashpuller/Katana.git ~/Katana
sh ~/Katana/install.sh
```

Start it: **katana** in Launchpad, or `katana app` in a new terminal.

### Linux

Ubuntu, Debian, Mint:

```sh
sudo apt update && sudo apt install -y git curl
curl -fsSL https://deb.nodesource.com/setup_24.x | sudo -E bash -
sudo apt install -y nodejs
```

Fedora, RHEL:

```sh
curl -fsSL https://rpm.nodesource.com/setup_24.x | sudo bash -
sudo dnf install -y git nodejs
```

Arch:

```sh
sudo pacman -S --needed git nodejs npm
```

Then, on any of them:

```sh
git clone https://github.com/flashpuller/Katana.git ~/Katana
sh ~/Katana/install.sh
```

Start it: **katana** in the app menu, or `katana app` in a new terminal.

### What setup does

- It finds Python 3.10+ or installs Python 3.12 for you (Windows: winget or python.org; Linux / macOS:
  [uv](https://docs.astral.sh/uv/) in `~/.katana/uv`, no sudo).
- It builds the app window's page, installs the app and the CLI, makes the shortcuts and adds `katana` to PATH.
- It looks for a model server on this computer. It never starts one for you: if yours isn't running, its address is
  saved and Katana connects once you start it.
- The app window is Electron, downloaded once for your computer from its official releases. If it cannot be downloaded,
  or Windows refuses it, Katana opens in your browser.

On Linux / macOS setup asks for the folder (default `~/.local/share/katana`) and the model server, and:

- the program gets its own Python environment `<folder>/program/.venv` (the system Python is never changed)
- `katana` is linked in `~/.local/bin`; if that folder is not in your PATH yet, setup adds it to your shell's start
  file (`~/.bashrc`, `~/.zshrc` ...) with a marker line that `katana uninstall` takes out again

<details>
<summary>More install options</summary>

Set them before the install command:

| | Windows | Linux / macOS |
|---|---|---|
| ask everything in a setup window | `$env:KATANA_ASK = "1"` | asked in a terminal anyway |
| ask nothing | the default | `export KATANA_YES=1` |
| another model server | `$env:KATANA_ARGS = "--base-url 192.168.0.10:1234 --model qwen3"` | `export KATANA_ARGS="--base-url 192.168.0.10:1234 --model qwen3"` |

More for `KATANA_ARGS`: `--dir`, `--ctx`, `--no-path`, `--no-shortcut`.

</details>

## Start

Use the **Katana app** or **Katana CLI** shortcut (desktop and Start menu), or from any terminal:

| command | what it does |
|---|---|
| `katana` | the CLI, working in the current folder |
| `katana app` | the app window |
| `katana --print "fix the failing test"` | one answer, no UI (`--output-format json` / `stream-json`) |
| `katana configure` | change the model server or model |
| `katana shortcuts` | bring back deleted shortcuts |
| `katana uninstall` | remove Katana (`--purge` also removes chats and settings) |

Open a **new** terminal window after installing, so it sees the updated PATH.

The install folder (`%LOCALAPPDATA%\Programs\katana`) is kept simple:

```
katana app.bat   the app window
katana CLI.bat   the agent in a terminal
README.txt          what is what, how to change the server, the browser extension
program\            everything else
configs\            every setting, and nothing else
```

`configs\` holds every setting you can change. Each section of Settings has its own file with every option in it, the
ones you never changed too: `general.json`, `chat.json`, `connection.json` (the model server), `answers.json`,
`cloud.json`, `tools.json` (outside agents), `mcp.json`, `hooks.json`, `permissions.json`, `voice.json`, `browser.json`.
Next to each file is its schema (`general.schema.json` ...): what every option means, the values it takes and its
default; VS Code and other editors show it as hints while you type. `null` means "not set". Change the `.json`, not the
schema: every version writes its schemas again. Also there: `settings.json` (rare options that are not in the window),
`app-config.json` (the window's list of projects), `models.json` (every program - Basalt, Ollama, LM Studio, llama.cpp, your engines - with its models and its active one; add a model by hand),
`engines.json` (the engines and how each one starts; add one by hand), `launch.json` (Start models),
`trusted_folders.json` and `texts.csv` (every text of the interface: add a column for a
new language). Edit them by hand, in the app (Settings shows a change at once), or ask the agent to. Your chats and
memory live in `%USERPROFILE%\.katana`. Updating or reinstalling keeps both; an update keeps your own changes to
`texts.csv`.

On Linux / macOS the folder (`~/.local/share/katana`) holds `README.txt`, `configs/` and `program/` (with
`program/bin/katana`, the launcher); the data is in `~/.katana`. `katana shortcuts` makes the menu entries /
`katana.app` again.

## Model servers

| server | notes |
|---|---|
| LM Studio | load the model with a large enough context (`lms load <model> --context-length 32768`) |
| Ollama | setup offers to raise `OLLAMA_CONTEXT_LENGTH` (the default 4096 is too small) |
| llama.cpp | `-c` is split between `-np` slots: `-c 65536 -np 2` gives each slot 32768 |
| vLLM, Jan | found on this PC by setup; any OpenAI-compatible server works through its URL |
| Strata | `127.0.0.1:8080`; model and context are read at every start |
| another PC | type its address in any form: `192.168.0.10`, `192.168.0.10:1234`, `http://pc:8080/v1` (the port and `/v1` are found); that server must listen on the network |
| cloud | OpenAI, NVIDIA NIM, Anthropic (Claude), Google Gemini, DeepSeek, Groq, Mistral, xAI (Grok), OpenRouter, Together AI, Cerebras: pick one and paste your API key |
| anything else | any OpenAI-compatible URL, with or without a key |

Choose or change the server in setup, with `katana configure`, with `/server` in the CLI, or in the app under
**Settings → Connection**. A 32k context is enough; more is better. The bigger the model, the more you can hand it at
once.

## Safety

Katana runs commands and edits files on your PC, so read what it is about to do:

- The app starts in **Plan** mode (read-only). **Manual** asks before every change, **Accept edits** lets file edits
  through and asks before commands, **Auto** runs on its own.
- Even in Auto, irreversible actions are stopped for your OK: download-and-run, force push, discarding uncommitted
  work, recursive deletes outside the project, disk-level operations. Writing to protected paths (`.env`, `.ssh`,
  `AppData`, plus your own `protected_paths`) is refused. Allow / deny / ask rules in `settings.json` tighten this
  further.
- Nothing leaves your PC except the requests to the model server you chose, web search / fetch when the agent uses
  them, and `/cloud` requests you approve (they carry the task, not your code).

Katana is provided as is, without warranty or liability: see [SECURITY.md](SECURITY.md).

## Browser extension

Open the app, go to **Settings → Browser**, turn it on, then press **Open the step-by-step guide**. The
guide shows, with screenshots, which folder to load in `chrome://extensions` (Developer mode → Load unpacked).

## Update / uninstall

- **Update:** get the new version and install it over the old one; your chats and settings stay. Windows:

  ```powershell
  git -C "$HOME\Katana" pull
  powershell -ExecutionPolicy Bypass -File "$HOME\Katana\install.ps1"
  ```

  macOS and Linux:

  ```sh
  git -C ~/Katana pull
  sh ~/Katana/install.sh
  ```

- **Uninstall:** `katana uninstall` (or `program\bin\uninstall.bat` in the install folder). It removes the program,
  its shortcuts, its PATH entry and the browser bridge, and keeps `configs\` and your chats in
  `%USERPROFILE%\.katana`; `katana uninstall --purge` removes those too.
## Run from source

```
git clone https://github.com/flashpuller/Katana
cd Katana
python agent\local_agent.py          # the CLI; asks for the model server on first start
cd ui; npm ci; npm run build; cd ..  # the app window's page (Angular; needs Node.js 24)
python agent\local_agent.py --app    # the app window (Electron is downloaded once on the first start)
python agent\run_all_tests.py        # the test suites
```
**Build it in one click:** `build.cmd` on Windows, `build.command` on macOS and Linux. The program comes out in `build/`:
ready to run or install in `build/katana/`, and packed in `build/katana.zip`. It needs Python 3.10+ and Node.js.

Working on the window's page: see [ui/README.md](ui/README.md) (`npm start` shows it in your browser and rebuilds it
on every change).

| folder | what's inside |
|---|---|
| `agent\` | the agent: `local_agent.py`, the `katana\` package, `install.py` (setup wizard), `tests\` |
| `desktop\` | the app window: Electron (JavaScript), the same on Windows, macOS and Linux; Electron itself is downloaded once |
| `ui\` | the app window's page: Angular 22, built into `agent\katana\webapp\ui` |
| `installer\` | `build.py` (what `build.cmd` and `build.command` run) builds the program into `build\`; pushing a `v*` tag builds it on GitHub for the release |

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache-2.0](LICENSE). The browser extension is based on [OpenSidekick](agent/katana/chrome/extension/LICENSE-OpenSidekick.txt)
(MIT). The app window runs on [Electron](https://www.electronjs.org/) (MIT), downloaded from its official releases;
the packages built into the window's page are listed in `3rdpartylicenses.txt` next to it.
