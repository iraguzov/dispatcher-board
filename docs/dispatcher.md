# Voice dispatcher

The dispatcher is an ordinary **Claude Code session named `dispatcher`** that runs in the repository folder and
follows the rules in [`CLAUDE.md`](../CLAUDE.md). You talk to it (system-wide dictation such as
[Wispr Flow](first-run.md#8-wispr-flow) or macOS Dictation); it does no coding itself — it reads the agents' screens,
summarizes them out loud and relays your answers, using only the `sess` CLI.

<!-- TODO(screenshot): docs/img/voice-wispr-flow.png. Снимает владелец на своём Mac, рисовать или имитировать
     интерфейс Wispr Flow нельзя:
     1. Поднять демо-доску без личных данных (только нейтральные проекты вроде myapp/shop) и открыть терминал
        диспетчера (кнопка «Запустить диспетчера» → терминал справа).
     2. Запустить Wispr Flow, поставить курсор в поле ввода Claude Code в терминале диспетчера.
     3. Зажать клавишу диктовки Wispr Flow и продиктовать нейтральную команду, например «что там у майапп два».
     4. Пока виден оверлей Wispr Flow (или сразу после вставки текста, до Enter) — снять окно:
        screencapture -o -w docs/img/voice-wispr-flow.png  (клик по окну браузера) или Cmd+Shift+4, затем пробел.
     5. Проверить кадр на личные данные, заменить эту заглушку картинкой с подписью. -->
> 📸 *Скриншот: голосовое управление диспетчером через Wispr Flow — будет добавлен.*

```
you (voice) ──► dispatcher (Claude Code in the repo: CLAUDE.md + your CLAUDE.personal.md)
                    │  sess ls / read / send / key / run (background) / say
                    ▼
               agent sessions in tmux  ──►  answers spoken back with `sess say`
```

## 1. Give it your personal context

`CLAUDE.md` in the repo is generic. Everything about **you** — your name, your projects, how session names are
pronounced, your second Mac — goes into a personal file outside git:

```sh
cp config/CLAUDE.personal.example.md ~/.config/sess/CLAUDE.personal.md
$EDITOR ~/.config/sess/CLAUDE.personal.md
```

(`scripts/setup.sh` offers to do the copy.) `CLAUDE.md` ends with the line `@~/.config/sess/CLAUDE.personal.md`,
so Claude Code loads it automatically. **This is the only location** — unlike the other config files, there is no
`config/CLAUDE.personal.md` variant, and `DISPATCHER_STATE_DIR` does not move it. A good personal file contains:

- how to address you;
- your projects and their session names, e.g. `myapp` — mobile app, worktrees `myapp-dev-T-NNN`;
- how to pronounce session names (`myapp-2` → «майапп два»);
- your second Mac alias (`mac2`) and how you refer to it by voice;
- which project uses which subscription;
- the name of the session that works on the board itself (see [below](#working-on-the-board-itself)).

Edit `CLAUDE.md` only to change the rules for everyone (commands, safety rules).

## 2. Start it

- Board: **«Запустить диспетчера»** in the header (visible when it is not running). It creates the tmux session
  `dispatcher` in `DISPATCHER_DIR` (default: the repo) and runs `claude`, resuming the last dispatcher conversation if
  the board remembered one (`dispatcher.json` in the state dir). If the name is taken, `dispatcher-2`, … is used.
- Manually: `tmux new -s dispatcher -c <repo> claude`.

The dispatcher runs **without** `--dangerously-skip-permissions`; `.claude/settings.json` pre-allows only `sess`,
`say` and read-only tmux commands. Its tile is not shown on the board, and `sess send` refuses to write to it — agents
cannot instruct the dispatcher.

## 3. Talk to it

Focus its terminal (board header button or `tmux attach -t dispatcher`), hold your dictation hotkey and speak.
Typical commands (Russian) and what it does:

| You say | It does |
|---|---|
| «обзор», «кто что делает», «кто ждёт» | `sess ls`, speaks only about agents that ask or finished |
| «что там у майапп два» | `sess read myapp-2`, short summary |
| «ответь ему: да, через миграцию» | `sess send` to the last discussed session (says address and text out loud first) |
| «первый вариант» | navigates the menu with `sess key` |
| «останови майапп» | `sess key myapp Escape` |
| «подними сессию api в папке api» | `sess new` + label (only on your explicit request) |
| «восстанови сессии» | `sess restore --dry`, reads the list, runs it after your "yes" |

Long tasks go through `sess run` in the background, so the dispatcher stays free for you. Answers are spoken with
`sess say` ([voice output](configuration.md#voice-output-sess-say)).

## Safety rules built into `CLAUDE.md`

- Before every `sess send` / `sess key` it speaks the address and the text.
- It never confirms questions about deleting data, deploys, prod, push/force/merge or payments unless it has read the
  agent's question to you in full and you confirmed exactly that.
- It does not send text to a `busy` agent without your explicit request.
- It does not run commands in other projects' folders itself.

## The summary line («Итог:»)

The board shows the line starting with `Итог:` (summary) on the tile, up to 200 characters, and the dispatcher reads
it first. The rule lives in two places:

- **the dispatcher** — already in the repo's `CLAUDE.md` (section «Строка „Итог:“»);
- **the agents** — must be added to the *global* `CLAUDE.md` of every Claude account the agents run under, because
  agents work in other repos and never see this one. The text is in
  [`config/agents-CLAUDE.example.md`](../config/agents-CLAUDE.example.md).

`scripts/setup.sh` offers to append it (skips files that already contain `Итог:`). By hand:

```sh
cat config/agents-CLAUDE.example.md >> ~/.claude/CLAUDE.md          # default account
cat config/agents-CLAUDE.example.md >> ~/.claude-work/CLAUDE.md     # every other Claude subscription (its CLAUDE_CONFIG_DIR)
python3 bin/subs.py list                                            # shows each subscription's CLAUDE_CONFIG_DIR
```

A second account has its own config folder (`CLAUDE_CONFIG_DIR`) and therefore its own global `CLAUDE.md` — add the
rule there too, otherwise sessions of that subscription show tiles without a summary. Without the rule the tile shows
the beginning of the last answer.

## Working on the board itself

The dispatcher never edits code — not even the board's. For changes to the board, `sess` or this repo:

1. Make a separate copy of the repo: `git worktree add ../dispatcher-dev -b my-change`.
2. Start an agent session there: `sess new dispatcher-dev ../dispatcher-dev "Dev · board"` (or ask the dispatcher by
   voice — it creates sessions only on your explicit request).
3. Optionally name that session in `~/.config/sess/CLAUDE.personal.md` («для работы над доской — сессия
   `dispatcher-dev`»), so the dispatcher sends board tasks there and asks you if it is busy.

That agent must follow [CONTRIBUTING.md](../CONTRIBUTING.md): restart the board only with `launchctl kickstart`, never
start a second copy, and isolate tmux in tests (`env -u TMUX tmux -S <socket>`), otherwise a test can kill your real
sessions.
