#!/usr/bin/env bash
# setup.sh — first-time setup of the dispatcher board (idempotent: safe to run again).
#
#   scripts/setup.sh                  interactive setup: check deps, config files, login password,
#                                     sess CLI, Whisper model, optional launchd service
#   scripts/setup.sh --guide          first-run guide: what every component is for, how to install and
#                                     configure it (incl. Claude Code, tmux, ttyd, Whisper, Wispr Flow,
#                                     tunnels, subscriptions) and whether it is already in place. Changes nothing
#   scripts/setup.sh --check          only check dependencies and where config files are found; changes nothing
#   scripts/setup.sh --reset-password set a new login password (runs: python3 ui/server.py set-password)
#   scripts/setup.sh --logout-all     with --reset-password: new cookie secret, every logged-in device is logged out
#   scripts/setup.sh --login <name>   with --reset-password (or first setup): login name for the login form
#   scripts/setup.sh --launchd        install/refresh the launchd service without asking
#   scripts/setup.sh --no-launchd     never touch launchd
#   scripts/setup.sh --whisper-model  download the Whisper model (~1.6 GB) without asking
#   scripts/setup.sh --yes            answer "yes" to optional steps (the password is still typed by you)
#   scripts/setup.sh --no-pause       with --guide: do not wait for Enter between sections
#
# Every step is documented in docs/installation.md («What setup.sh does») and docs/first-run.md.
# Nothing is ever deleted. Existing files are kept; templates are copied only when the target is missing.
# There is no default password anywhere: the password is typed by you and stored only as a PBKDF2 hash.

set -u

REPO="$(cd "$(dirname "$0")/.." && pwd -P)"
BIN_DIR="$HOME/bin"                                         # the board calls ~/bin/sess (else <repo>/bin/sess)
WHISPER_MODEL="$HOME/.local/whisper-models/ggml-large-v3-turbo.bin"   # = WHISPER_MODEL in ui/server.py
WHISPER_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin"
LABEL="${DISPATCHER_LAUNCHD_LABEL:-local.dispatcher-board}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PLIST_TEMPLATE="$REPO/launchd/dispatcher-board.plist.example"
LOG_FILE="$HOME/Library/Logs/dispatcher-board.log"         # set in the plist template

MODE=setup; RESET_PW=0; LOGOUT_ALL=0; LOGIN=; LAUNCHD=ask; WMODEL=ask; YES=0; PAUSE=1
while [ $# -gt 0 ]; do
  case $1 in
    --guide) MODE=guide ;;
    --check) MODE=check ;;
    --reset-password) RESET_PW=1 ;;
    --logout-all) LOGOUT_ALL=1 ;;
    --login) [ $# -ge 2 ] || { echo "--login needs a name"; exit 2; }; LOGIN=$2; shift ;;
    --launchd) LAUNCHD=yes ;;
    --no-launchd) LAUNCHD=no ;;
    --whisper-model) WMODEL=yes ;;
    --yes|-y) YES=1 ;;
    --no-pause) PAUSE=0 ;;
    -h|--help) sed -n '2,21p' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (see --help)"; exit 2 ;;
  esac
  shift
done

if [ -t 1 ]; then B=$'\033[1m'; D=$'\033[2m'; G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; N=$'\033[0m'; else B=; D=; G=; Y=; R=; N=; fi
step() { printf '\n%s== %s%s\n' "$B" "$1" "$N"; }
ok()   { printf '  %s✓%s %s\n' "$G" "$N" "$1"; }
warn() { printf '  %s!%s %s\n' "$Y" "$N" "$1"; }
bad()  { printf '  %s✗%s %s\n' "$R" "$N" "$1"; }
skip() { printf '  - %s\n' "$1"; }
ask() {  # ask "question" → 0 for yes. --yes answers yes; no TTY answers no.
  [ "$YES" = 1 ] && return 0
  [ -t 0 ] || return 1
  local r; printf '  %s [y/N] ' "$1"; read -r r
  case $r in y|Y|yes|д|Д|да) return 0 ;; *) return 1 ;; esac
}
have() { command -v "$1" >/dev/null 2>&1; }
app()  { [ -d "/Applications/$1.app" ] || [ -d "$HOME/Applications/$1.app" ]; }

