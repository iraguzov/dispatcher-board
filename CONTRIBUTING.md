# Contributing

Rules for anyone — human or agent — who changes the board (`ui/`), `sess` (`bin/`) or this repository.
The voice dispatcher hands board work to a separate agent session; that agent must follow this file too.

## Work in your own copy

Never edit the checkout the running board serves from. Make a git worktree and work there:

```sh
git worktree add ../dispatcher-dev -b my-change
sess new dispatcher-dev ../dispatcher-dev "Dev · board"     # optional: an agent session for it
```

The live board keeps running from the main checkout until you merge and restart it.

## Restarting the board: only through launchd

If the board runs as a launchd service (installed by `scripts/setup.sh --launchd`), restart it **only** with:

```sh
launchctl kickstart -k gui/$(id -u)/local.dispatcher-board     # or your DISPATCHER_LAUNCHD_LABEL
```

Do **not** start a second copy with `python3 ui/server.py` / `nohup …` next to the service: the second copy finds the
port busy and exits — it is not a restart, and the old code keeps running. Stop the service first
(`launchctl bootout gui/$(id -u)/<label>`) if you really need to run the board by hand.

Docs-only changes need no restart.

## Tests must never touch the user's tmux — critical

Agents run **inside tmux**, so their environment has `TMUX` set, and `TMUX` takes precedence over `TMUX_TMPDIR`.
A test that runs `TMUX_TMPDIR=/tmp/x tmux kill-server` from an agent session kills the **real** tmux server with all of
the user's sessions and running agents.

Always:

- run tmux in tests as `env -u TMUX tmux -S <socket> …` with an explicit, **short** socket path (tmux rejects long
  paths, e.g. deep temp folders): `S=/tmp/dt-$$; env -u TMUX tmux -S $S new -d -s t1 …`;
- use `kill-server` only together with an explicit `-S <socket>`;
- before asserting anything, check that the test sessions did **not** appear in the plain `tmux list-sessions`;
- clean up with `env -u TMUX tmux -S $S kill-server; rm -f $S`.

## Running a test copy of the board

A second board must not share anything with the real one:

```sh
env -u TMUX TMUX_TMPDIR=/tmp/dtb \
  DISPATCHER_PORT=18765 DISPATCHER_WHISPER_PORT=18766 DISPATCHER_TTYD_PORT=18767 \
  DISPATCHER_STATE_DIR=/tmp/dtb-state \
  python3 ui/server.py
```

- different ports — otherwise it exits ("порт занят") or collides with the real ttyd/whisper;
- its own `DISPATCHER_STATE_DIR` — otherwise it overwrites the real session snapshot (`sessions.json`) used by
  `sess restore`, the tile order and colors;
- `env -u TMUX` + its own `TMUX_TMPDIR` — otherwise it shows (and can act on) the real sessions.

## Checks before committing

```sh
python3 -m py_compile ui/server.py ui/files.py bin/boardconfig.py bin/subs.py bin/sess-restore
zsh -n bin/sess
bash -n scripts/setup.sh
git status --porcelain          # no real config: .env, config/board-auth, subscriptions.json, secrets, hosts …
```

Never commit real config or secrets — only `*.example*` templates (see `.gitignore` and `config/README.md`).
Personal names, hosts and project names belong in `~/.config/sess/CLAUDE.personal.md`, not in the repo.

## Style

- The UI and the dispatcher speak Russian; code comments are mostly Russian too. Keep it consistent within a file.
- The board server uses the Python standard library only — no new dependencies.
- Paths come from `bin/boardconfig.py` / environment variables, not hard-coded user paths.
