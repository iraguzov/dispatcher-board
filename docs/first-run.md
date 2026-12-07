# First run

```sh
scripts/setup.sh --guide
```

The guide walks through every component of the board — **what it is for, how to install and configure it, and
whether it is already in place on your Mac** (✓ in place · ! needs attention · ✗ missing · – optional, skipped).
It changes nothing; at the end it lists what is still to do. Press Enter between sections (or `--no-pause`).
When you are ready, `scripts/setup.sh` does the actual setup ([installation](installation.md)).

This page is the same guide in text form.

## 1. Homebrew

**Why:** ttyd, tmux, whisper-cpp, ffmpeg and the tunnels are installed with it; the board expects `/opt/homebrew/bin`.
**How:** follow <https://brew.sh>.

## 2. tmux

**Why:** every agent is a tmux session. It keeps running when you close the browser, the terminal or the board.
**How:** `brew install tmux`. You rarely touch it directly — `sess` and the board drive it.

## 3. Claude Code

**Why:** the default agent in every session; the voice dispatcher is also a Claude Code session.
**How:**

1. Install: `curl -fsSL https://claude.ai/install.sh | bash` (or `npm i -g @anthropic-ai/claude-code`).
2. Log in once: run `claude` in any folder, type `/login`, finish in the browser.
3. A second account (e.g. work) is added later as a [subscription](subscriptions.md) with its own config folder;
   its first terminal asks you to `/login` again.

## 4. Python and the board server

**Why:** the board (`ui/server.py`) is one Python process, standard library only — no `pip install`.
**How:** `brew install python` (3.9+). Start with `python3 ui/server.py` and open <http://127.0.0.1:8765>.
For autostart at login: `scripts/setup.sh --launchd`.

## 5. `sess`

**Why:** everything the board does is a `sess` command (`ls`, `new`, `read`, `send`, `key`, `run`, `restore`, `say`);
the voice dispatcher uses nothing else. See [sess.md](sess.md).
**How:** `scripts/setup.sh` links `~/bin/sess` → `<repo>/bin/sess`; put `~/bin` into `PATH`. (The board finds
`<repo>/bin/sess` even without the link.)

## 6. ttyd — terminal in the browser

**Why:** click a tile and the agent's real terminal opens in the browser — and on your phone. Without ttyd you see the
tiles but cannot type into terminals from the board.
**How:** `brew install ttyd`. The board starts it on `127.0.0.1:8767` and proxies it under `/tty`; you never open that
port yourself.

## 7. whisper-server + ffmpeg — voice to text on the board

**Why:** press Space on the board, speak a task, it is transcribed **locally** (nothing leaves your Mac) and sent to
the selected agent.
**How:**

1. `brew install whisper-cpp ffmpeg`
2. Model (~1.6 GB): `scripts/setup.sh --whisper-model`
3. The browser asks for microphone access the first time.
4. Optional: put project names and jargon into `config/projects/<project>.json` → `"terms"` so they are recognized.

## 8. Wispr Flow

**Why:** the board's microphone only dictates into tiles. To **talk to the voice dispatcher** (a Claude Code session
in a terminal) — or to any app — you need system-wide dictation: hold a key, speak, and the text is typed into the
focused window. [Wispr Flow](https://wisprflow.ai) handles mixed Russian/English and technical words well. It is a
third-party app with a free tier and paid plans; it is optional.

**How:**

1. `brew install --cask wispr-flow` (or download from the website), open it and sign in.
2. Allow **Microphone** and **Accessibility** in System Settings → Privacy & Security (it types into other apps).
3. Choose the dictation hotkey (default: hold **Fn**).
4. Set your languages (e.g. Russian + English).
5. Add project names, `tmux`, `Claude Code` and other terms to its **Dictionary**.
6. Click into the dispatcher's terminal, hold the hotkey and speak.

Free alternative: macOS Dictation (System Settings → Keyboard → Dictation) — works, but is weaker with technical terms.

## 9. Voice output

**Why:** the dispatcher answers out loud (`sess say`), so you can listen instead of reading.
**How:** works out of the box with the macOS voice **Milena** (System Settings → Accessibility → Spoken Content →
Manage voices → Russian). Better voices: Piper (see [configuration](configuration.md#voice-output-sess-say)).
Mute and volume: the speaker button on the board.

## 10. Subscriptions

**Why:** pin each project to a backend — your Claude account, a work account, Codex, Cursor agent, a local Ollama
model or any command.
**How:** on the board, subscription icon in a column header → «＋ Добавить новую подписку». The first terminal of a new
account asks you to log in. The file `subscriptions.json` is created automatically; `config/subscriptions.example.json`
holds examples only. API keys go into `config/secrets/<id>.env`, never into `subscriptions.json`. Details:
[subscriptions.md](subscriptions.md).

## 11. External access (tunnel)

**Why:** check on agents and answer them from your phone or another network. The board listens only on `127.0.0.1`;
a tunnel gives it a public HTTPS address.
**How:**

1. Set a login password: `scripts/setup.sh` (or `--reset-password`).
2. Start a tunnel that rewrites the Host header:
   - ngrok (`brew install --cask ngrok`): `ngrok http --host-header=localhost:8765 8765`
   - Cloudflare (`brew install cloudflared`): `cloudflared tunnel --url http://localhost:8765 --http-host-header localhost:8765`
3. Put the public domain into `.env`: `BOARD_EXTERNAL_ORIGINS=<domain>`, restart the board.

Whoever logs in controls your Mac — use a long password. Details: [remote-access.md](remote-access.md).

## 12. Voice dispatcher — personal context

**Why:** the dispatcher needs your name, projects and second Mac to understand you.
**How:** `cp config/CLAUDE.personal.example.md ~/.config/sess/CLAUDE.personal.md` and edit it (`setup.sh` offers the
copy). Start the dispatcher with «Запустить диспетчера». Details: [dispatcher.md](dispatcher.md).

## 12b. Summary line «Итог:» for agents

**Why:** every tile shows the agent's line `Итог: …` (≤ 200 characters), and the dispatcher retells agents by it.
The dispatcher has the rule in the repo's `CLAUDE.md`; agents work in other repos, so the rule must be in their
**global** `CLAUDE.md` — for **every** Claude account (a second account has its own `CLAUDE_CONFIG_DIR` and its own
`CLAUDE.md`).
**How:** `scripts/setup.sh` offers to append [`config/agents-CLAUDE.example.md`](../config/agents-CLAUDE.example.md)
to each of them; the guide shows which ones still lack it. By hand:
`cat config/agents-CLAUDE.example.md >> ~/.claude/CLAUDE.md` (and the same for `~/.claude-<id>/CLAUDE.md`).

## 13. Second Mac (optional)

**Why:** agents on another Mac appear on the same board as `mac2:name`.
**How:** key-based ssh alias in `~/.ssh/config`, then the alias in `config/hosts`.
See [remote-access.md#second-mac](remote-access.md#second-mac).

## 14. Projects folder

**Why:** columns are folders in `~/Code` (`DISPATCHER_CODE_DIR`); git worktrees `myapp-xyz` join the `myapp` column.
**How:** keep repos in `~/Code` or set `DISPATCHER_CODE_DIR` in `.env`. Per-project color, subscription and voice terms:
`config/projects/<project>.json`.