# ---------------------------------------------------------------------------------------------------
# Config locations come from bin/boardconfig.py — the same module the board uses — so setup.sh never
# disagrees with the board. Lookup order per file: env var → <repo>/config/ → ~/.config/sess/;
# a file that exists nowhere is created in the state dir. .env and ~/.config/sess/.env are honored.
# ---------------------------------------------------------------------------------------------------
load_paths() {
  [ -f "$REPO/bin/boardconfig.py" ] || { bad "bin/boardconfig.py not found — this checkout is too old for this setup.sh"; exit 1; }
  local out
  out=$(cd "$REPO" && python3 - <<'PY'
import os, sys
sys.path.insert(0, 'bin')
import boardconfig as c
print(c.CONFIG_DIR); print(c.STATE_DIR)
print(c.config_path('board-auth', 'BOARD_AUTH_FILE'))
print(c.config_path('subscriptions.json', 'DISPATCHER_SUBSCRIPTIONS'))
print(c.config_path('hosts'))
print(os.environ.get('DISPATCHER_PORT', '8765'))
print(c.CODE_DIR)
PY
) || { bad "could not read config paths from bin/boardconfig.py"; exit 1; }
  CONFIG_DIR=$(sed -n 1p <<<"$out"); STATE_DIR=$(sed -n 2p <<<"$out")
  AUTH_FILE=$(sed -n 3p <<<"$out");  SUBS_FILE=$(sed -n 4p <<<"$out")
  HOSTS_FILE=$(sed -n 5p <<<"$out"); PORT=$(sed -n 6p <<<"$out"); CODE_DIR=$(sed -n 7p <<<"$out")
  INITIAL_PW_FILE="$STATE_DIR/board-initial-password"
  PERSONAL_MD="$STATE_DIR/CLAUDE.personal.md"
}

# Global CLAUDE.md files of every Claude account agents run under: ~/.claude plus the CLAUDE_CONFIG_DIR of each
# Claude subscription of this Mac (a second account has its own global CLAUDE.md). One path per line.
claude_md_files() {
  (cd "$REPO" && python3 - <<'PY'
import json, os, sys
sys.path.insert(0, 'bin')
import boardconfig
out = [os.path.expanduser('~/.claude')]
try:  # read-only: subs.load() would create the file, the guide must not change anything
    with open(boardconfig.config_path('subscriptions.json', 'DISPATCHER_SUBSCRIPTIONS')) as f:
        for s in json.load(f):
            if not isinstance(s, dict) or s.get('host') or (s.get('tool') or 'claude') != 'claude':
                continue
            d = os.path.expanduser((s.get('env') or {}).get('CLAUDE_CONFIG_DIR') or '~/.claude')
            if d not in out:
                out.append(d)
except (OSError, ValueError, TypeError):
    pass
for d in out:
    print(os.path.join(d, 'CLAUDE.md'))
PY
)
}
RULE_TEMPLATE="$REPO/config/agents-CLAUDE.example.md"
has_rule() { [ -f "$1" ] && grep -q 'Итог:' "$1"; }

