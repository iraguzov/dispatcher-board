# Board features

The board lives at <http://127.0.0.1:8765>. The **ⓘ** button in the header shows a built-in cheat sheet.
UI texts are in Russian; the Russian labels are given in «quotes» below.

## Columns = projects

- A column is a project: sessions are grouped by the folder they run in (inside `DISPATCHER_CODE_DIR`, default
  `~/Code`). `~/Code/myapp` and git worktrees such as `~/Code/myapp-dev-T-123` (when `~/Code/myapp` exists) all land
  in the **myapp** column. A folder with a different name can be mapped to a project with `folder` in
  `config/projects/<project>.json`. Sessions started in `~` go to
  «Без проекта». Sessions of a second Mac form their own columns `project · host`.
- **«+ проект»** (right of the columns) pins a project: pick an existing folder in `~/Code` or type a name to create a
  new empty folder `~/Code/<name>`. You can choose the column's subscription right there. Pinned columns stay visible
  even without sessions.
- In a column header:
  - **subscription icon** — which account/tool new sessions of this project use; click to switch
    (see [subscriptions](subscriptions.md)). Switching **closes all sessions of the project** and starts one clean
    terminal under the new subscription — conversations are not carried over.
  - **color dot** — 16 column colors (default from `color` in `config/projects/<project>.json`);
  - **«+»** — new session in this project (name `project`, `project-2`, …);
  - **×** on an empty pinned column — remove it from the board (the folder is not touched).

## Tiles = sessions

Each tmux session (except `dispatcher*`) is a tile showing:

- **name** and **label** «Role · task» (e.g. «Dev · login screen»). Without a label the board builds one from the
  role slash command (`/pm`, `/dev`, `/qa`, `/content`) and Claude's title. Rename with the pencil or `sess label`.
- **state**: «свободен» *idle*, «работает» *busy*, «спросил» *asks* (waiting for your answer: a menu, a yes/no,
  a permission prompt), «закончил» *done* (a `--cmd` program exited).
  Claude sessions are read from Claude's transcript and screen; other tools only from the screen.
