# niyamsetu-alerts

Cloud part of NiyamSetu. Every 2 hours GitHub Actions runs `notifier/niyamsetu.py`,
which checks official RSS feeds and update pages (listed in `notifier/config.json`)
and posts anything new to the NiyamSetu Telegram group, in the matching topic.
New items are also logged in `alerts/alerts.json`, which the laptop copier saves
into OneDrive / Google Drive.

- Add or remove a source: edit `notifier/config.json`.
- Run it now: Actions tab > NiyamSetu alerts > Run workflow.
- The bot token is stored as the repository secret `TELEGRAM_BOT_TOKEN`, never in a file.