# ===================================================================================================
# --guide: first-run walkthrough. Read-only: explains and checks, never installs anything.
# ===================================================================================================
guide_section() {  # guide_section <n> <title>
  if [ "$PAUSE" = 1 ] && [ -t 0 ] && [ "${GUIDE_N:-0}" -gt 0 ]; then printf '\n  %s[Enter — next]%s ' "$D" "$N"; read -r _; fi
  GUIDE_N=$(( ${GUIDE_N:-0} + 1 ))
  printf '\n%s━━ %s. %s%s\n' "$B" "$1" "$2" "$N"
}
why() { printf '  %sWhy:%s %s\n' "$B" "$N" "$1"; }
how() { printf '  %sHow:%s %s\n' "$B" "$N" "$1"; }
more() { printf '       %s\n' "$1"; }
TODO_LIST=""
todo() { TODO_LIST="$TODO_LIST
  • $1"; }

run_guide() {
  load_paths
  printf '%sFirst run of the dispatcher board%s\n' "$B" "$N"
  echo "  A short tour of every component: what it is for, how to set it up, and whether it is in place."
  echo "  Nothing is installed or changed here. When you are ready, run: scripts/setup.sh"

  guide_section 1 "Homebrew — package manager"
  why "ttyd, tmux, whisper-cpp, ffmpeg and the tunnels are installed with it; the board expects /opt/homebrew/bin."
  how "/bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)\""
  if have brew; then ok "brew: $(command -v brew)"; else bad "Homebrew not installed"; todo "install Homebrew"; fi

  guide_section 2 "tmux — where every agent lives"
  why "each agent is a tmux session; it keeps running when you close the browser, the terminal or the board."
  how "brew install tmux. You rarely touch it directly: 'sess' and the board drive it."
  if have tmux; then ok "tmux $(tmux -V 2>/dev/null | cut -d' ' -f2)"; else bad "tmux not installed"; todo "brew install tmux"; fi

  guide_section 3 "Claude Code — the agent"
  why "the default agent in every session, and the voice dispatcher itself is a Claude Code session."
  how "install: curl -fsSL https://claude.ai/install.sh | bash   (or: npm i -g @anthropic-ai/claude-code)"
  more "log in once: run 'claude' in any folder, type /login, finish in the browser."
  more "a second account (e.g. work) is added later as a subscription with its own config folder (section 10)."
  if have claude; then ok "claude: $(command -v claude)"
    if [ -d "$HOME/.claude" ]; then ok "~/.claude exists (logged in at least once?)"; else warn "~/.claude not found — run claude and /login"; todo "claude → /login"; fi
  else bad "Claude Code not installed"; todo "install Claude Code and /login"; fi

  guide_section 4 "Python 3 and the board server"
  why "the board (ui/server.py) is a single Python process, standard library only — no pip install."
  how "brew install python (3.9+). Start: python3 ui/server.py → http://127.0.0.1:$PORT"
  more "autostart at login: scripts/setup.sh --launchd (launchd service from launchd/dispatcher-board.plist.example)."
  if have python3; then ok "python3 $(python3 -c 'import platform; print(platform.python_version())')"; else bad "python3 missing"; todo "brew install python"; fi
  if [ -f "$PLIST" ]; then ok "launchd service installed: $LABEL"; else skip "launchd service not installed (optional)"; fi
  if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:$PORT/"; then ok "board answers on http://127.0.0.1:$PORT"; else skip "board is not running right now"; fi

  guide_section 5 "sess — command line for agents"
  why "everything the board does is a 'sess' command: ls, new, read, send, key, run, restore, say. The voice dispatcher uses only it."
  how "scripts/setup.sh links ~/bin/sess → <repo>/bin/sess; ~/bin must be in PATH."
  if have sess; then ok "sess: $(command -v sess)"; else warn "sess not in PATH (the board still finds <repo>/bin/sess)"; todo "scripts/setup.sh (links ~/bin/sess)"; fi

  guide_section 6 "ttyd — the terminal inside the board"
  why "click a tile and the agent's real terminal opens in the browser (and on your phone). Without ttyd the board shows tiles but no terminal."
  how "brew install ttyd. The board starts it itself on 127.0.0.1:8767 and proxies it under /tty — you never open that port."
  if [ -x /opt/homebrew/bin/ttyd ]; then ok "ttyd at /opt/homebrew/bin/ttyd"
  elif have ttyd; then warn "ttyd at $(command -v ttyd), but the board looks in /opt/homebrew/bin"; todo "ttyd must be at /opt/homebrew/bin/ttyd"
  else bad "ttyd not installed"; todo "brew install ttyd"; fi

  guide_section 7 "whisper-server + ffmpeg — voice to text on the board"
  why "press Space on the board, speak a task, it is transcribed locally (nothing leaves your Mac) and sent to the selected agent."
  how "brew install whisper-cpp ffmpeg, then the model (~1.6 GB): scripts/setup.sh --whisper-model"
  more "the board starts whisper-server on 127.0.0.1:8766. Words it should know (project names) go into config/projects/<p>.json → \"terms\"."
  more "the browser asks for microphone access the first time."
  if [ -x /opt/homebrew/bin/whisper-server ]; then ok "whisper-server"; else bad "whisper-server not at /opt/homebrew/bin"; todo "brew install whisper-cpp"; fi
  if have ffmpeg; then ok "ffmpeg"; else bad "ffmpeg missing"; todo "brew install ffmpeg"; fi
  if [ -f "$WHISPER_MODEL" ]; then ok "model: $WHISPER_MODEL"; else bad "model missing"; todo "scripts/setup.sh --whisper-model"; fi

  guide_section 8 "Wispr Flow — dictation everywhere (for the voice dispatcher)"
  why "the board's microphone only dictates into tiles. To TALK to the voice dispatcher (a Claude Code session) or to any"
  more "terminal, you need system-wide dictation: hold a key, speak, the text is typed into the focused window."
  more "Wispr Flow does this well for mixed Russian/English and technical words. It is a third-party, paid app (free tier)."
  how "brew install --cask wispr-flow   (or download from https://wisprflow.ai)"
  more "1) open it, sign in; 2) allow Microphone and Accessibility in System Settings → Privacy & Security;"
  more "3) pick the dictation hotkey (default: hold Fn); 4) set languages (e.g. Russian + English);"
  more "5) add project names, 'tmux', 'Claude Code' to its Dictionary so they are spelled right."
  more "free alternative: macOS Dictation (System Settings → Keyboard → Dictation), weaker with terms."
  if app "Wispr Flow"; then ok "Wispr Flow installed"; else skip "Wispr Flow not installed (optional; needed only for voice control of the dispatcher)"; fi

  guide_section 9 "Voice output — the dispatcher speaks (sess say)"
  why "the dispatcher answers out loud, so you can listen instead of reading."
  how "works out of the box with the macOS voice Milena (System Settings → Accessibility → Spoken Content → Manage voices → Russian)."
  more "better voices: Piper in ~/.local/piper with voices in ~/.local/piper-voices (see docs/configuration.md). Mute/volume: speaker button on the board."
  if [ -x "$HOME/.local/piper/bin/piper" ]; then ok "Piper installed"; else skip "Piper not installed (Milena will be used)"; fi

  guide_section 10 "Subscriptions — which account or model an agent uses"
  why "pin each project to a backend: your Claude account, a work Claude account, Codex, Cursor agent, a local Ollama model or any command."
  how "on the board: subscription icon in a column header → «＋ Добавить новую подписку». The first terminal of a new account asks you to log in."
  more "file: subscriptions.json (template config/subscriptions.example.json — examples only, do not copy it as is)."
  more "API keys never go into subscriptions.json: put them in config/secrets/<id>.env. Default per folder: field \"folders\"."
  if [ -f "$SUBS_FILE" ]; then ok "subscriptions: $SUBS_FILE"; else skip "no subscriptions file yet — created automatically from the Claude folders found on disk"; fi
  for t in codex cursor-agent ollama; do have "$t" && ok "$t available"; done

  guide_section 11 "External access — phone and other networks (tunnel)"
  why "check on agents and answer them from your phone. The board listens only on 127.0.0.1; a tunnel gives it an HTTPS address."
  how "1) set a login password: scripts/setup.sh (or --reset-password);"
  more "2) start a tunnel that rewrites the Host header to localhost:$PORT:"
  more "     ngrok:       ngrok http --host-header=localhost:$PORT $PORT          (brew install --cask ngrok)"
  more "     Cloudflare:  cloudflared tunnel --url http://localhost:$PORT --http-host-header localhost:$PORT   (brew install cloudflared)"
  more "3) put the public domain into .env: BOARD_EXTERNAL_ORIGINS=<domain>; restart the board."
  more "Whoever logs in controls your Mac — use a long password. Details: docs/remote-access.md"
  if [ -f "$AUTH_FILE" ]; then ok "login configured: $AUTH_FILE"; else warn "no login yet"; todo "scripts/setup.sh (sets the login password)"; fi
  [ -f "$INITIAL_PW_FILE" ] && warn "a generated password is waiting in $INITIAL_PW_FILE — read it, change it (setup.sh --reset-password)"
  if have ngrok || have cloudflared; then ok "tunnel client: $(have ngrok && echo ngrok) $(have cloudflared && echo cloudflared)"; else skip "no tunnel client (optional)"; fi

  guide_section 12 "Voice dispatcher — personal context"
  why "the dispatcher (Claude Code in this repo, rules in CLAUDE.md) needs to know your name, projects and second Mac."
  how "cp config/CLAUDE.personal.example.md $PERSONAL_MD and edit it; CLAUDE.md includes it. setup.sh offers to create it."
  more "start the dispatcher: «Запустить диспетчера» on the board. Talk to it with Wispr Flow (section 8)."
  if [ -f "$PERSONAL_MD" ]; then ok "personal context: $PERSONAL_MD"; else skip "no personal context yet"; fi

  guide_section 12b "Summary line «Итог:» for agents"
  why "every tile shows the agent's line 'Итог: …' (≤200 chars), and the dispatcher retells agents by it. The dispatcher"
  more "has the rule in the repo's CLAUDE.md; agents work in other repos, so it must be in their GLOBAL CLAUDE.md —"
  more "for every Claude account (a second account has its own CLAUDE_CONFIG_DIR and its own CLAUDE.md)."
  how "scripts/setup.sh offers to append config/agents-CLAUDE.example.md to each of them; by hand:"
  more "cat config/agents-CLAUDE.example.md >> <config dir>/CLAUDE.md"
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    if has_rule "$f"; then ok "rule present: $f"; else warn "no «Итог:» rule: $f"; todo "add the «Итог:» rule to $f (scripts/setup.sh)"; fi
  done < <(claude_md_files)

  guide_section 13 "Second Mac (optional)"
  why "agents on another Mac appear on the same board as mac2:name."
  how "key-based ssh alias in ~/.ssh/config, then one alias per line in config/hosts (template config/hosts.example)."
  if [ -f "$HOSTS_FILE" ] && grep -qE '^[A-Za-z0-9_.-]+$' "$HOSTS_FILE"; then ok "hosts: $(grep -E '^[A-Za-z0-9_.-]+$' "$HOSTS_FILE" | tr '\n' ' ')"; else skip "no second Mac configured"; fi

  guide_section 14 "Projects folder"
  why "columns are folders in $CODE_DIR (DISPATCHER_CODE_DIR in .env); git worktrees myapp-xyz join the myapp column."
  how "keep repos in $CODE_DIR, or set DISPATCHER_CODE_DIR. Per-project color/subscription/voice terms: config/projects/<p>.json."
  if [ -d "$CODE_DIR" ]; then ok "$CODE_DIR exists"; else warn "$CODE_DIR does not exist"; todo "create $CODE_DIR or set DISPATCHER_CODE_DIR"; fi

  printf '\n%s━━ Summary%s\n' "$B" "$N"
  if [ -n "$TODO_LIST" ]; then echo "  Still to do:$TODO_LIST"; else ok "everything recommended is in place"; fi
  echo
  echo "  Next: scripts/setup.sh   ·   docs/first-run.md   ·   docs/installation.md"
}

# ===================================================================================================
# Dependency check (setup and --check)
# ===================================================================================================
check_deps() {
  step "1. Platform"
  if [ "$(uname -s)" = Darwin ]; then ok "macOS $(sw_vers -productVersion 2>/dev/null)"
  else warn "not macOS: the board uses launchd, osascript, 'say' and Homebrew paths; expect manual work"; fi

  step "2. Dependencies"
  MISSING_REQ=0
  need() {  # need <cmd> <required|recommended|optional> <what for> <install hint>
    if have "$1"; then ok "$1 — $(command -v "$1")"; return; fi
    case $2 in
      required)    bad "$1 is missing (required: $3). Install: $4"; MISSING_REQ=1 ;;
      recommended) warn "$1 is missing ($3). Install: $4" ;;
      optional)    skip "$1 not installed (optional: $3). Install: $4" ;;
    esac
  }
  need python3 required "board server, sess helpers" "brew install python"
  if have python3; then
    if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then ok "python3 $(python3 -c 'import platform; print(platform.python_version())') (stdlib only)"
    else bad "python3 is older than 3.9"; MISSING_REQ=1; fi
  fi
  need tmux     required    "every agent lives in a tmux session"             "brew install tmux"
  need zsh      required    "the sess CLI is a zsh script"                    "preinstalled on macOS"
  need claude   required    "Claude Code, the default agent"                  "curl -fsSL https://claude.ai/install.sh | bash"
  need curl     required    "voice transcription request"                     "preinstalled on macOS"
  need ttyd     recommended "terminal panel on the board"                     "brew install ttyd"
  need ffmpeg   recommended "voice input: converts browser audio"             "brew install ffmpeg"
  need whisper-server recommended "voice input: local speech-to-text"         "brew install whisper-cpp"
  need ngrok       optional "external access tunnel"                          "brew install --cask ngrok"
  need cloudflared optional "external access tunnel (Cloudflare)"             "brew install cloudflared"
  need codex       optional "Codex subscriptions"                             "brew install codex"
  need ollama      optional "local models as subscriptions"                   "brew install ollama"
  if have cursor-agent || have agent; then ok "cursor agent CLI"; else skip "cursor-agent not installed (optional: Cursor subscriptions). Install: curl https://cursor.com/install -fsS | bash"; fi
  if app "Wispr Flow"; then ok "Wispr Flow (system-wide dictation)"; else skip "Wispr Flow not installed (optional: talk to the voice dispatcher). Install: brew install --cask wispr-flow"; fi
  if [ -x "$HOME/.local/piper/bin/piper" ]; then ok "piper (neural voices for sess say)"; else skip "piper not installed (optional; sess say falls back to macOS voice Milena)"; fi
  for p in /opt/homebrew/bin/ttyd /opt/homebrew/bin/whisper-server; do  # fixed paths in ui/server.py
    if have "$(basename "$p")" && [ ! -x "$p" ]; then warn "$(basename "$p") is installed, but not at $p where the board expects it"; fi
  done
  if [ -f "$WHISPER_MODEL" ]; then ok "Whisper model: $WHISPER_MODEL"; else warn "Whisper model not found: $WHISPER_MODEL (voice input stays off)"; fi
}

