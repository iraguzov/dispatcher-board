# Architecture

## Components

| Component | File | Role |
|---|---|---|
| Board server | `ui/server.py` | HTTP server on `127.0.0.1:8765` (`ThreadingHTTPServer`, stdlib only). Serves the UI, JSON API, proxies the terminal, runs voice transcription, snapshots sessions. Starts `whisper-server` and `ttyd` as children and stops them on exit |
| Board UI | `ui/index.html`, `ui/editor.js`, `ui/ttyd-keys.js` | single-page UI polling `/api/sessions`; file editor; key bindings and mobile input injected into the ttyd page |
| PWA | `ui/manifest.webmanifest`, `ui/icon-*.png`, `scripts/make-icons.py` | install as an app (standalone, full screen with safe-area insets); served without login |
| Voice on devices | `bin/sess` (`publish`), `ui/server.py` (`/api/say/…`) | `sess say` writes each phrase as WAV and drops a copy into `<state>/say/`; devices with «Слушать голос здесь» long-poll `/api/say/next` and play it in `<audio>`; files older than 10 min are deleted |
| Phone access | `ui/lanproxy.py`, `ui/qr.py` | optional LAN forwarder `<LAN-IP>:<port>` → board (in-process, off after restart); offline QR code (SVG) of the address |
| File API | `ui/files.py` | list/search/read/write files inside allowed roots, hash-based conflict detection, reveal a file in the OS file manager |
| `sess` | `bin/sess` | zsh CLI over tmux (and over ssh for other Macs). The board calls it for `new`, `send`, `key`, `label`, … |
| Config | `bin/boardconfig.py` | loads `.env` files, resolves every config path (env → `config/` → `~/.config/sess/`), per-project settings, subscription secrets |
| Subscriptions | `bin/subs.py` | load/resolve `subscriptions.json` (+ `config/secrets/<id>.env`), default subscription per folder; used by `sess`, `sess restore` and the board |
| Restore | `bin/sess-restore` | recreate sessions from the snapshot with `claude --resume` |
| Attach | `bin/attach` | what ttyd runs: `tmux attach -t =<name>` (or via ssh for `host:name`) |
| Speech | `bin/sess-play` | plays `sess say` audio with live volume/mute |
| launchd | `launchd/dispatcher-board.plist.example`, rendered by `scripts/setup.sh` | autostart + restart |
| Setup | `scripts/setup.sh` | dependency check, first-run guide (`--guide`), config files, password, service |
| VS Code extension | `vscode-tmux-sessions/` | opens agent sessions as terminal tabs in their project window |

## Ports

| Port | Process | Exposed |
|---|---|---|
| 8765 (`DISPATCHER_PORT`) | board | `127.0.0.1`; via a tunnel if you start one |
| 8766 (`DISPATCHER_WHISPER_PORT`) | whisper-server | `127.0.0.1`, used by the board only |
| 8767 (`DISPATCHER_TTYD_PORT`) | ttyd | loopback interface only, reached through the board's `/tty` proxy |

## How a tile gets its state

1. `tmux list-sessions` (+ the same over ssh for each host in `hosts`).
2. For each session: tmux fields (`@label`, `@sub`, `@parent`, `@cmd`, folder, pane id) and the last 200 screen lines.
3. Claude sessions: the board maps the tmux pane to a live Claude process via `<config>/sessions/*.json` (config
   folders: `~/.claude` plus every `CLAUDE_CONFIG_DIR` of this Mac's Claude subscriptions), then reads
   the transcript (`<config>/projects/<folder>/<id>.jsonl`) incrementally for the last prompt, last answer, role and
   title. State: `busy` if the screen shows "esc to interrupt", `asks` for menus/confirmations, else `idle`.
4. Other tools (`@cmd`): screen changes within 3 s → `busy`, trailing yes/no question → `asks`, dead pane → `done`.
5. Every 60 s the list is written to `sessions.json` in the state dir (name, folder, label, parent, subscription, Claude
   config dir and conversation id) for `sess restore`.

tmux user options are the source of truth for metadata, so the CLI, the board and the VS Code extension always agree.

## Security model

- Bind address is `127.0.0.1`. Requests must come from loopback **and** carry a known `Host`
  (`127.0.0.1:<port>`, `localhost:<port>`, `терминальная.localhost:<port>`) — blocks DNS rebinding.
- A request is treated as external if it carries any tunnel header (`X-Forwarded-For`, `X-Forwarded-Host`,
  `Forwarded`, `X-Real-IP`, `CF-Connecting-IP`, `True-Client-IP`) or a `Host` that is not a board host. External
  requests need the `dsess` cookie (HMAC-SHA256 over `login:expiry` with the secret from `board-auth`, 30 days,
  `HttpOnly; Secure; SameSite=Lax`). The page, `/tty` and the file API additionally require a board `Host`, so tunnels
  must rewrite Host to `localhost:<port>`.
- No default password: `board-auth` is created by `ui/server.py set-password`, by the board on first start (asks in a
  terminal; `BOARD_PASSWORD`; or a generated password in `board-initial-password`, `0600`).
- File API: per-install token (`board-token` in the state dir) embedded in the page, `Sec-Fetch-Site: same-origin`,
  `Origin` must be the board or an allowed tunnel domain (`BOARD_EXTERNAL_ORIGINS`); paths are resolved with
  `realpath` and must stay inside `DISPATCHER_FS_ROOTS` (default: the projects folder).
- Keys sent from the board are limited to `Enter, Escape, Up, Down, C-c, Tab`; sessions named `dispatcher*` cannot be
  killed or written to from the board.

See [remote-access.md#security](remote-access.md#security) for the practical implications.
