<div align="center">

# ◆ H O S T G R A M ◆

### your own hosting panel, living inside Telegram

`no dashboard tabs` ▸ `no SSH drama` ▸ `just buttons`

**crafted by [@AnnihilusOP](https://t.me/AnnihilusOP)**

</div>

---

## ▸ what even is this?

Hostgram runs your small bots and scripts from one deployment. Drop a GitHub link or upload a file, add your variables, pick a run command, and it's live. That's the whole plot.

## ▸ the lineup

| | feature | the vibe |
|---|---|---|
| ◆ | **Git deploy** | public or private repos, PAT goes right in the URL |
| ⇪ | **Direct upload** | got a lone `bot.py` or a `.zip`? send it |
| ⑂ | **Branch picker** | ship `main`, `beta`, whatever you're cooking |
| ⇣ | **Pull Latest** | newest commit, one tap |
| ⚙ | **Variables** | reads `.env`, `config.env`, `config.py` and lets you edit |
| ‖ | **Pause / Resume** | freeze a bot without killing it |
| ≡ | **Logs** | receipts for when stuff flops |
| ⟳ | **Auto-restart** | crashes get retried, crash loops get benched |

**status check:** `●` running ▸ `○` stopped ▸ `◐` paused

## ▸ variables you need

| key | where to get it |
|---|---|
| `API_ID` / `API_HASH` | [my.telegram.org](https://my.telegram.org) |
| `BOT_TOKEN` | [@BotFather](https://t.me/BotFather) |
| `OWNER_ID` | your Telegram user ID |
| `MONGO_URI` | your MongoDB connection string |
| `SECRET_KEY` | Bitwarden generator: **48** chars, A-Z, a-z, 0-9, no symbols |

> **set `SECRET_KEY` once and leave it alone.** Change it and your saved tokens and variables can't be read anymore.

## ▸ ship it

**Render** ▸ New ▸ Web Service ▸ pick this repo ▸ Docker ▸ add the variables ▸ Deploy.
On the free plan, point an uptime pinger at your URL or it dozes off.

**VPS / local** (Linux)

```bash
git clone https://github.com/posseidonnn/Hostgram && cd Hostgram
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # fill it in
python3 bot.py
```

## ▸ how to use

```
/start ▸ New App ▸ name it ▸ repo URL or file
       ▸ variables (or Skip) ▸ branch ▸ run command ▸ live
```

Variables go one per line:

```env
API_ID=123456
API_HASH=abc
ADMIN=123,456
```

Run command can be `python3 bot.py`, `python3 -m bot`, `bash start.sh`, you name it.
`/cancel` backs you out of any step.

## ▸ real talk

- Only the `OWNER_ID` account can use the panel.
- Hosted apps run as the same user as Hostgram, so **only deploy code you trust**.
- Free tiers are tiny. Heavy video or image work can knock things over.
- Free hosts wipe files on restart. Hostgram re-clones and redeploys your running apps, but files your bots saved locally are gone.
- Paused apps still hold RAM. Stop them if you need the space.

---

<div align="center">

**◆ Hostgram ◆** ▸ made with caffeine by **@AnnihilusOP**

</div>