show_config() {
  step "Config files (lookup: env var → $CONFIG_DIR → $STATE_DIR)"
  if [ -f "$AUTH_FILE" ]; then ok "board-auth: $AUTH_FILE ($(stat -f '%Lp' "$AUTH_FILE" 2>/dev/null))"; else warn "no board-auth (will be created at: $AUTH_FILE)"; fi
  [ -f "$INITIAL_PW_FILE" ] && warn "generated first password waiting: $INITIAL_PW_FILE — change it and the file is removed"
  if [ -f "$SUBS_FILE" ]; then ok "subscriptions: $SUBS_FILE"; else skip "no subscriptions file (created on first use from the Claude folders on disk)"; fi
  if [ -f "$HOSTS_FILE" ]; then ok "hosts: $HOSTS_FILE"; else skip "no hosts file (no second Mac)"; fi
  if [ -f "$REPO/.env" ]; then ok ".env: $REPO/.env"; else skip "no $REPO/.env (optional)"; fi
  [ -f "$STATE_DIR/.env" ] && ok "personal .env: $STATE_DIR/.env"
  if [ -f "$PERSONAL_MD" ]; then ok "dispatcher personal context: $PERSONAL_MD"; else skip "no $PERSONAL_MD (optional)"; fi
  if [ -L "$BIN_DIR/sess" ] || [ -x "$BIN_DIR/sess" ]; then ok "sess: $BIN_DIR/sess"; else skip "sess not linked in $BIN_DIR (the board falls back to $REPO/bin/sess)"; fi
  if [ -f "$PLIST" ]; then ok "launchd plist: $PLIST"; else skip "launchd service $LABEL not installed"; fi
}

