# Subscriptions

A **subscription** is an agent backend: which command a new session starts and with which environment.
It can be a Claude account, Codex, Cursor agent, a local Ollama model or any command.

A subscription belongs to a **project (column)**, not to a single terminal: new sessions of the column use it.
Its icon is in the column header; `sess ls` has a subscription column.

## Managing on the board

Column header → subscription icon:

- **choose another subscription** — switches the whole project: all its sessions are closed and one clean terminal
  starts under the new subscription. Conversation history of the project's sessions is not carried over.
- **«＋ Добавить новую подписку»** — add one. First pick the **computer** (this Mac or a second Mac from
  `config/hosts`; the form checks which CLIs are installed there), then the type:

| Type | What is created | First login |
|---|---|---|
| **Claude account** | `claude --dangerously-skip-permissions` with its own `CLAUDE_CONFIG_DIR=~/.claude-<id>` | `/login` in the first terminal |
| **Codex** (OpenAI) | `codex` with its own `CODEX_HOME=~/.codex-<id>` | `codex login` in the first terminal |
| **Cursor agent** | `cursor-agent` (or `agent`) | in the first terminal |
| **Ollama — chat** | `ollama run <model>` (models from `ollama list`) | — |
| **Ollama — Claude Code on Ollama** | `claude` with `ANTHROPIC_BASE_URL=http://localhost:11434`, `ANTHROPIC_MODEL=<model>`, own config dir. For qwen models `--append-system-prompt /no_think` is added (otherwise the model "thinks" for minutes) | needs `ollama serve` running |
| **Custom command** | any command + `KEY=VALUE` env lines | — |

For a second Mac only **Cursor** and **custom command** are available; such subscriptions are bound to that host
and their sessions start there as `host:name`.

- **pencil** — change name, icon letter, color (type and command stay).
- **trash** — delete; allowed only if no project or session uses it. An empty config folder is removed, a
  non-empty one (logins, transcripts) is kept. The default `personal` subscription cannot be deleted.

## Which subscription a new session gets

1. `sess new … --sub <id>` or the subscription chosen in the dialog;
2. the column's subscription (pinned on the board, or `sub` in `config/projects/<project>.json`);
3. the first subscription of this Mac whose `folders` patterns match the session folder;
   without `folders`, the legacy rule applies: a Claude subscription `<id>` with `CLAUDE_CONFIG_DIR=~/.claude-<id>`
   is the default for `<code dir>/<id>*` folders;
4. otherwise the first subscription in the list (normally `personal`).

`python3 bin/subs.py default <folder>` prints the result of steps 3–4 for a folder.

## State detection

For Claude subscriptions the board reads Claude's transcript and screen. For everything else the state comes from
the screen: changing → busy, still → idle, a trailing `[y/N]`-style question → asks, program exited → done.
`sess restore` resumes conversations only for Claude subscriptions; others are restarted.

## `subscriptions.json`

Real file: `config/subscriptions.json` or `~/.config/sess/subscriptions.json` (or `$DISPATCHER_SUBSCRIPTIONS`), see
[configuration](configuration.md#lookup-order). **If it does not exist it is created automatically** with the
Claude accounts found on disk: `personal` (`~/.claude`) and `work` if `~/.claude-work` exists.

`config/subscriptions.example.json` is a reference with five demo entries (a work account, Codex, Ollama, a Cursor on
a second Mac `mac2`). Do not copy it as is — copy only the entries you need.

| Field | Meaning |
|---|---|
| `id` | short key used by `sess new --sub <id>` (stable, never changes) |
| `name` | human name shown on the board |
| `tool` | `claude` · `codex` · `cursor-agent` · `ollama` · `custom` |
| `command` | command started in the tmux pane |
| `env` | environment variables (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `ANTHROPIC_BASE_URL`, …); `~` is expanded. No secrets here |
| `folders` | optional glob patterns of folders for which this subscription is the default, e.g. `["~/Code/work*"]` |
| `color` | icon color: `red coral orange yellow lime green teal cyan blue indigo violet magenta pink brown slate gray` |
| `icon` | 1–2 characters on the icon |
| `host` | empty — this Mac; an ssh alias from `config/hosts` — sessions start on that Mac |

Example:

```json
[
 {"id": "personal", "name": "Personal", "tool": "claude",
  "command": "claude --dangerously-skip-permissions", "env": {}, "color": "slate", "icon": "P"},
 {"id": "work", "name": "Work", "tool": "claude",
  "command": "claude --dangerously-skip-permissions",
  "env": {"CLAUDE_CONFIG_DIR": "~/.claude-work"}, "folders": ["~/Code/work*"], "color": "cyan", "icon": "W"}
]
```

## Secrets: `config/secrets/<id>.env`

API keys and tokens never go into `subscriptions.json` (so the list can be shown or copied safely). Put them into
`config/secrets/<id>.env` (or `~/.config/sess/secrets/<id>.env`), named after the subscription id:

```
# config/secrets/work.env   (template: config/secrets/work.env.example)
ANTHROPIC_API_KEY=sk-ant-...
```

These variables are added to the subscription's `env` when a session starts (`sess new`, `sess restore`).
`subs.py list` never prints them.

## CLI

```sh
sess new api ~/Code/api --sub work "Dev · billing"
python3 bin/subs.py list                 # JSON, without secrets
python3 bin/subs.py default ~/Code/api   # default subscription id for a folder
python3 bin/subs.py resolve work ~/Code/api
```
