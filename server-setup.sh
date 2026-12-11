#!/usr/bin/env bash
# One-time setup on an Ubuntu server (e.g. Oracle Cloud free tier).
# Run with:  bash server-setup.sh
set -e
REPO="https://github.com/thesquaretrader-oss/square-trader-gold-intelligence-v2.git"
HOME_DIR="$HOME/square-trader-gold-intelligence-v2"
APP_DIR="$HOME_DIR/square-trader-gold-intelligence"

echo "== Installing Python and Git =="
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv git

echo "== Downloading your agent =="
if [ -d "$HOME_DIR" ]; then git -C "$HOME_DIR" pull; else git clone "$REPO" "$HOME_DIR"; fi

echo "== Installing packages =="
python3 -m venv "$HOME/venv"
"$HOME/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

if [ ! -f "$APP_DIR/.env" ]; then
  read -r -p "Paste your Discord webhook URL and press Enter: " HOOK
  read -r -p "Anthropic API key (press Enter to skip): " AKEY
  cat > "$APP_DIR/.env" <<ENV
DISCORD_WEBHOOK_URL=$HOOK
ANTHROPIC_API_KEY=$AKEY
LOOP_INTERVAL_SECONDS=30
ENV
  chmod 600 "$APP_DIR/.env"
fi

echo "== Creating the 24/7 service =="
sudo tee /etc/systemd/system/gold-agent.service > /dev/null <<SERVICE
[Unit]
Description=Square Trader Gold Intelligence agent
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$APP_DIR
EnvironmentFile=$APP_DIR/.env
ExecStart=$HOME/venv/bin/python app.py --mode loop
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
SERVICE

sudo systemctl daemon-reload
sudo systemctl enable --now gold-agent
echo "== Sending a test message to Discord =="
(cd "$APP_DIR" && set -a && . ./.env && set +a && "$HOME/venv/bin/python" app.py --mode test)
echo
echo "Done. The agent is running 24/7. Useful commands:"
echo "  sudo systemctl status gold-agent      (is it running?)"
echo "  journalctl -u gold-agent -f           (watch live activity, Ctrl+C to exit)"
echo "  sudo systemctl restart gold-agent     (restart after updates)"