# ===================================================================================================
case $MODE in
  guide) run_guide; exit 0 ;;
  check) check_deps; load_paths; show_config; exit 0 ;;
esac

check_deps
[ "$MISSING_REQ" = 1 ] && { bad "install the required tools above and run setup.sh again"; exit 1; }
load_paths

# ---------------------------------------------------------------------------------------------------
step "3. Config directories and templates"
# ---------------------------------------------------------------------------------------------------
mkdir -p "$STATE_DIR" && chmod 700 "$STATE_DIR" && ok "state dir: $STATE_DIR (0700, outside git)"
ok "repo config dir: $CONFIG_DIR (templates *.example in git; real files next to them are git-ignored)"
if [ -e "$REPO/.env" ]; then ok ".env exists, kept"
elif [ -f "$REPO/.env.example" ]; then cp "$REPO/.env.example" "$REPO/.env" && chmod 600 "$REPO/.env" && ok ".env created from .env.example (all settings commented out = defaults)"
else warn ".env.example not found; skipped"; fi
if git -C "$REPO" rev-parse >/dev/null 2>&1; then
  if git -C "$REPO" check-ignore -q .env; then ok ".env is git-ignored"; else warn ".env is NOT git-ignored — add it to .gitignore before committing"; fi
fi
# subscriptions.json is NOT copied from the template: the template holds demo entries (a work account,
# Codex, Ollama, a Cursor on a second Mac). bin/subs.py creates the real file from the Claude folders it finds.
skip "subscriptions: not copied from the demo template; created automatically on first use"
if [ -f "$PERSONAL_MD" ]; then ok "dispatcher personal context exists: $PERSONAL_MD"
elif [ -f "$CONFIG_DIR/CLAUDE.personal.example.md" ] && ask "Create the voice dispatcher's personal context $PERSONAL_MD from the template (edit it afterwards)?"; then
  cp "$CONFIG_DIR/CLAUDE.personal.example.md" "$PERSONAL_MD" && chmod 600 "$PERSONAL_MD" && ok "created: $PERSONAL_MD — put your name, projects and hosts there"
