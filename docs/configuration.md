# Configuration

All config paths are resolved in one module, `bin/boardconfig.py`, used by the board, `subs.py` and
`sess-restore`. To see where every file is taken from on your machine:

```sh
python3 bin/boardconfig.py            # JSON: repo, config_dir, state_dir, board-auth, subscriptions, hosts, projects
python3 bin/boardconfig.py path hosts # one file
scripts/setup.sh --check              # the same, plus dependencies
```

## Lookup order

Every config file is looked up in this order; the first one that exists wins:

1. an explicit environment variable (where one exists, e.g. `BOARD_AUTH_FILE`, `DISPATCHER_SUBSCRIPTIONS`);
2. `<repo>/config/<file>` — or `$DISPATCHER_CONFIG_DIR/<file>`;
3. `~/.config/sess/<file>` — or `$DISPATCHER_STATE_DIR/<file>` (the older location, still supported).

If the file exists nowhere, a new one is created in the state dir (`~/.config/sess/`).
Directories with one file per item (`projects/`, `secrets/`) are read from both places; a file in `config/` overrides
the same name in `~/.config/sess/`.

**Templates** (`*.example*`) live in git. **Real files** sit next to them in `config/` (git-ignored, see `.gitignore`)
or in `~/.config/sess/`. Never commit real files.

## Where to keep your config — pick one

> **Default: nothing is created in `config/`.** When a file does not exist yet, the board and `subs.py` create it in
> `~/.config/sess/`: `board-auth` (first start or `set-password`) and `subscriptions.json` (first use). Look for them
> there, not in `config/`.

| Scenario | Put real files in | Why |
|---|---|---|
| **For yourself** — your own Mac, you may delete and re-clone the repo | `~/.config/sess/` (recommended) | survives re-cloning and switching worktrees; one config for every copy of the repo |
| **Downloaded the repo** — want everything self-contained next to the code | `config/`, next to the templates | easy to find; git-ignored. Lost if you delete the checkout |

Don't split one file between both places: a file in `config/` silently wins over the one in `~/.config/sess/`.
Exceptions with a single fixed location: `CLAUDE.personal.md` — only `~/.config/sess/` (see
[dispatcher](dispatcher.md)); state files (snapshot, order, colors, volume) — only the state dir.

### Copy commands

Pick the target once (`~/.config/sess` for "for yourself", `config` for "downloaded"), then copy only what you need:

```sh
D=~/.config/sess        # or: D=config
mkdir -p "$D/projects" "$D/secrets" && chmod 700 "$D" "$D/secrets"

cp .env.example .env                                                  # settings (always <repo>/.env; or ~/.config/sess/.env)
cp config/hosts.example "$D/hosts"                                    # second Mac: uncomment / add ssh aliases
cp config/projects/myapp.example.json "$D/projects/<project>.json"    # one file per column, name = project
cp config/secrets/work.env.example "$D/secrets/<id>.env"              # secrets of subscription <id>
chmod 600 "$D/secrets/"*.env
cp config/CLAUDE.personal.example.md ~/.config/sess/CLAUDE.personal.md # always here, whatever D is
```

Not copied from templates:

- `board-auth` — create it with `scripts/setup.sh` or `python3 ui/server.py set-password`; it lands in
  `~/.config/sess/`. To keep it in `config/`, move it afterwards: `mv ~/.config/sess/board-auth config/` (restart the
  board);
