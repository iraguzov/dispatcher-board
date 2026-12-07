# brew bundle --file=Brewfile   — system dependencies of the board (see docs/installation.md)
brew "python"        # required: board server (standard library only)
brew "tmux"          # required: every agent runs in a tmux session
brew "ttyd"          # recommended: terminal panel on the board
brew "ffmpeg"        # recommended: voice input (converts browser audio)
brew "whisper-cpp"   # recommended: whisper-server, local speech-to-text (model: scripts/setup.sh --whisper-model)

# Optional — uncomment what you use
# cask "wispr-flow"  # system-wide dictation to talk to the voice dispatcher
# cask "ngrok"       # phone / external access through a tunnel
# brew "cloudflared" # ... or Cloudflare Tunnel
# brew "ollama"      # local models as a subscription
# brew "codex"       # OpenAI Codex CLI as a subscription