else skip "dispatcher personal context not created (optional, see docs/dispatcher.md)"; fi

# ---------------------------------------------------------------------------------------------------
step "3b. Summary line «Итог:» in the agents' global CLAUDE.md"
# ---------------------------------------------------------------------------------------------------
# Tiles show the agent's 'Итог: …' line. Agents read only their global CLAUDE.md (per Claude account), so the rule
# from config/agents-CLAUDE.example.md is appended there — only with your consent, never twice.
if [ ! -f "$RULE_TEMPLATE" ]; then warn "template $RULE_TEMPLATE not found; skipped"
else
  md_files=()   # read first: ask() below needs the terminal on stdin, not the list
  while IFS= read -r f; do [ -n "$f" ] && md_files+=("$f"); done < <(claude_md_files)
  for f in ${md_files[@]+"${md_files[@]}"}; do
    if has_rule "$f"; then ok "rule already present: $f"
    elif [ ! -d "$(dirname "$f")" ]; then skip "$(dirname "$f") does not exist (account not set up yet); skipped"
    elif ask "Append the «Итог:» rule to $f?"; then
      { [ -s "$f" ] && printf '\n'; cat "$RULE_TEMPLATE"; } >> "$f" && ok "appended to $f"
    else skip "not added to $f (later: cat config/agents-CLAUDE.example.md >> $f)"; fi
  done
