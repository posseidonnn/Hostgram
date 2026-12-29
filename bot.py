"""Hostgram: your own bot hosting panel inside Telegram. Credit: @AnnihilusOP"""
import asyncio, html, logging, os, re, shutil, time

from dotenv import load_dotenv
load_dotenv()

from aiohttp import web
from bson.binary import Binary
from pyrogram import Client, filters, idle
from pyrogram.enums import ButtonStyle as S, ParseMode
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as KB

import core
from core import db

logging.basicConfig(level=logging.INFO)
OWNER = int(os.environ["OWNER_ID"])
bot = Client("hostgram", api_id=int(os.environ["API_ID"]), api_hash=os.environ["API_HASH"],
             bot_token=os.environ["BOT_TOKEN"], in_memory=True, parse_mode=ParseMode.HTML)
owner = filters.user(OWNER)
private = owner & filters.private
state = {}  # current input step of the owner
locks, crashes, tasks = {}, {}, set()
LINE = "━━━━━━━━━━━━━━━━━━"
ICON = {"running": ("●", S.SUCCESS), "stopped": ("○", S.DANGER), "paused": ("◐", S.PRIMARY)}
CMDS = ["python3 bot.py", "python3 main.py", "bash start.sh"]


def b(text, data, style=S.DEFAULT):
    return Btn(text, callback_data=data, style=style)


def esc(text):
    return html.escape(str(text))


def head(title):
    return f"<b>◆ HOSTGRAM  ▸  {esc(title)}</b>\n{LINE}\n"


def lock(name):
    return locks.setdefault(name, asyncio.Lock())


def spawn(coro):
    t = asyncio.create_task(coro)
    tasks.add(t)
    t.add_done_callback(tasks.discard)


async def say(text, kb=None):
    return await bot.send_message(OWNER, text, reply_markup=kb)


# ---------- screens ----------
async def home():
    names = [d["_id"] async for d in db.find({"cmd": {"$ne": None}})]
    drafts = [d["_id"] async for d in db.find({"cmd": None})]
    count = {k: sum(core.status(n) == k for n in names) for k in ICON}
    rows = [[b(f"{ICON[core.status(n)][0]}  {n}", f"open:{n}", ICON[core.status(n)][1])] for n in names]
    rows += [[b(f"◌  {n} (setup baki)", f"setup:{n}")] for n in drafts]
    rows.append([b("＋ New App", "new", S.PRIMARY), b("⟳ Refresh", "home")])
    text = head("Dashboard") + "\n".join(f"{ICON[k][0]} {k.title()}: <b>{v}</b>" for k, v in count.items())
    return text + "\n\n<i>Credit: @AnnihilusOP</i>", KB(rows)


async def panel(name):
    doc = await db.find_one({"_id": name})
    st = core.status(name)
    text = head(name) + f"Status  ▸  {ICON[st][0]} <b>{st.title()}</b>\nRun  ▸  <code>{esc(doc['cmd'])}</code>\n"
    if st != "stopped":
        mins = int(time.time() - core.since[name]) // 60
        text += f"Uptime  ▸  {mins // 60}h {mins % 60}m\n"
    if doc.get("repo"):
        text += f"Branch  ▸  {esc(doc.get('branch') or 'default')}\nCommit  ▸  <code>{esc(await core.commit(doc))}</code>\n"
    pause = b("▶ Resume", f"resume:{name}", S.SUCCESS) if st == "paused" else b("‖ Pause", f"pause:{name}", S.PRIMARY)
    source = ([b("⇣ Pull Latest", f"pull:{name}", S.PRIMARY), b("⑂ Branches", f"br:{name}")]
              if doc.get("repo") else [b("⇪ Upload Files", f"up:{name}", S.PRIMARY)])
    rows = [[b("▶ Start / Restart", f"start:{name}", S.SUCCESS), b("■ Stop", f"stop:{name}", S.DANGER)],
            [pause, b("≡ Logs", f"logs:{name}")], source,
            [b("⚙ Variables", f"vars:{name}", S.PRIMARY), b("✎ Run CMD", f"cmd:{name}")]]
    if doc.get("repo"):
        rows.append([b("⚿ Token", f"token:{name}")])
    rows.append([b("✕ Delete", f"ask:{name}", S.DANGER), b("‹ Home", "home")])
    return text, KB(rows)


