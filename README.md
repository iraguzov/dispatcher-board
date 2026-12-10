# Dispatcher Board

A local web board for running many **Claude Code agents** (and Codex, Cursor, Ollama models or any CLI)
in parallel across your projects. Every agent lives in its own `tmux` session; the board shows them as tiles
grouped into project columns, tells you who is working, who finished and who is waiting for an answer, and
lets you answer them — by keyboard, by voice, from the browser terminal or from your phone.

> **Status:** macOS only. The UI is in Russian. Source-available, non-commercial — see [License](#license).

<p align="center">
  <img src="docs/img/board-desktop.png" alt="Desktop version of the board: project columns with agent tiles showing their status — working, idle, waiting for an answer">
  <br><em>Desktop version: the board in a browser on the Mac — project columns, agent tiles with their status (working, idle, waiting for an answer).</em>
</p>

<p align="center">
  <img src="docs/img/board-mobile.png" width="260" alt="Mobile view: the same board opened on a phone through an ngrok tunnel">
  <br><em>Mobile view: the same board on a phone, reached from outside through an ngrok tunnel.</em>
</p>

## Who is it for

- You run **several Claude Code sessions at once** (different repos, git worktrees, roles like PM / Dev / QA)
  and lose track of which one is asking a question.
- You want to **drive agents by voice**: a "dispatcher" Claude session listens to you, reads the agents' screens
  and relays your answers, while you are away from the keyboard.
- You want to **check on agents from your phone** over a secure tunnel.
- You use **several accounts or tools** (two Claude subscriptions, Codex, a local Ollama model) and want each
  project pinned to one of them.

## Features

| | |
|---|---|
| **Project columns** | Sessions are grouped by project folder (`~/Code/<project>`; git worktrees `project-xyz` join the `project` column). Colors, order, pinned empty columns, parent/child tiles. |
| **Live status** | Each tile shows *idle / busy / asks / done*, the last prompt, the agent's last answer (the `Итог:` line if present) and an "unread" dot. |
| **Terminal panel** | Click a tile — the real terminal (tmux via [ttyd](https://github.com/tsl0922/ttyd)) opens on the right. Paste or drag images and files straight into Claude. |
| **File editor** | Monaco editor over the project files, Markdown preview, Cmd+click on a path in terminal output opens the file. |
| **Reveal in file manager** | File paths on tiles and in the terminal are clickable: Cmd+click (Ctrl+click on Windows/Linux) on a tile path, Cmd+Shift+click in the terminal shows the file in Finder / Explorer / your Linux file manager. Only files inside the allowed roots. |
| **Voice input** | Press Space, dictate a task, it is transcribed locally with [whisper.cpp](https://github.com/ggerganov/whisper.cpp) and sent to the selected agent. |
| **Voice dispatcher** | A Claude Code session (`dispatcher`) driven by your dictation that manages the other agents with the `sess` CLI and answers out loud (`sess say`). |
| **Subscriptions** | Per-project agent backend: Claude accounts, Codex, Cursor agent, Ollama (chat or Claude Code on Ollama), any custom command. |
| **Restore after reboot** | The board snapshots sessions every minute; `sess restore` / the "Restore sessions" button brings them back with `claude --resume`. |
| **Second Mac** | Sessions on another Mac over SSH appear as `host:name` and work like local ones. |
| **Mobile & external access** | Responsive UI with a mobile terminal input; reach it from anywhere through ngrok or Cloudflare Tunnel behind a login form. |
| **Installable app (PWA)** | Install the board from Chrome (desktop or Android: ⋮ → Install app) or Safari (Add to Home Screen); it opens full screen and respects the notch and gesture bar. |
| **Phone access button** | Header button with a phone icon: *Local (same Wi-Fi)* opens the board on your network with a QR code to scan (no password — trusted networks only); *Over the internet* lets you pick ngrok / your own server / Cloudflare and hands the setup request to the voice dispatcher. |
| **Text size** | «Aa» in the header: board scale 40–150 % and terminal font 4–24 px, remembered per device — fit more on a phone screen. |
| **`sess` CLI** | Everything the board does is scriptable: `sess ls / new / read / send / key / run / wait / restore / say`. |

### Voice control

The voice dispatcher is a Claude Code session you talk to: dictate with [Wispr Flow](docs/first-run.md#8-wispr-flow)
(or macOS Dictation) into its terminal, it reads the agents' screens and relays your answers. Details:
[docs/dispatcher.md](docs/dispatcher.md).

<p align="center">
  <img src="docs/img/voice-input.png" alt="Voice input window of the board: the dictated text, addressed to the selected agent, ready to edit and send">
  <br><em>Voice input: press Space, dictate a task — it is transcribed locally and sent to the selected agent.</em>
</p>

### File editor

The panel on the right also has a built-in file editor for the project of the selected agent. Markdown files (`.md`)
can be opened in a readable **preview** mode («Просмотр») instead of raw text, or side by side with the source.

<p align="center">
  <img src="docs/img/markdown-preview.png" alt="Built-in file editor: a Markdown file from a demo project shown as a rendered preview with headings, a numbered list and a table">
  <br><em>Markdown files open in a readable rendered preview in the board's built-in file editor.</em>
</p>

## Architecture

```
 Browser (Mac / phone)                                       your projects
   │  http://127.0.0.1:8765                                   ~/Code/<project>
   ▼                                                                ▲
 ui/server.py  ── board server, Python stdlib, 127.0.0.1 only       │
   │  ├─ /api/*            → bin/sess  ──────────► tmux sessions ───┘  (claude / codex / cursor / ollama / …)
   │  ├─ /tty/*  (proxy)   → ttyd :8767 → bin/attach → tmux attach
   │  ├─ /api/transcribe   → ffmpeg → whisper-server :8766
   │  ├─ /api/fs/*         → ui/files.py (editor, limited to allowed roots)
   │  └─ snapshot every 60 s → <state dir>/sessions.json  (used by sess restore)
   │
   ├─ config: bin/boardconfig.py ← .env, config/ (or ~/.config/sess/)
   ├─ subscriptions: bin/subs.py ← subscriptions.json + config/secrets/<id>.env
   ├─ second Mac: ssh <host> tmux …   (hosts listed in config/hosts)
   └─ external access: tunnel (ngrok / cloudflared) → 127.0.0.1:8765, cookie login (board-auth)
```

- **Board server** (`ui/server.py`) — a single Python process, no dependencies beyond the standard library.
  Listens on `127.0.0.1` only; starts `whisper-server` and `ttyd` itself.
- **`sess` CLI** (`bin/sess`, zsh) — the only way the board and the voice dispatcher touch agents.
- **ttyd** — the in-browser terminal, proxied by the board under `/tty` so only one port is ever exposed.
- **Config** (`bin/boardconfig.py`) — reads `.env` and finds every config file: env var → `config/` → `~/.config/sess/`.
- **Subscriptions** (`bin/subs.py`) — which command and environment a new session starts with.
- **launchd** — optional service that starts the board at login and restarts it on crash.

Details: [docs/architecture.md](docs/architecture.md).

## First run

```sh
git clone https://github.com/<owner>/dispatcher-board.git ~/Code/dispatcher && cd ~/Code/dispatcher
scripts/setup.sh --guide
```

The guide explains every component — Homebrew, tmux, Claude Code (install and `/login`), ttyd, whisper-server,
**Wispr Flow** for talking to the voice dispatcher, voice output, subscriptions, tunnels for phone access, the
dispatcher's personal context, a second Mac — **why you need it, how to install and configure it, and whether it is
already in place**. It changes nothing. Same content as text: [docs/first-run.md](docs/first-run.md).

## Quick start

Prerequisites: macOS with [Homebrew](https://brew.sh) and `git`.

```sh
# 0. Get the code (any folder works)
git clone https://github.com/<owner>/dispatcher-board.git ~/Code/dispatcher && cd ~/Code/dispatcher

# 1. Dependencies: Homebrew packages from the Brewfile (python, tmux, ttyd, ffmpeg, whisper-cpp)
brew bundle --file=Brewfile
curl -fsSL https://claude.ai/install.sh | bash && claude      # then /login inside Claude Code, then /exit
# Python packages: none — the board uses the standard library only (requirements.txt is intentionally empty)

# 2. Setup (idempotent, asks before every optional step): .env, login password (>= 10 chars),
#    ~/bin/sess link, Whisper model (~1.6 GB), optional launchd service
scripts/setup.sh

# 3. Start the board (if you did not install the launchd service)
python3 ui/server.py
open http://127.0.0.1:8765

# 4. Start your first agent
sess new myapp ~/Code/myapp "Dev · first task"
sess ls
```

`setup.sh` checks dependencies, creates `.env` from the template, asks you for the login password used for external
access (via `ui/server.py set-password`; there is no default password), offers to create the dispatcher's personal
context, links `sess` into `~/bin`, optionally downloads the Whisper model and installs the launchd service.
See [docs/installation.md](docs/installation.md). Settings live in `.env` and `config/` —
[docs/configuration.md](docs/configuration.md).

## Documentation

| | |
|---|---|
| [First run](docs/first-run.md) | guided tour of every component, incl. third-party tools |
| [Installation](docs/installation.md) | requirements, step-by-step setup, what `setup.sh` does, uninstall |
| [Configuration](docs/configuration.md) | config layout, env vars, turning each feature on and off |
| [Board features](docs/features.md) | everything the UI can do, hotkeys |
| [`sess` CLI](docs/sess.md) | command reference |
| [Subscriptions](docs/subscriptions.md) | Claude accounts, Codex, Cursor, Ollama, custom commands |
| [Remote access](docs/remote-access.md) | phone, tunnels (ngrok / Cloudflare), second Mac |
| [Voice dispatcher](docs/dispatcher.md) | the voice-driven Claude session that manages the others |
| [Architecture](docs/architecture.md) | how the pieces fit, state files, security model |
| [Contributing](CONTRIBUTING.md) | working on the board: worktrees, restarting via launchd, tmux isolation in tests |

## Security in one paragraph

The board can type into terminals where agents run with `--dangerously-skip-permissions`, so whoever reaches it
controls your machine. It listens on `127.0.0.1` only. Local access (loopback, local `Host`) needs no login; the page,
terminal and file API reject foreign `Host` headers (DNS rebinding). External access is possible **only** through a
tunnel you start yourself: requests with tunnel headers or a foreign `Host` need a login cookie, and the tunnel must
rewrite `Host` to `localhost:<port>`. There is no default password: you set it (`setup.sh` / `ui/server.py
set-password`, ≥ 10 characters), it is stored as a PBKDF2 hash in a `0600` file outside git. If it leaks, change it
with `--logout-all`. Read [docs/remote-access.md](docs/remote-access.md#security) before exposing the board.

## License

**Source-available, non-commercial.** Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE):
free for any non-commercial use (personal, research, education, non-profits); commercial use is not permitted.
Copyright © 2026 Ilya Raguzov.