fi

# ---------------------------------------------------------------------------------------------------
step "4. Login for external access (board-auth)"
# ---------------------------------------------------------------------------------------------------
# One mechanism for the password: ui/server.py set-password (min 10 chars, typed twice, PBKDF2 hash, 0600).
setpw_args=(set-password)
[ -n "$LOGIN" ] && setpw_args+=(--login "$LOGIN")
[ "$LOGOUT_ALL" = 1 ] && setpw_args+=(--logout-all)
if [ -f "$AUTH_FILE" ] && [ "$RESET_PW" = 0 ]; then
  chmod 600 "$AUTH_FILE"
  ok "login exists, kept: $AUTH_FILE (change: scripts/setup.sh --reset-password [--logout-all])"
  [ -f "$INITIAL_PW_FILE" ] && warn "the board generated a first password in $INITIAL_PW_FILE — change it: scripts/setup.sh --reset-password"
elif [ ! -t 0 ]; then
  warn "no terminal to type a password; the board will create the login on first start"
  warn "(BOARD_PASSWORD in .env, or a random one saved to $INITIAL_PW_FILE). Later: scripts/setup.sh --reset-password"
else
  echo "  Locally the board needs no login. Through a tunnel (phone) it asks for this login and password."
  # set-password ends with sys.exit(<message>), i.e. exit code 1 even on success — judge by the file instead
  before=$(cksum "$AUTH_FILE" 2>/dev/null)
  (cd "$REPO" && python3 ui/server.py "${setpw_args[@]}")
  if [ -f "$AUTH_FILE" ] && [ "$(cksum "$AUTH_FILE" 2>/dev/null)" != "$before" ]; then ok "login saved: $AUTH_FILE"
  else bad "password not set (run again: scripts/setup.sh --reset-password)"; fi
  if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then warn "restart the board to apply: launchctl kickstart -k gui/$(id -u)/$LABEL"; fi
fi

# ---------------------------------------------------------------------------------------------------
step "5. sess CLI"
# ---------------------------------------------------------------------------------------------------
mkdir -p "$BIN_DIR"
chmod +x "$REPO/bin/sess" "$REPO/bin/sess-restore" "$REPO/bin/sess-play" "$REPO/bin/attach" "$REPO/bin/subs.py" 2>/dev/null
dst="$BIN_DIR/sess"
if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$REPO/bin/sess" ]; then
  ok "$dst → repo (already linked)"
