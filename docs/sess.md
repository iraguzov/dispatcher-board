# `sess` CLI

`sess` is a zsh script (`bin/sess`) that manages agent sessions in tmux. The board and the voice dispatcher use
nothing else to talk to agents, so everything you see on the board can be scripted. `sess` without arguments
prints the help.

Session names come from `sess ls`. The session named `dispatcher` (the voice dispatcher itself) is hidden and
protected. Sessions on a second Mac are addressed as `host:name` (e.g. `mac2:myapp-2`) and support the same commands
except `restore` and `say`.

## Overview and reading

| Command | What it does |
|---|---|
| `sess ls` | all agents (this Mac and hosts from `config/hosts` or `~/.config/sess/hosts`): name, state, subscription, folder, label. Sessions without a recorded subscription show the folder default (`subs.py default`) |
| `sess status <name>` | only the state: `idle` free · `busy` working · `asks` waiting for an answer · `done` the `--cmd` program exited |
| `sess read <name> [N]` | last N non-empty lines of the screen (default 60) |
| `sess wait <name> [sec]` | wait until the agent is not busy, at most N seconds (default 120); prints the state, exit 1 on timeout |

## Talking to agents

| Command | What it does |
|---|---|
| `sess send <name> <text…>` | type the text and press Enter |
| `sess key <name> <key>` | send one key: `Enter`, `Escape`, `Up`, `Down`, `C-c`, `Tab` — for menus and interrupting |
| `sess run <name> <text…>` | send a task, wait until the agent starts and then finishes (up to 2 h), print the final state and the last 40 lines. Meant to run in the background |

`send` to a `busy` agent queues the text: Claude will read it after the current task.

## Creating and organizing

```
sess new <name> <folder> [--cmd '<command>'] [--sub <subscription>] [--parent <name>|-] [label…]
```

Creates a detached tmux session `<name>` in `<folder>` and starts the agent there:

- default: the subscription's command, normally `claude --dangerously-skip-permissions`;
- `--sub <id>` — start under a specific [subscription](subscriptions.md) (account/tool), with its env and its
  secrets from `config/secrets/<id>.env`. Without it the subscription is chosen by folder: the subscription whose
  `folders` match, otherwise the first one ([details](subscriptions.md#which-subscription-a-new-session-gets));
- `--cmd '<command>'` — run any program instead (tests, a dev server, a REPL). The pane stays after the program
  exits so you can read the output; the state becomes `done`. `--cmd` and `--sub` are mutually exclusive;
- `--parent <name>` — nest the tile under another session on the board; `-` — no parent. By default, a session
  created from inside another session's terminal becomes its child;
- `label…` — the rest of the arguments is the label, e.g. `"Dev · login screen"`.

For `host:name` the folder is on that Mac (`~` expands to its home).

| Command | What it does |
|---|---|
| `sess label <name> [label…]` | show the label; set it; `-` removes it. The label is cosmetic: the name stays the address |
| `sess parent <name> [parent\|-]` | show, set or remove the parent (tile tree on the board) |

## Restore after reboot

```
sess restore [--dry]
```

The board writes a snapshot of all sessions to `sessions.json` in the state dir (`~/.config/sess/` or
`$DISPATCHER_STATE_DIR`) every minute. `sess restore`
recreates every session from the snapshot that is not running: same name, folder, label, parent and
subscription, with `claude … --resume <conversation-id>`, so Claude continues the same conversation. If the
conversation id is unknown, Claude shows the list of conversations of that folder — pick one. Non-Claude
subscriptions are simply restarted. Existing sessions are never touched. `--dry` only prints the plan.
Only for this Mac.

## Voice

| Command | What it does |
|---|---|
| `sess say <text…>` | speak the text (Piper voice, fallback macOS Milena) on the Mac and on every device where «Слушать голос здесь» is on ([features](features.md#header)). Silent when muted on the board; volume from the board slider |
| `sess voice [dmitri\|ruslan\|milena]` | show or choose the voice (`dmitri`, `ruslan` — Piper; `milena` — macOS) |
| `sess demo` | play all voices |

## Related scripts

| Script | Purpose |
|---|---|
| `bin/sess-restore` | implementation of `sess restore` |
| `bin/subs.py` | subscriptions: `subs.py list`, `subs.py default <folder>`, `subs.py resolve <id\|-> <folder>` |
| `bin/boardconfig.py` | where config files are found; `python3 bin/boardconfig.py` prints it |
| `bin/attach` | attaches the board's terminal panel to a session (used by ttyd) |
| `bin/sess-play` | plays speech with live volume/mute (used by `sess say`) |
| `bin/work` | helper (uses the folder's default subscription) for the "one VS Code terminal tab = one tmux session" workflow: `work [name]`, `work ls`, `work name`, `work kill` |

## Examples

```sh
sess new api ~/Code/api "Dev · rate limiter"
sess run api "Add a rate limiter to POST /login, cover it with tests"   # in the background
sess ls
sess read api 30
sess key api Down && sess key api Enter        # choose option 2 in a menu
sess send api "yes, use a migration"
sess new api-tests ~/Code/api --cmd 'npm test -- --watch' "QA · watch"
sess new mac2:web '~/Code/web' --sub cursor-mac2 "Dev · landing"
```