- `subscriptions.json` — created automatically from the Claude folders found on disk; edit it afterwards, or start from
  single entries of `config/subscriptions.example.json` (it contains demo entries — don't copy it whole). To keep it in
  `config/`, move the created file: `mv ~/.config/sess/subscriptions.json config/`.
- `config/agents-CLAUDE.example.md` — not a config file: the «Итог:» rule to append to your agents' global
  `CLAUDE.md` ([dispatcher](dispatcher.md#the-summary-line-итог)).

## Files

| Real file | Template | What it is |
|---|---|---|
| `<repo>/.env` | `.env.example` | board settings (ports, folders, tunnel domains, login), `KEY=VALUE` |
| `~/.config/sess/.env` | — | personal settings outside the repo; read after `<repo>/.env` |
| `config/board-auth` | `config/board-auth.example` | login, salt, password hash, cookie secret for external access. `0600`. Override: `BOARD_AUTH_FILE` |
| `config/subscriptions.json` | `config/subscriptions.example.json` | [subscriptions](subscriptions.md): Claude accounts, Codex, Cursor, Ollama, custom commands. No secrets. Override: `DISPATCHER_SUBSCRIPTIONS` |
| `config/secrets/<id>.env` | `config/secrets/work.env.example` | secrets of subscription `<id>` (API keys, tokens), `KEY=VALUE`, added to its env when a session starts |
| `config/projects/<project>.json` | `config/projects/myapp.example.json` | per-column settings, see below |
| `config/hosts` | `config/hosts.example` | second Macs: one ssh alias per line ([remote-access](remote-access.md#second-mac)) |
| `~/.config/sess/CLAUDE.personal.md` | `config/CLAUDE.personal.example.md` | personal context of the voice dispatcher, included from `CLAUDE.md` ([dispatcher](dispatcher.md)). **Only this location** |
| — | `config/agents-CLAUDE.example.md` | the «Итог:» rule for agents' global `CLAUDE.md` (not read by the board) |

(All `config/…` files except `CLAUDE.personal.md` may equally live in `~/.config/sess/…`; see the scenarios above.)

### `.env`

The board reads `.env` itself (through `bin/boardconfig.py`): first `<repo>/.env`, then `~/.config/sess/.env`.
A variable already set in the environment (shell, launchd plist) **wins over the file**, and between the two files the
first one that sets a key wins. Lines are `KEY=VALUE`; `#` comments, a leading `export ` and quotes around the value
are allowed. The file is parsed, never executed. Restart the board after editing it.

### Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `DISPATCHER_PORT` | `8765` | board port (always on `127.0.0.1`) |
| `DISPATCHER_LAN_PORT` | board port | port of the optional same-Wi-Fi access ([phone access](features.md#phone-access)) |
| `DISPATCHER_NAME` | `dispatcher` | tmux session name of the voice dispatcher (board, `sess`) |
| `DISPATCHER_WHISPER_PORT` | `8766` | internal whisper-server port |
| `DISPATCHER_TTYD_PORT` | `8767` | internal ttyd port (proxied under `/tty`, never exposed) |
| `DISPATCHER_CODE_DIR` | `~/Code` | projects root: columns, «+ проект», new sessions |
| `DISPATCHER_DIR` | the repo | folder where the voice dispatcher runs |
| `DISPATCHER_FS_ROOTS` | `DISPATCHER_CODE_DIR` | comma-separated roots the file editor may open; the first one is the projects folder. Don't add all of `$HOME` |
| `DISPATCHER_CONFIG_DIR` | `<repo>/config` | config directory (step 2 of the lookup) |
| `DISPATCHER_STATE_DIR` | `~/.config/sess` | state directory (step 3 of the lookup, and where new files go) |
| `DISPATCHER_SUBSCRIPTIONS` | — | explicit path to `subscriptions.json` |
| `DISPATCHER_SESS` | `~/bin/sess` | `sess` binary used by the board; if it does not exist, `<repo>/bin/sess` is used |
| `DISPATCHER_WHISPER_HINT` | built from `config/projects` | vocabulary hint for speech recognition |
| `BOARD_EXTERNAL_ORIGINS` | — | comma-separated public tunnel domains (`board.example.com` or full `https://…` origins) |
| `BOARD_LOGIN` | macOS user name | login for the external login form when the auth file is created |
| `BOARD_PASSWORD` | — | password used **once**, when the board creates the auth file on first start (≥ 10 characters). Delete the line afterwards |
| `BOARD_AUTH_FILE` | lookup | explicit path to `board-auth` |
| `SESS_VOICE` | — | `sess say`: voice for one call (`dmitri`, `ruslan`, `milena`) |
| `SESS_CLAUDE` | `claude` | `sess restore`: Claude binary (for tests) |

Used only by `scripts/setup.sh`: `DISPATCHER_LAUNCHD_LABEL` (default `local.dispatcher-board`).

### `board-auth`

`key = value` lines:

| Key | Meaning |
|---|---|
| `login` | login for the external login form |
| `salt` | random 16-byte hex salt |
| `hash` | `pbkdf2_hmac('sha256', password, salt, 200000)` in hex |
| `secret` | random 32-byte hex key signing login cookies (HMAC-SHA256); a new secret logs every device out |

You never edit it by hand. Ways it gets created or changed:

| How | What happens |
|---|---|
| `scripts/setup.sh` | if no auth file exists, runs `python3 ui/server.py set-password` — you type the password twice |
| first board start in a terminal | the board asks for a password (≥ 10 characters, twice) |
| first board start under launchd | `BOARD_PASSWORD` from `.env` if set; otherwise a random password is generated and written to `~/.config/sess/board-initial-password` (`0600`); the log shows only that path |
| `scripts/setup.sh --reset-password` or `python3 ui/server.py set-password` | new password; asks whether to log out every device |
| `… --logout-all` | new password **and** new `secret`: all logged-in phones/browsers are logged out |
| `… --login <name>` | change the login (always creates a new secret) |

After a successful `set-password` the `board-initial-password` file is removed. Restart the board after any change.
Cookies live 30 days.

> **Password leaked? Use `--logout-all`.** A plain password change keeps the cookie secret, so devices that are
> already logged in stay logged in.

### `config/projects/<project>.json`

Optional settings for one column; the file name is the project (column) name. All fields are optional:

```json
{
 "color": "coral",
 "folder": "myapp_repo",
 "sub": "work",
 "terms": ["MyApp", "TestFlight"]
}
```

| Field | Meaning |
|---|---|
| `color` | default column color (`red coral orange yellow lime green teal cyan blue indigo violet magenta pink brown slate gray`); a color picked on the board overrides it |
| `folder` | folder name in `DISPATCHER_CODE_DIR` when it differs from the project name |
| `sub` | default [subscription](subscriptions.md) of the column |
| `terms` | words for speech recognition (product names, jargon) |

Recognition hint = project names + their `terms` + a few generic terms, unless `DISPATCHER_WHISPER_HINT` is set.

### State (not config)

Always in the state dir (`~/.config/sess/` or `$DISPATCHER_STATE_DIR`), managed by the board:
`sessions.json` (snapshot for `sess restore`, every minute), `dispatcher.json`, `projects.json` (columns pinned with
«+ проект»), `colors.json`, `order.json`, `board-token` (file-editor API token, `0600`), `voice`, `volume`, `muted`,
`board-initial-password` (only until you change the password), `vscode-windows/`.

## Turning features on and off

| Feature | On | Off |
|---|---|---|
| **Board autostart** | `scripts/setup.sh --launchd` | `launchctl bootout gui/$(id -u)/local.dispatcher-board` and delete the plist |
| **Terminal panel** | `ttyd` at `/opt/homebrew/bin/ttyd`; the board starts it | without ttyd the board works, the panel shows an error |
| **Voice input** (dictation on the board) | `ffmpeg` + `whisper-server` at `/opt/homebrew/bin` + model `~/.local/whisper-models/ggml-large-v3-turbo.bin` | remove the model or whisper-cpp |
| **Voice output** (`sess say`) | speaker button in the board header, volume slider under it | speaker button (creates `muted` in the state dir) |
| **External access** | start a tunnel ([remote-access](remote-access.md)) | stop the tunnel |
| **Second Mac** | add its ssh alias to `config/hosts` | remove the line |
| **Extra subscriptions** | column header → subscription icon → «＋ Добавить новую подписку» | same menu → delete (only when unused) |
| **Voice dispatcher** | «Запустить диспетчера» ([dispatcher](dispatcher.md)) | close the `dispatcher` tmux session |
| **File editor roots** | `DISPATCHER_FS_ROOTS` in `.env` | default: only the projects folder |
| **VS Code tabs** | install the extension (below) | uninstall it |

### Voice output (`sess say`)

`sess say` speaks with a local [Piper](https://github.com/rhasspy/piper) voice if installed, otherwise with the
macOS system voice **Milena**.

- Piper: a venv at `~/.local/piper` (binary `~/.local/piper/bin/piper`), voices
  `~/.local/piper-voices/ru_RU-dmitri-medium.onnx` and `ru_RU-ruslan-medium.onnx`.
- Milena: System Settings → Accessibility → Spoken Content → System voice → Manage voices → Russian → Milena.
- `sess voice dmitri|ruslan|milena` chooses the voice; `sess demo` plays all.

### VS Code extension

`vscode-tmux-sessions/` opens each agent's tmux session as a terminal tab in the VS Code window of its project and
adds the command "tmux: Открыть сессию агента":

```sh
cd vscode-tmux-sessions && npx @vscode/vsce package && code --install-extension tmux-sessions-*.vsix
```

## Fixed paths

Still hard-coded in the code:

| What | Where | Value |
|---|---|---|
| ttyd | `ui/server.py` `TTYD` | `/opt/homebrew/bin/ttyd` |
| whisper-server | `ui/server.py` `WHISPER_SERVER` | `/opt/homebrew/bin/whisper-server` |
| Whisper model | `ui/server.py` `WHISPER_MODEL` | `~/.local/whisper-models/ggml-large-v3-turbo.bin` |
| Pasted files | `ui/server.py` `PASTE_DIR` | `~/.cache/dispatcher/paste` (kept 7 days); `/tmp/dispatcher-paste` on a second Mac |
| Piper | `bin/sess` | `~/.local/piper`, `~/.local/piper-voices` |
| tmux in the VS Code extension | `vscode-tmux-sessions/extension.js` | `/opt/homebrew/bin/tmux` |

Configurable now (were hard-coded before): projects root → `DISPATCHER_CODE_DIR`; `sess` → `DISPATCHER_SESS` with
fallback to `<repo>/bin/sess`; dispatcher folder → `DISPATCHER_DIR` (default: the repo); Claude config folders are
derived from subscriptions (`~/.claude` + every `CLAUDE_CONFIG_DIR` of this Mac's Claude subscriptions); default
subscription per folder → the subscription field `folders`; recognition vocabulary → `config/projects/*.json` or
`DISPATCHER_WHISPER_HINT`; file editor roots → `DISPATCHER_FS_ROOTS`.