elif [ -e "$dst" ] || [ -L "$dst" ]; then
  warn "$dst already exists and points elsewhere; left as is (the board uses it; DISPATCHER_SESS overrides)"
else
  ln -s "$REPO/bin/sess" "$dst" && ok "linked $dst → $REPO/bin/sess"
fi
case ":$PATH:" in
  *":$BIN_DIR:"*) ok "$BIN_DIR is in PATH" ;;
  *) warn "$BIN_DIR is not in PATH; add to ~/.zshrc:  export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac

# ---------------------------------------------------------------------------------------------------
step "6. Whisper model (voice input, optional)"
# ---------------------------------------------------------------------------------------------------
if [ -f "$WHISPER_MODEL" ]; then ok "model present"
elif [ "$WMODEL" = yes ] || { [ "$WMODEL" = ask ] && ask "Download the Whisper model (~1.6 GB) to $WHISPER_MODEL?"; }; then
  mkdir -p "$(dirname "$WHISPER_MODEL")"
  if curl -L --fail -o "$WHISPER_MODEL.part" "$WHISPER_URL" && mv "$WHISPER_MODEL.part" "$WHISPER_MODEL"; then ok "downloaded"
  else rm -f "$WHISPER_MODEL.part"; warn "download failed; voice input stays off"; fi
else skip "skipped (voice input stays off until the model is in place)"; fi

# ---------------------------------------------------------------------------------------------------
step "7. launchd service (start the board at login, optional)"
# ---------------------------------------------------------------------------------------------------
# The plist is rendered from launchd/dispatcher-board.plist.example. No settings are copied into it:
# the board reads .env itself, and a variable in the plist would override .env.
running_elsewhere=$(launchctl list 2>/dev/null | awk '{print $3}' | grep -E 'dispatcher-board$' | grep -vx "$LABEL")
if [ "$LAUNCHD" = no ]; then skip "skipped (--no-launchd)"
elif [ ! -f "$PLIST_TEMPLATE" ]; then warn "template $PLIST_TEMPLATE not found; skipped"
elif [ -n "$running_elsewhere" ]; then
  warn "another board service is already loaded: $running_elsewhere — not installing a second one (same port)"
elif [ "$LAUNCHD" = yes ] || ask "Install launchd service $LABEL (board starts at login, restarts if it crashes)?"; then
  py=$(command -v python3)
  esc() { printf '%s' "$1" | sed -e 's/[&|\\]/\\&/g'; }
  mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG_FILE")"
  tmp=$(mktemp)
  sed -e "s|__LABEL__|$(esc "$LABEL")|g" -e "s|__REPO__|$(esc "$REPO")|g" \
      -e "s|__HOME__|$(esc "$HOME")|g" -e "s|__PYTHON__|$(esc "$py")|g" "$PLIST_TEMPLATE" > "$tmp"
  if grep -q '__[A-Z]*__' "$tmp"; then bad "unfilled placeholder in the template: $(grep -o '__[A-Z]*__' "$tmp" | sort -u | tr '\n' ' ')"; rm -f "$tmp"
  elif ! plutil -lint "$tmp" >/dev/null; then bad "rendered plist is invalid: $tmp"
  else
    if [ -f "$PLIST" ] && cmp -s "$tmp" "$PLIST"; then rm -f "$tmp"; ok "plist unchanged: $PLIST"
    else
      mv "$tmp" "$PLIST" && ok "plist written: $PLIST"
      launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null   # reload only OUR label, if it was loaded
    fi
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then ok "service already loaded"
    elif launchctl bootstrap "gui/$(id -u)" "$PLIST"; then ok "service started; log: $LOG_FILE"
    else bad "launchctl bootstrap failed (port $PORT busy? see $LOG_FILE)"; fi
  fi
else
  skip "skipped. Start manually:  python3 $REPO/ui/server.py"
fi

# ---------------------------------------------------------------------------------------------------
step "Done"
# ---------------------------------------------------------------------------------------------------
echo "  Board:   http://127.0.0.1:$PORT"
echo "  Agents:  sess new myapp $CODE_DIR/myapp \"Dev · first task\"   then   sess ls"
echo "  Guide:   scripts/setup.sh --guide   ·   docs: $REPO/docs/"
