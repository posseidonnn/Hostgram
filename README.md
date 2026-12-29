# ◆ Hostgram
Telegram er bhitore tomar nijer bot hosting panel. **Credit: @AnnihilusOP**

## Features
- GitHub (public/private) ba direct `.py` / `.zip` upload
- Start, Stop, Pause, Resume, Logs, crash auto-restart
- Pull Latest, branch switch, token change
- `.env`, `config.env`, `config.py` er variables detect o edit

## Variables
| Name | Ki |
|---|---|
| API_ID, API_HASH | my.telegram.org |
| BOT_TOKEN | @BotFather |
| OWNER_ID | tomar Telegram user ID |
| MONGO_URI | MongoDB connection string |
| SECRET_KEY | Bitwarden Generator: **Password**, length **48**, A-Z, a-z, 0-9 (special character off) |

SECRET_KEY ekbar set korle ar bodlio na, na hole saved token/variables porha jabe na.

## Deploy
Render/Koyeb: Docker web service, upor er variables dao, URL ta uptime pinger e add koro.

VPS:

    python3 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env   # value gulo boshao
    python3 bot.py

## Note
- `python3` ar `python` duto-i cholbe, protita app er nijer venv ache.
- Child bot Hostgram er same user e chole, tai shudhu nijer/bishshosto code deploy koro.
- Upload ba Variables e `config.py` er hardcoded value bodlale Start er age file e likhe deya hoy.