- **last prompt** and **last answer** — if the answer contains a line `Итог: …` (summary), that line is shown.
  Tip: ask your agents to start every answer with `Итог:` — see [dispatcher.md](dispatcher.md#the-summary-line).
- **unread dot** (orange) — the agent answered since you last opened the tile. Click it to toggle read/unread.
- **×** — close the session (kills the tmux session; confirmation asked).

**Drag & drop** tiles to reorder them in a column, drop onto another tile to **nest** it (parent/child tree; agents
started from another agent's terminal are nested automatically), or drag out to un-nest.

## Terminal panel

Click a tile — its real terminal opens on the right (tmux attached through ttyd). You can type, answer menus,
scroll, interrupt.

- Collapse/expand the panel (**▸** or Space+Tab), resize it by dragging the edge, full screen button.
- **Paste or drag images and files** into the terminal: they are saved to `~/.cache/dispatcher/paste` and their
  path is typed into the prompt, so Claude attaches them. For a second-Mac session the file is copied there over SSH
  (≤ 12 MB).
- Keys: Shift+Enter — new line in Claude Code; Cmd+←/→ — line start/end; Cmd+⌫ — delete to line start;
  Alt+←/→ — word jump; Alt+⌫ — delete word; Cmd+V / Ctrl+V — paste image or file.

## File editor

**«Файлы»** in the panel header opens the project's files above the terminal.

- File tree with search, tabs (Option+[ / Option+] to switch, Option+W to close), Monaco editor, Cmd+S to save.
- Markdown: «Редактирование» / «Просмотр» / «Рядом» (edit, preview, side by side).
- Conflict detection: if an agent changed the file while you were editing, you get a diff instead of an overwrite.
- **Cmd+click a file path** in terminal output to open it in the editor.
- Access is limited to the roots in `DISPATCHER_FS_ROOTS` (default: only the projects folder); files over 2 MB
  open read-only.

<p align="center">
  <img src="img/markdown-preview.png" alt="Built-in file editor: a Markdown file from a demo project shown as a rendered preview with headings, a numbered list and a table">
  <br><em>Markdown files open in a readable rendered preview in the board's built-in file editor.</em>
</p>

## Reveal a file in the file manager

File paths in the board's output are clickable — absolute (`/…`, `~/…`) and relative ones (`ui/server.py`,
`README.md`, `src/app.ts:12`), resolved like editor links: from the session folder, then the git root, then by file
name inside the project.

| Where | Shortcut | Result |
|---|---|---|
| Tile text (last prompt, agent's answer) | **Cmd+click** (Ctrl+click on Windows/Linux) | file shown in the file manager |
| Terminal panel | **Cmd+Shift+click** (Ctrl+Shift+click) | file shown in the file manager |
| Terminal panel | Cmd+click | file opened in the board's editor (unchanged) |

Hold the modifier to see paths underlined — only those the board found as files. If a name matches several files, the board asks which one.

The file manager is chosen by the server's OS: macOS — `open -R` (Finder, file selected); Windows —
`explorer /select,`; Linux — the freedesktop `FileManager1.ShowItems` D-Bus call (GNOME, KDE, Xfce, Cinnamon), then
`nautilus`/`dolphin`/`caja --select`, `nemo`, `thunar`, and finally `xdg-open` on the folder.

Security: the request goes through the same checks as the file editor (board token, same origin, board `Host`), the
path is normalized with `realpath` and must stay inside `DISPATCHER_FS_ROOTS` (`..` and symlinks leading outside are
refused), the command is started without a shell. Requests through a tunnel are refused — the window would open on
the Mac, not on your phone. Sessions on a second Mac are not supported.

## Voice input

- **Space** (with a tile selected) opens the recorder; Space stops, Shift+Space records more, Enter sends,
  Shift+Enter adds a new line, Esc cancels. The microphone button in the panel header does the same.
- Speech is transcribed locally by whisper.cpp (Russian), the text can be edited before sending. Project names and
  `terms` from `config/projects/*.json` are passed as a vocabulary hint.
- This dictates into tiles only. To talk to the voice dispatcher or any terminal, use system-wide dictation such as
  Wispr Flow ([first run](first-run.md#8-wispr-flow)).
- Requires ffmpeg, whisper-server and the model — see [configuration](configuration.md#turning-features-on-and-off).
- Browsers allow the microphone only on a secure origin (HTTPS or `localhost`). On a phone, voice input works through
  an HTTPS tunnel ([remote-access.md](remote-access.md)), not over plain `http://<LAN-IP>` from
  [phone access](#phone-access) — the board says so instead of recording.

## Header

- **«Запустить диспетчера»** — appears when the voice dispatcher is not running; starts it and resumes its last
  conversation ([dispatcher.md](dispatcher.md)).
- **«Восстановить сессии»** — appears after a reboot when sessions from the snapshot are missing; brings them back
  (same as `sess restore`).
- **Speaker** — mute/unmute the dispatcher's voice (`sess say`); hover for the volume slider. Applies immediately,
  even to a phrase being spoken.
- **ⓘ** — cheat sheet; **full-screen** button.
- **Headphones** — «Слушать голос здесь»: play the dispatcher's voice ([`sess say`](sess.md)) on *this* device, e.g.
  your phone. Off by default on every device; the first tap turns it on and is also the user gesture the browser
  needs before it allows sound. After a page reload the button blinks until you tap anywhere. Works over plain
  `http` on the LAN too (no HTTPS needed). The Mac keeps playing as before; the board's mute and volume apply here
  too (iOS ignores page volume — use the phone's buttons).
- **Phone icon** — [phone access](#phone-access): local Wi-Fi access with a QR code, or a request to set up internet access. Highlighted while local access is on.
- **Aa** — text size, remembered per device (`localStorage`), with finger-sized **−/+** buttons and «Сбросить» (reset):
  - **Доска** (board) — 40–150 % in 10 % steps. Scales the header buttons, tiles, the panel header and dialogs, so at
    80 % all header buttons fit in one row on a phone, and 40–70 % fits many more tiles on a large high-resolution screen. Safe-area insets, the keyboard handling and full-screen layout
    are not scaled.
  - **Терминал** (terminal) — 4–24 px font in the embedded terminal (default 13). The terminal re-fits its rows and
    columns and tmux follows. The same **Aa** sits in the terminal panel header, so it works with the terminal full
    screen too.

## Phone access

The phone icon in the header opens a window with two tabs.

**Local (same Wi-Fi)** — «Включить локальный доступ» makes the board reachable at `http://<your Mac's LAN IP>:<port>`
(the IP is detected automatically) and shows that address with a **QR code** — scan it with the phone camera. The
phone must be on the same Wi-Fi as the computer.

> **Warning: open access without a password.** While local access is on, anyone on that Wi-Fi gets full control of
> the board and your agents' terminals. Use it only on a trusted network and turn it off when you are done
> («Выключить локальный доступ»).

How it works: the board itself still listens on `127.0.0.1` only. Turning local access on starts a small forwarder
inside the board process (`ui/lanproxy.py`) that listens on the LAN address and passes connections to the board
(including the terminal websocket). It is
- switched on only from the board on the computer itself: the request needs the page token, the board's own origin, and
  is refused through a tunnel or through the forwarder itself;
- off again after every board restart, and turning it off closes all open connections immediately;
- marked on every request (`X-Board-Via: lan`), so a phone on the LAN cannot turn it off or message the dispatcher.

The QR code is generated offline by the board (`ui/qr.py`, standard library only) — no CDN or external service.
Port: `DISPATCHER_LAN_PORT` (default: the board port). If the Mac's address changes (another Wi-Fi), the window says
so — turn access off and on again.

**Over the internet** — briefly compares ngrok, your own server / VPS (reverse SSH tunnel + HTTPS) and Cloudflare
Tunnel; pick one (or «Другое») and «Передать диспетчеру» sends a request like *"the user wants to set up internet
access to the board: ngrok"* to the voice dispatcher session (started first if it is not running), which then walks you
through it. The board does not open a tunnel by itself; external access always requires the board login
([remote-access.md](remote-access.md)). The dispatcher session name comes from `DISPATCHER_NAME`
(default `dispatcher`).

## Mobile

The same URL works on a phone — on the same Wi-Fi via [phone access](#phone-access), from anywhere through a tunnel
([remote-access.md](remote-access.md)):

- columns stack vertically, the page scrolls natively, no pull-to-refresh;
- the terminal gets its own one-line input field with **Send** and **Enter** buttons (iOS predictive text and
  multi-line input work), a paperclip to upload files, and finger scrolling of the terminal history;
- it can be added to the home screen and opens full screen without Safari chrome;
- **Aa** in the header makes the board and the terminal text smaller or larger ([header](#header)).

## Install as an app

The board is a Progressive Web App (web app manifest + icons, no service worker): it installs like an app and opens
**full screen** without browser UI.

- **Desktop Chrome / Edge:** install icon in the address bar → Install «Терминальная». The board opens in its own
  window.
- **Android, Google Chrome:** open the board, ⋮ menu → **Install app** (or **Add to Home screen**) → Install. Launch it
  from the home screen icon: it opens full screen, the status bar takes the board's background color, content stays
  clear of the camera cutout and the gesture bar (`viewport-fit=cover` + `env(safe-area-inset-*)`, heights in `dvh`).
- **iPhone, Safari:** Share → **Add to Home Screen**.

On the phone the page uses the whole screen: from under the notch / Dynamic Island down to the home indicator. When
the on-screen keyboard opens, the page shrinks above it (`interactive-widget=resizes-content` on Android; on iOS the
board measures the keyboard with `visualViewport`), so the terminal input and dialog fields stay visible.

Chrome offers a real install only on a secure origin: `http://127.0.0.1` on the computer, or the HTTPS address of a
tunnel ([remote-access.md](remote-access.md)). Over plain `http://<LAN-IP>` ([phone access](#phone-access)) Chrome
can still add a home-screen shortcut, but it opens as a browser tab, not full screen.

The manifest (`ui/manifest.webmanifest`) and icons (`ui/icon-*.png`, including maskable ones for Android's adaptive
icons) are served without login, so the install works through a tunnel too; they contain nothing private.
`scripts/make-icons.py` regenerates the icons.