async def var_screen(name):
    doc = await db.find_one({"_id": name})
    mine = doc.get("env", {})
    keys = sorted(set(core.detect(core.ROOT / name)) | set(mine))[:90]
    state.clear()
    state.update(step=None, name=name, keys=keys)
    rows = [[b(f"{'●' if k in mine else '○'} {k}", f"var:{name}:{i}", S.SUCCESS if k in mine else S.DEFAULT)]
            for i, k in enumerate(keys)]
    rows.append([b("＋ Add Variable", f"add:{name}", S.PRIMARY), b("‹ Back", f"open:{name}")])
    note = "● tomar set kora   ○ repo/config theke pawa\nBodlanor por Restart dao."
    return head(f"{name} ▸ Variables") + note, KB(rows)


async def save_vars(name, values):
    await db.update_one({"_id": name}, {"$set": {f"env.{k}": core.enc(v) for k, v in values.items()}})


async def ask_vars(name):
    state.clear()
    state.update(step="vars", name=name)
    found = core.detect(core.ROOT / name)
    hint = f"\nRepo te paoa gelo: <code>{esc(', '.join(found))[:1500]}</code>\n" if found else ""
    await say(head(f"{name} ▸ Variables") + "Ei bhabe pathao:\n<code>API_ID=123456 ; API_HASH=abc ; ADMIN=123,456</code>\n" + hint,
              KB([[b("Skip ▸", f"skip:{name}", S.PRIMARY)]]))


async def ask_cmd(name):
    state.clear()
    state.update(step="cmd", name=name)
    rows = [[b(c, f"pick:{name}:{i}", S.PRIMARY)] for i, c in enumerate(CMDS)]
    await say(head(f"{name} ▸ Run Command") + "Ekta chepo, ba nijer command likhe pathao.", KB(rows))


# ---------- actions ----------
async def deploy(name, update=False):
    """Run with lock held. Reports success or the log."""
    crashes.pop(name, None)
    await say(f"◌ <b>{name}</b> deploy hocche...")
    p = await core.start(name, update)
    await asyncio.sleep(8)
    if p.returncode is None:
        spawn(watch(name, p))
        await say(f"✓ <b>{name}</b> Hostgram e deploy hoyeche.", (await panel(name))[1])
    else:
        await db.update_one({"_id": name}, {"$set": {"on": False}})
        core.procs.pop(name, None)
        await say(f"✕ <b>{name}</b> start holo na (code {p.returncode})\n<pre>{esc(core.tail(name, 2000))}</pre>",
                  (await panel(name))[1])


async def watch(name, p):
    await p.wait()
    if core.procs.get(name) is not p:
        return
    now = time.time()
    crashes[name] = [t for t in crashes.get(name, []) if now - t < 600] + [now]
    if len(crashes[name]) > 3:
        await db.update_one({"_id": name}, {"$set": {"on": False}})
        return await say(f"✕ <b>{name}</b> bar bar crash korche. Logs dekho.")
    await asyncio.sleep(10)
    async with lock(name):
        if core.procs.get(name) is p:
            try:
                spawn(watch(name, await core.start(name)))
            except Exception as e:
                await say(f"✕ {name}: {esc(str(e)[-1000:])}")


# ---------- messages ----------
@bot.on_message(private & filters.command(["start", "cancel"]))
async def cmd_start(_, m):
    state.clear()
    await say(*await home())


@bot.on_message(private & filters.document)
async def on_file(_, m):
    if state.get("step") not in ("source", "upload"):
        return await say("Age New App ba Upload Files chapo.")
    name, doc = state["name"], m.document
    if doc.file_size > 8_000_000:
        return await say("8 MB er choto file dao.")
    data = (await m.download(in_memory=True)).getvalue()
    filename = os.path.basename(doc.file_name or "bot.py")
    old = (await db.find_one({"_id": name}) or {}).get("files", [])
    files = [f for f in old if f["name"] != filename] + [{"name": filename, "data": Binary(data)}]
    if sum(len(f["data"]) for f in files) > 12_000_000:
        return await say("Total 12 MB er beshi hoye jacche.")
    try:
        core.unpack(core.ROOT / name, filename, data)
    except Exception as e:
        return await say(f"✕ {esc(e)}")
    await db.update_one({"_id": name}, {"$set": {"files": files},
                        "$setOnInsert": {"env": {}, "cmd": None, "on": False}}, upsert=True)
    state["step"] = "upload"
    await say(f"✓ <code>{esc(filename)}</code> pelam. Aro file (requirements.txt) pathate paro.",
              KB([[b("✓ Done", f"done:{name}", S.SUCCESS)]]))


