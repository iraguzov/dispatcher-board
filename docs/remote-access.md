# Remote access: phone, tunnels, second Mac

## How access works

- The board listens on **`127.0.0.1` only**. Nothing on your network can reach it directly.
- **Local** requests (browser on the same Mac) need no login.
- **External** access works only through a tunnel you start (ngrok, Cloudflare Tunnel). Tunnels add
  `X-Forwarded-For` / `X-Forwarded-Host` headers; every such request must carry a valid login cookie, otherwise the
  page shows a login form and the API answers 401.
- The terminal (ttyd) is proxied by the board under `/tty`, so the board port is the **only** port to expose.
- **Same Wi-Fi, no tunnel:** the header's phone button can open the board on your LAN address with a QR code —
  without a password, for trusted networks only ([features.md#phone-access](features.md#phone-access)).

## Before you start

1. Set the login password: `scripts/setup.sh` (or `scripts/setup.sh --reset-password`). Without it the board creates
   the login itself on first start (see [configuration](configuration.md#board-auth)); under launchd a generated
   password waits in `~/.config/sess/board-initial-password`. Restart the board after a change.
2. Pick a tunnel. It must:
   - point to `http://localhost:8765` (or your `DISPATCHER_PORT`);
   - **rewrite the Host header to `localhost:8765`**;
   - serve **HTTPS** — the login cookie is `Secure`.
3. Add the public domain to `BOARD_EXTERNAL_ORIGINS` in `.env` and restart the board, so that saving files from the
   editor works from outside. The board reads `.env` itself.

### Why the Host header must be rewritten

The board decides "external" by tunnel headers (`X-Forwarded-For`, `X-Forwarded-Host`, `Forwarded`, `X-Real-IP`,
`CF-Connecting-IP`, `True-Client-IP`) **or** by a `Host` that is not `localhost:<port>` / `127.0.0.1:<port>`.
Either way the request must log in, so a tunnel that forgets to rewrite Host is still safe. But the board page itself,
the terminal (`/tty`) and the file editor additionally require a local `Host` (protection against DNS rebinding):
with the public domain as Host you get the login form, log in, and then see `403 запрос отклонён`. Hence: always
rewrite Host to `localhost:<port>`.

## ngrok

```sh
brew install --cask ngrok
ngrok config add-authtoken <your-token>          # once
ngrok http --host-header=localhost:8765 8765
# with a reserved/static domain:
ngrok http --url=<your-domain>.ngrok-free.app --host-header=localhost:8765 8765
```

```
# .env
BOARD_EXTERNAL_ORIGINS=<your-domain>.ngrok-free.app
```

Do not enable ngrok's own basic auth: iOS Safari asks for it again on every frame and websocket. The board's own
login form replaces it.

## Cloudflare Tunnel

Quick test (random `*.trycloudflare.com` domain, changes every run):

```sh
cloudflared tunnel --url http://localhost:8765 --http-host-header localhost:8765
```

Permanent domain (named tunnel, `~/.cloudflared/config.yml`):

```yaml
tunnel: <tunnel-id>
credentials-file: ~/.cloudflared/<tunnel-id>.json
ingress:
  - hostname: board.example.com
    service: http://localhost:8765
    originRequest:
      httpHostHeader: localhost:8765
  - service: http_status:404
```

```sh
cloudflared tunnel login
cloudflared tunnel create board
cloudflared tunnel route dns board board.example.com
cloudflared tunnel run board
```

```
# .env
BOARD_EXTERNAL_ORIGINS=board.example.com
```

Optionally put Cloudflare Access in front for a second factor.

## Turning external access off

Stop the tunnel process. The board itself never listens outside `127.0.0.1`. To log out every device:
`scripts/setup.sh --reset-password --logout-all` (or `python3 ui/server.py set-password --logout-all`), then restart
the board.

## On the phone

Open the tunnel URL and log in (the cookie lasts 30 days). Then install the board as an app: in Android Chrome
⋮ → **Install app** / **Add to Home screen**, on iPhone Safari Share → **Add to Home Screen**. Launched from the home
screen it opens full screen, without browser UI ([features.md#install-as-an-app](features.md#install-as-an-app)).
See [features.md#mobile](features.md#mobile) for the mobile terminal input. Voice input on the phone needs HTTPS, i.e.
this tunnel; it does not work over the plain-http same-Wi-Fi access.

## Security

- Anyone who logs in gets **a shell on your Mac** through agents running with `--dangerously-skip-permissions`.
  Use a long unique password (setup requires ≥ 10 characters; use more).
- There is no default password. It is stored only as a PBKDF2-SHA256 hash (200 000 iterations) with a random salt
  in `board-auth` (`0600`, outside git). Cookies are HMAC-signed with a random secret from the same file and expire
  after 30 days; logout clears the cookie.
- **Changing the password does not log anyone out** unless you answer "yes" to the question or pass `--logout-all`.
  If the password may have leaked, always use `--logout-all`.
- A wrong login and a wrong password take the same time to reject (the hash is computed anyway).
- Failed logins are only slowed down (0.5 s); there is no lockout. Prefer a tunnel with its own access control
  (Cloudflare Access, ngrok OAuth/IP policies) if the URL may leak.
- The file-editor API additionally requires a per-install token embedded in the board page, a same-origin request
  and an allowed `Origin`.
- Local access is unauthenticated by design: any process of your user on the Mac can reach `127.0.0.1:8765`.

## Second Mac

Agents can run on another Mac; the board shows them as `host:name` columns and tiles.

1. Set up key-based SSH from this Mac to the other one (`~/.ssh/config`), e.g.:
   ```
   Host mac2
     HostName other-mac.local
     User me
   ```
   Check that `ssh mac2 true` works without a password prompt. The other Mac needs tmux (and Claude/Cursor) in
   `/opt/homebrew/bin` or `/usr/local/bin`.
2. Add the alias to `config/hosts` (template `config/hosts.example`; `~/.config/sess/hosts` also works), one per line:
   ```sh
   echo mac2 >> config/hosts
   ```
3. That's it: `sess ls` shows `mac2:*` sessions, `sess new mac2:web '~/Code/web'` creates one there,
   «+ проект» lets you choose the computer and lists its `~/Code` folders.

Notes: SSH connections are multiplexed (`ControlPersist=10m`), an unreachable host is skipped for 30 s; for remote
sessions state, prompt and answer come from the screen (transcripts are not read); files pasted into a remote
terminal are copied to `/tmp/dispatcher-paste` on that Mac; `sess restore` and `sess say` work only locally.
