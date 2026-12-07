# Installation

New here? Start with the guided tour: `scripts/setup.sh --guide` ([first run](first-run.md)). It explains every
component (including third-party tools like Claude Code, Wispr Flow and tunnels) and checks what is installed.

## Requirements

The board is built for **macOS** (launchd, `osascript`, the system `say` voice, Homebrew paths).
Apple Silicon with Homebrew in `/opt/homebrew` is the tested setup.

| Tool | Level | Used for | Install |
|---|---|---|---|
| Python ≥ 3.9 | required | board server, `sess restore`, subscriptions. Standard library only | `brew install python` |
| tmux | required | every agent runs in a tmux session | `brew install tmux` |
| zsh | required | the `sess` CLI is a zsh script | preinstalled |
| Claude Code (`claude`) | required | the default agent | `curl -fsSL https://claude.ai/install.sh \| bash`, then `claude` → `/login` |
| curl | required | request to the local Whisper server | preinstalled |
| ttyd | recommended | terminal panel on the board | `brew install ttyd` |
| ffmpeg | recommended | voice input (converts browser audio) | `brew install ffmpeg` |
| whisper.cpp (`whisper-server`) + model | recommended | voice input, local speech-to-text | `brew install whisper-cpp`, model via `setup.sh --whisper-model` |
| Wispr Flow | optional | system-wide dictation to talk to the voice dispatcher | `brew install --cask wispr-flow` |
| ngrok **or** cloudflared | optional | access from phone / other networks | `brew install --cask ngrok` / `brew install cloudflared` |
| Piper | optional | neural Russian voices for `sess say` (fallback: macOS voice Milena) | see [configuration](configuration.md#voice-output-sess-say) |
| codex, cursor-agent, ollama | optional | non-Claude [subscriptions](subscriptions.md) | `brew install codex`, `curl https://cursor.com/install -fsS \| bash`, `brew install ollama` |

The file editor loads Monaco, marked and DOMPurify from `cdn.jsdelivr.net`, so it needs internet access.
`ttyd` and `whisper-server` must be in `/opt/homebrew/bin` (see [fixed paths](configuration.md#fixed-paths)).

## Step by step

Prerequisites: macOS, [Homebrew](https://brew.sh), `git`. Python packages: **none** — the board uses the standard
library only (`requirements.txt` is intentionally empty; it only documents the optional Piper venv).

1. **Clone**
   ```sh
   git clone https://github.com/<owner>/dispatcher-board.git ~/Code/dispatcher && cd ~/Code/dispatcher
   ```
   Any folder works; the voice dispatcher runs in the repo folder (`DISPATCHER_DIR`). Your projects are expected in
   `~/Code/<project>` (change with `DISPATCHER_CODE_DIR` in `.env`).
2. **Dependencies**
   ```sh
   brew bundle --file=Brewfile          # python, tmux, ttyd, ffmpeg, whisper-cpp (optional casks are commented out)
   curl -fsSL https://claude.ai/install.sh | bash
   claude                               # inside Claude Code: /login, then /exit
   ```
   `scripts/setup.sh --check` shows what is still missing.
3. **Setup** — `scripts/setup.sh` (interactive, safe to re-run; see [below](#what-setupsh-does)). It creates `.env`,
   asks for the login password for external access (≥ 10 characters), links `~/bin/sess`, offers the Whisper model and
   the launchd service. If `~/bin` is not in your `PATH`, add `export PATH="$HOME/bin:$PATH"` to `~/.zshrc` and open a
   new terminal.
4. **Configs (optional)** — the defaults work without any config file. When you need a project color, a second
   account, API keys or a second Mac, copy the matching template from `config/*.example*` to `~/.config/sess/`:
   exact commands in [configuration → copy commands](configuration.md#copy-commands).
5. **Start the board** — already running if you installed the launchd service; otherwise
   `python3 ui/server.py` (prints `http://127.0.0.1:8765`, keep the terminal open). Open <http://127.0.0.1:8765>.
   Local access needs no login. In Chrome you can install it as an app («Терминальная»).
6. **First agent** — `sess new myapp ~/Code/myapp "Dev · first task"`, or «+ проект» on the board, then «+» in the
   column. If Claude asks whether to trust the folder, answer in the terminal panel (click the tile).
7. **Optional** — [remote access](remote-access.md), [subscriptions](subscriptions.md),
   [voice dispatcher](dispatcher.md), [second Mac](remote-access.md#second-mac), settings in `.env`
   ([configuration](configuration.md)).

## `setup.sh` options

| Option | Effect |
|---|---|
| `--guide` | first-run guide: purpose, install and configure steps, status of every component. Changes nothing |
| `--check` | dependencies and where every config file is found. Changes nothing |
| `--reset-password` | set a new login password (runs `python3 ui/server.py set-password`) |
| `--logout-all` | with `--reset-password`: new cookie secret — every logged-in device is logged out |
| `--login <name>` | login name, when the password is (re)set |
| `--launchd` / `--no-launchd` | install the launchd service without asking / never touch launchd |
| `--whisper-model` | download the Whisper model without asking |
| `--yes` | answer "yes" to optional questions (the password is still typed by you) |
| `--no-pause` | with `--guide`: don't wait for Enter between sections |

`setup.sh` needs `bin/boardconfig.py` (the config module) and reads all paths from it, so it always agrees with the
board, including `.env`, `DISPATCHER_CONFIG_DIR`, `DISPATCHER_STATE_DIR`, `BOARD_AUTH_FILE` and
`DISPATCHER_SUBSCRIPTIONS`.

## What `setup.sh` does

Each step prints ✓ (done / already in place), ! (needs attention) or – (skipped, optional). Nothing is deleted.

1. **Platform** — macOS check; elsewhere warns and continues.
2. **Dependencies** — looks up every tool from the table and prints the install command for missing ones. Stops if a
   *required* tool is missing. Warns if `ttyd`/`whisper-server` are outside `/opt/homebrew/bin` or the model is missing.
3. **Config directories and templates**
   - creates the state directory (`~/.config/sess` or `$DISPATCHER_STATE_DIR`) with mode `0700`;
   - copies `.env.example` → `.env` if `.env` does not exist (everything in it is commented out = defaults) and checks
     that `.env` is git-ignored;
   - **does not** copy `config/subscriptions.example.json`: it contains demo entries; the real subscriptions file is
     created automatically from the Claude folders found on disk;
   - offers to create the dispatcher's personal context `~/.config/sess/CLAUDE.personal.md` from
     `config/CLAUDE.personal.example.md`.

   Where real config files should live (`~/.config/sess/` "for yourself" vs `config/` "downloaded the repo") and
   copy commands for each template: [configuration](configuration.md#where-to-keep-your-config--pick-one).
3b. **Summary line «Итог:»** — for `~/.claude/CLAUDE.md` and the `CLAUDE.md` in the `CLAUDE_CONFIG_DIR` of every
   Claude subscription of this Mac (a second account has its own global `CLAUDE.md`), offers to append the rule from
   `config/agents-CLAUDE.example.md` (tiles show that line). Files that already contain `Итог:` are left alone;
   accounts whose folder does not exist yet are skipped. See [dispatcher](dispatcher.md#the-summary-line-итог).
4. **Login for external access** — if `board-auth` exists anywhere in the lookup order, it is kept (permissions fixed
   to `0600`). Otherwise, or with `--reset-password`, it runs `python3 ui/server.py set-password` — the one and only
   password tool: login (default `$BOARD_LOGIN` or your macOS user name), password ≥ 10 characters typed twice,
   PBKDF2 hash, `0600`. On a password change it asks whether to log out every device (`--logout-all` = yes).
   Without a terminal the step is skipped: the board creates the login on first start (`BOARD_PASSWORD` from `.env`,
   or a generated password in `~/.config/sess/board-initial-password`). Details:
   [configuration](configuration.md#board-auth).
5. **`sess` CLI** — makes `bin/` scripts executable and symlinks `~/bin/sess` → `<repo>/bin/sess` (an existing
   different `~/bin/sess` is left untouched). Warns if `~/bin` is not in `PATH`.
6. **Whisper model** — offers to download `~/.local/whisper-models/ggml-large-v3-turbo.bin` (~1.6 GB) from the
   whisper.cpp Hugging Face repository.
7. **launchd service** — offers to render `launchd/dispatcher-board.plist.example` (placeholders `__LABEL__`,
   `__REPO__`, `__HOME__`, `__PYTHON__`) into `~/Library/LaunchAgents/local.dispatcher-board.plist` (label:
   `DISPATCHER_LAUNCHD_LABEL`), validate it with `plutil` and load it. The board then starts at login, restarts on
   crash and logs to `~/Library/Logs/dispatcher-board.log`. **No settings are copied into the plist** — the board
   reads `.env` itself, and a variable in the plist would override `.env`. Re-running reloads the service only if the
   plist changed. If another `*dispatcher-board` service is loaded, the step is skipped (two boards, one port).

## Managing the service

```sh
L=local.dispatcher-board
launchctl kickstart -k gui/$(id -u)/$L      # restart (after a password change, .env edit or code update)
launchctl bootout gui/$(id -u)/$L           # stop and unload
launchctl print gui/$(id -u)/$L | grep -E 'state|pid|last exit'
tail -f ~/Library/Logs/dispatcher-board.log
```

If the port is busy (the board is already running) a second copy exits immediately; launchd retries at most every
10 seconds. If the board created a password on its first launchd start, the log names the file
(`~/.config/sess/board-initial-password`); read it, then change it with `scripts/setup.sh --reset-password`.

## Updating

```sh
git pull
launchctl kickstart -k gui/$(id -u)/local.dispatcher-board   # or restart python3 ui/server.py
```

Agents are not affected by a board restart: they live in tmux.

## Uninstall

```sh
launchctl bootout gui/$(id -u)/local.dispatcher-board
rm ~/Library/LaunchAgents/local.dispatcher-board.plist ~/bin/sess
python3 bin/boardconfig.py     # shows where your config lives — review before deleting
rm -r ~/.config/sess           # state, snapshot, login, subscriptions (if kept there)
```

tmux sessions keep running until you close them (`tmux kill-session -t <name>`).

## Troubleshooting

| Symptom | Check |
|---|---|
| Board page does not open | `tail ~/Library/Logs/dispatcher-board.log`; «порт 8765 занят» means another copy runs |
| Terminal panel is black / 502 | `ttyd` at `/opt/homebrew/bin/ttyd`? |
| Voice input fails («распознавание не удалось») | `ffmpeg`, `whisper-server` at `/opt/homebrew/bin`, model file, browser microphone permission |
| `.env` change has no effect | restart the board; a variable set in the shell or the plist wins over `.env` (old plists from earlier setup versions may contain copied values — re-run `scripts/setup.sh --launchd`) |
| Tiles show no sessions | `tmux ls` works for the same user; sessions named `dispatcher*` are hidden on purpose |
| Phone: 403 after login | the tunnel does not rewrite the Host header ([remote-access](remote-access.md#why-the-host-header-must-be-rewritten)) |
| `sess: command not found` | `~/bin` in `PATH`, or call `<repo>/bin/sess` |
| Cyrillic labels show as `_` | `LANG=en_US.UTF-8` in the environment (the plist sets it) |