@bot.on_message(private & filters.text)
async def on_text(_, m):
    step, name, text = state.get("step"), state.get("name"), m.text.strip()
    if not step:
        return await say(*await home())
    if step == "name":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", text):
            return await say("Name: 1-20 ta letter, number, - ba _")
        if await db.find_one({"_id": text}):
            return await say("Ei name already ache.")
        state.update(step="source", name=text)
        return await say(head(f"{text} ▸ Source") + "Git URL pathao:\n<code>https://PAT@github.com/user/repo</code>\n\n"
                         "Ba direct <b>bot.py / .zip</b> upload koro.")
    if step == "source":
        url = re.fullmatch(r"(?:git clone )?https://(?:([^@/\s]+)@)?github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?", text)
        if not url:
            return await say("GitHub URL ta thik nei. /cancel")
        token, repo = url.groups()
        if token:
            await m.delete()
        doc = {"_id": name, "repo": f"https://github.com/{repo}", "token": core.enc(token) if token else None,
               "env": {}, "cmd": None, "on": False}
        await say("⇣ Clone hocche...")
        try:
            shutil.rmtree(core.ROOT / name, ignore_errors=True)
            await core.fetch(doc)
            current = (await core.git(doc, "branch", "--show-current", cwd=core.ROOT / name)).strip()
        except Exception as e:
            return await say(f"✕ Clone holo na. Abar URL pathao.\n<pre>{esc(str(e)[-800:])}</pre>")
        await db.insert_one({**doc, "branch": current})
        return await ask_vars(name)
    if step in ("vars", "add"):
        values = core.parse_vars(text)
        if not values:
            return await say("Format: <code>KEY=value ; KEY2=value</code>")
        await save_vars(name, values)
        await m.delete()
        return await (ask_cmd(name) if step == "vars" else say(*await var_screen(name)))
    if step == "edit":
        await save_vars(name, {state["key"]: text})
        await m.delete()
        return await say(*await var_screen(name))
    if step == "token":
        await db.update_one({"_id": name}, {"$set": {"token": core.enc(text)}})
        await m.delete()
    elif step == "cmd":
        return await set_cmd(name, text)
    else:
        return await say("File pathao, ba /cancel")
    state.clear()
    await say(*await panel(name))


async def set_cmd(name, cmd):
    first = (await db.find_one({"_id": name})).get("cmd") is None
    await db.update_one({"_id": name}, {"$set": {"cmd": cmd}})
    state.clear()
    if not first:
        return await say(*await panel(name))
    async with lock(name):
        try:
            await deploy(name)
        except Exception as e:
            await say(f"✕ <pre>{esc(str(e)[-1500:])}</pre>", (await panel(name))[1])


