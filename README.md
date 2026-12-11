# Square Trader — Gold Intelligence (v3)

Checks gold/USD news every 15 minutes, assesses the likely impact on XAUUSD and DXY,
sends important alerts to **Discord** (and optionally WhatsApp), and posts a daily
report at **7:00 AM Pakistan time**.

## Setup (about 10 minutes)

1. **Discord webhook.** In your Discord server, open the channel you want alerts in →
   Edit Channel → Integrations → Webhooks → New Webhook → Copy Webhook URL.
   Treat this URL like a password: anyone who has it can post in that channel.
2. **GitHub repo.** Create a repository and upload this folder's contents
   (including the hidden `.github` folder).
   Use a **public** repo if you can: public repos get unlimited free Actions minutes;
   a private repo running every 15 minutes uses more than the free monthly allowance.
   Secrets stay hidden either way.
3. **Secrets.** Settings → Secrets and variables → Actions → New repository secret:
   - `DISCORD_WEBHOOK_URL` (required for Discord)
   - `ANTHROPIC_API_KEY` (optional, paid; without it the free rules mode is used)
   - `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TO` (optional)
4. **Test.** Actions → Gold Intelligence Monitor → Run workflow → mode `test`.
   You should get a test message and a sample alert in Discord.
5. **Done.** The schedule starts automatically. The first monitor run only records
   existing headlines, so you are not flooded with old news; alerts start after that.

## How it works
- **Collect:** Fed, Treasury, BLS and BEA feeds; Google News RSS; GDELT.
- **Filter:** whole-word relevance scoring, headline de-duplication across sources,
  and nothing older than 12 hours is alerted.
- **Analyse:** Claude for the strongest stories (capped per run to control cost),
  conservative keyword rules otherwise. Sources always come from the feed, never the AI.
- **Alert:** only `high`/`critical` significance by default (`ALERT_LEVELS`).
  Everything else goes into the daily report.
- **Log:** every analysed story is saved to `data/events.jsonl` with the XAUUSD price
  at that moment (best effort), ready for accuracy tracking later.

## Limits to know
- GitHub scheduled runs can be delayed, so this is near-real-time, not instant.
- Rules mode is keyword-based and low confidence. Claude mode gives real analysis but costs money.
- Free feeds can change or fail; a failed feed is logged and skipped.
- WhatsApp rejects free-form messages outside a 24-hour customer-service window;
  ongoing alerts need an approved message template.

## Run locally
```bash
pip install -r requirements.txt
cp .env.example .env   # fill in, then export the variables
python app.py --mode test
python app.py --mode monitor
python app.py --mode daily
```

## PC fast mode (checks every 30 seconds while your PC is on)
1. Install **Python** (tick "Add python.exe to PATH") and **Git for Windows**.
2. In a new folder used only for this, open Command Prompt and run:
   `git clone https://github.com/thesquaretrader-oss/square-trader-gold-intelligence-v2.git`
3. Inside `square-trader-gold-intelligence`, create a file named `.env` containing
   `DISCORD_WEBHOOK_URL=your-webhook-url` (it is never uploaded; `.gitignore` excludes it).
4. Run `pip install -r requirements.txt` once, then double-click `run_fast_mode.bat`.
   The first sync asks you to sign in to GitHub once.

While the window is open, the PC checks one source every 30 seconds and tells GitHub it is
active. When the PC is off for about 12 minutes, the GitHub schedule takes over by itself.
Both share the same memory of sent headlines, so alerts are not repeated.
Don't edit files in this folder: it resets itself to match GitHub on every sync.