# ---------- buttons ----------
@bot.on_callback_query(owner)
async def on_button(_, c):
    await c.answer()
    action, name, arg = (c.data.split(":") + ["", ""])[:3]
    msg = c.message

    async def show(text, kb):
        try:
            await msg.edit_text(text, reply_markup=kb)
        except MessageNotModified:
            pass

    if action == "home":
        state.clear()
        return await show(*await home())
    if action == "new":
        state.clear()
        state["step"] = "name"
        return await say(head("New App") + "App er ekta name pathao. /cancel")
    doc = await db.find_one({"_id": name})
    if not doc:
        return await show(*await home())
    if action == "open":
        state.clear()
        return await show(*await panel(name))
    if action == "setup":
        if core.ROOT.joinpath(name).exists() or doc.get("repo") or doc.get("files"):
            await core.fetch(doc)
        if doc.get("repo") or doc.get("files"):
            return await ask_vars(name)
        state.clear()
        state.update(step="source", name=name)
        return await say("Git URL ba file pathao.")
    if action == "done":
        state.clear()
        if doc["cmd"] is None:
            return await ask_vars(name)
        return await say("✓ Files save holo. Restart dao.", (await panel(name))[1])
    if action == "skip":
        return await ask_cmd(name)
    if action == "pick":
        return await set_cmd(name, CMDS[int(arg)])
    if action == "vars":
        await core.fetch(doc)
        return await show(*await var_screen(name))
    if action == "var":
        keys = state.get("keys", [])
        if state.get("name") != name or int(arg) >= len(keys):
            return await show(*await var_screen(name))
        key = keys[int(arg)]
        value = core.dec(doc["env"][key]) if key in doc.get("env", {}) else core.detect(core.ROOT / name).get(key, "")
        state.update(step="edit", key=key)
        return await show(head(f"{name} ▸ {key}") + f"Ekhon:\n<code>{esc(value[:3000]) or '(khali)'}</code>\n\nNotun value pathao.",
                          KB([[b("✕ Remove my value", f"unset:{name}:{arg}", S.DANGER), b("‹ Back", f"vars:{name}")]]))
    if action == "unset":
        keys = state.get("keys", [])
        if state.get("name") == name and int(arg) < len(keys):
            await db.update_one({"_id": name}, {"$unset": {f"env.{keys[int(arg)]}": ""}})
            if doc.get("repo"):  # restore the repo's own config files
                for f in ("config.py", *core.ENV_FILES):
                    try:
                        await core.git(doc, "checkout", "--", f, cwd=core.ROOT / name)
                    except RuntimeError:
                        pass
            else:
                await core.fetch(doc, update=True)
        return await show(*await var_screen(name))
    if action in ("add", "cmd", "token", "up"):
        state.clear()
        state.update(step="upload" if action == "up" else action, name=name)
        ask = {"add": "<code>KEY=value ; KEY2=value</code> pathao.", "cmd": "Notun run command pathao.",
               "token": "Notun PAT pathao.", "up": "Notun file / zip pathao."}[action]
        return await say(ask + "\n/cancel")
    if action == "logs":
        return await say(head(f"{name} ▸ Logs") + f"<pre>{esc(core.tail(name)) or 'Log khali'}</pre>",
                         KB([[b("⟳ Refresh", f"logs:{name}"), b("‹ Back", f"open:{name}")]]))
    if action == "ask":
        return await show(head(name) + "Pakka delete korbe?", KB([[
            b("✕ Delete", f"delete:{name}", S.DANGER), b("‹ Na", f"open:{name}", S.SUCCESS)]]))
    if lock(name).locked():
        return await say("◌ Ei app er kaj cholche, ektu wait koro.")
    async with lock(name):
        try:
            if action == "br":
                names = (await core.branches(doc))[:80]
                state.clear()
                state.update(name=name, branches=names)
                rows = [[b(f"● {x}" if x == doc.get("branch") else x, f"use:{name}:{i}",
                           S.SUCCESS if x == doc.get("branch") else S.DEFAULT)] for i, x in enumerate(names)]
                rows.append([b("‹ Back", f"open:{name}")])
                return await show(head(f"{name} ▸ Branches") + "Je branch deploy korbe seta chapo.", KB(rows))
            if action == "use":
                if state.get("name") != name or "branches" not in state:
                    return await show(*await panel(name))
                await db.update_one({"_id": name}, {"$set": {"branch": state["branches"][int(arg)]}})
                return await deploy(name, update=True)
            if action in ("start", "pull"):
                return await deploy(name, update=action == "pull")
            if action == "stop":
                await db.update_one({"_id": name}, {"$set": {"on": False, "paused": False}})
                await core.stop(name)
            elif action in ("pause", "resume"):
                if core.status(name) == "stopped":
                    await say("App cholche na.")
                else:
                    core.pause(name, action == "pause")
                    await db.update_one({"_id": name}, {"$set": {"paused": action == "pause"}})
            elif action == "delete":
                await core.stop(name)
                await db.delete_one({"_id": name})
                shutil.rmtree(core.ROOT / name, ignore_errors=True)
                return await show(*await home())
        except Exception as e:
            await say(f"✕ <pre>{esc(str(e)[-1500:])}</pre>")
        await show(*await panel(name))


async def restore():
    async for d in db.find({"on": True}):
        async with lock(d["_id"]):
            try:
                p = await core.start(d["_id"])
                spawn(watch(d["_id"], p))
                if d.get("paused"):
                    core.pause(d["_id"], True)
                    await db.update_one({"_id": d["_id"]}, {"$set": {"paused": True}})
            except Exception as e:
                await say(f"✕ {d['_id']}: {esc(str(e)[-1000:])}")


async def main():
    app = web.Application()
    app.router.add_get("/", lambda _: asyncio.sleep(0, web.Response(text="Hostgram is online")))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080))).start()
    await bot.start()
    spawn(restore())
    try:
        await idle()
    finally:
        for name in list(core.procs):
            await core.stop(name)
        await bot.stop()
        await runner.cleanup()


if __name__ == "__main__":
    bot.run(main())
