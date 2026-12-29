"""Hostgram: your own bot hosting panel inside Telegram. Credit: @AnnihilusOP"""
import asyncio, html, logging, os, re, shutil, time

from dotenv import load_dotenv
load_dotenv()

from aiohttp import web
from bson.binary import Binary
from pyrogram import Client, filters, idle
from pyrogram.enums import ButtonStyle as S, ParseMode, RichButtonStyle as RichStyle
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as Btn, InlineKeyboardMarkup as KB
from pyrogram.types import (InputRichBlockButtons, InputRichBlockDivider, InputRichBlockParagraph,
                            InputRichMessage, RichMessageButton)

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


ui = {"mid": None}  # the single panel message


async def drop(mid):
    try:
        await bot.delete_messages(OWNER, mid)
    except Exception:
        pass


ui_lock = asyncio.Lock()


async def say(text, kb=None, rich=None, fresh=False):
    if not rich:
        kb = kb or KB([[b("‹ Home", "home")]])
    async with ui_lock:  # parallel updates must not create two panels
        if fresh and ui["mid"]:
            await drop(ui["mid"])
            ui["mid"] = None
        if ui["mid"]:
            try:
                body = {"rich_text": rich} if rich else {"text": text}
                return await bot.edit_message_text(OWNER, ui["mid"], reply_markup=kb, **body)
            except MessageNotModified:
                return
            except Exception:
                await drop(ui["mid"])
        if rich:
            m = await bot.send_rich_message(OWNER, rich, reply_markup=kb)
        else:
            m = await bot.send_message(OWNER, text, reply_markup=kb)
        ui["mid"] = m.id
        await db.database.ui.update_one({"_id": "panel"}, {"$set": {"mid": m.id}}, upsert=True)


async def alert(text):
    """Background events get their own message so they are not missed."""
    await bot.send_message(OWNER, text, reply_markup=KB([[b("‹ Home", "home")]]))


# ---------- screens ----------
async def home():
    names = [d["_id"] async for d in db.find({"cmd": {"$ne": None}})]
    drafts = [d["_id"] async for d in db.find({"cmd": None})]
    count = {k: sum(core.status(n) == k for n in names) for k in ICON}
    rows = [[b(f"{ICON[core.status(n)][0]}  {n}", f"open:{n}", ICON[core.status(n)][1])] for n in names]
    rows += [[b(f"◌  {n} (finish setup)", f"setup:{n}")] for n in drafts]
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
    note = "● set by you   ○ from repo/config\nRestart after changes."
    return head(f"{name} ▸ Variables") + note, KB(rows)


async def save_vars(name, values):
    await db.update_one({"_id": name}, {"$set": {f"env.{k}": core.enc(v) for k, v in values.items()}})


async def ask_vars(name):
    state.clear()
    state.update(step="vars", name=name)
    found = core.detect(core.ROOT / name)
    hint = f"\nSpotted in your repo: <code>{esc(', '.join(found))[:1500]}</code>\n" if found else ""
    await say(head(f"{name} ▸ Variables") + "Drop them like this:\n<pre>API_ID=123456\nAPI_HASH=abc\nADMIN=123,456</pre>\n" + hint,
              KB([[b("Skip ▸", f"skip:{name}", S.PRIMARY)]]))


async def ask_cmd(name):
    doc = await db.find_one({"_id": name})
    names = []
    if doc.get("repo"):
        try:
            names = (await core.branches(doc))[:40]
        except RuntimeError:
            pass  # list unavailable: the cloned branch is used
    state.clear()
    state.update(step="cmd", name=name, branches=names)
    blocks = [InputRichBlockParagraph(f"◆ HOSTGRAM  ▸  {name}  ▸  Run Command"), InputRichBlockDivider()]
    if names:
        blocks.append(InputRichBlockParagraph("Which branch we shipping?"))
        buttons = [RichMessageButton(
            f"● {x}" if x == doc.get("branch") else x,
            style=RichStyle.SUCCESS if x == doc.get("branch") else RichStyle.DEFAULT,
            callback_data=f"rb:{name}:{i}") for i, x in enumerate(names)]
        blocks += [InputRichBlockButtons(buttons[i:i + 3]) for i in range(0, len(buttons), 3)]
        blocks.append(InputRichBlockDivider())
    blocks.append(InputRichBlockParagraph("Pick a run command, or just type your own ↓"))
    blocks += [InputRichBlockButtons([RichMessageButton(c, style=RichStyle.PRIMARY, callback_data=f"pick:{name}:{i}")])
               for i, c in enumerate(CMDS)]
    blocks.append(InputRichBlockButtons([RichMessageButton("‹ Home", callback_data="home")]))
    await say(None, rich=InputRichMessage(blocks=blocks))


# ---------- actions ----------
async def deploy(name, update=False):
    """Run with lock held. Reports success or the log."""
    crashes.pop(name, None)
    await say(f"◌ <b>{name}</b> is cooking... hold up")
    p = await core.start(name, update)
    await asyncio.sleep(8)
    if p.returncode is None:
        spawn(watch(name, p))
        await say(f"✓ <b>{name}</b> is live on Hostgram. We're so back.", (await panel(name))[1])
    else:
        await db.update_one({"_id": name}, {"$set": {"on": False}})
        core.procs.pop(name, None)
        await say(f"✕ <b>{name}</b> flopped (code {p.returncode}). Receipts:\n<pre>{esc(core.tail(name, 2000))}</pre>",
                  (await panel(name))[1])


async def watch(name, p):
    await p.wait()
    if core.procs.get(name) is not p:
        return
    now = time.time()
    crashes[name] = [t for t in crashes.get(name, []) if now - t < 600] + [now]
    if len(crashes[name]) > 3:
        await db.update_one({"_id": name}, {"$set": {"on": False}})
        return await alert(f"✕ <b>{name}</b> keeps crashing, so I benched it. Peep the logs.")
    await asyncio.sleep(10)
    async with lock(name):
        if core.procs.get(name) is p:
            try:
                spawn(watch(name, await core.start(name)))
            except Exception as e:
                await alert(f"✕ {name}: {esc(str(e)[-1000:])}")


# ---------- messages ----------
@bot.on_message(private & filters.command(["start", "cancel"]))
async def cmd_start(_, m):
    state.clear()
    await m.delete()
    await say(*await home(), fresh=True)


@bot.on_message(private & filters.document)
async def on_file(_, m):
    if state.get("step") not in ("source", "upload"):
        return await say("Hit New App or Upload Files first.")
    name, doc = state["name"], m.document
    if doc.file_size > 8_000_000:
        return await say("File too chonky. Keep it under 8 MB.")
    data = (await m.download(in_memory=True)).getvalue()
    await m.delete()
    filename = os.path.basename(doc.file_name or "bot.py")
    old = (await db.find_one({"_id": name}) or {}).get("files", [])
    files = [f for f in old if f["name"] != filename] + [{"name": filename, "data": Binary(data)}]
    if sum(len(f["data"]) for f in files) > 12_000_000:
        return await say("That's over 12 MB total. Too much.")
    try:
        core.unpack(core.ROOT / name, filename, data)
    except Exception as e:
        return await say(f"✕ {esc(e)}")
    await db.update_one({"_id": name}, {"$set": {"files": files},
                        "$setOnInsert": {"env": {}, "cmd": None, "on": False}}, upsert=True)
    state["step"] = "upload"
    await say(f"✓ <code>{esc(filename)}</code> secured. Got more (requirements.txt)? Send it.",
              KB([[b("✓ Done", f"done:{name}", S.SUCCESS)]]))


@bot.on_message(private & filters.text)
async def on_text(_, m):
    step, name, text = state.get("step"), state.get("name"), m.text.strip()
    await m.delete()
    if not step:
        return await say(*await home())
    if step == "name":
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", text):
            return await say("Name: 1-20 letters, numbers, - or _")
        if await db.find_one({"_id": text}):
            return await say("That name's taken, bestie.")
        state.update(step="source", name=text)
        return await say(head(f"{text} ▸ Source") + "Drop your Git URL:\n<code>https://PAT@github.com/user/repo</code>\n\n"
                         "Or just upload <b>bot.py / .zip</b>.")
    if step == "source":
        url = re.fullmatch(r"(?:git clone )?https://(?:([^@/\s]+)@)?github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?", text)
        if not url:
            return await say("That GitHub URL ain't it. Try again.")
        token, repo = url.groups()
        doc = {"_id": name, "repo": f"https://github.com/{repo}", "token": core.enc(token) if token else None,
               "env": {}, "cmd": None, "on": False}
        await say("⇣ Cloning your repo...")
        try:
            shutil.rmtree(core.ROOT / name, ignore_errors=True)
            await core.fetch(doc)
            current = (await core.git(doc, "branch", "--show-current", cwd=core.ROOT / name)).strip()
        except Exception as e:
            return await say(f"✕ Clone failed. Send the URL again.\n<pre>{esc(str(e)[-800:])}</pre>")
        await db.insert_one({**doc, "branch": current})
        return await ask_vars(name)
    if step in ("vars", "add"):
        values = core.parse_vars(text)
        if not values:
            return await say("Format: <code>KEY=value ; KEY2=value</code>")
        await save_vars(name, values)
        return await (ask_cmd(name) if step == "vars" else say(*await var_screen(name)))
    if step == "edit":
        await save_vars(name, {state["key"]: text})
        return await say(*await var_screen(name))
    if step == "token":
        await db.update_one({"_id": name}, {"$set": {"token": core.enc(text)}})
    elif step == "cmd":
        return await set_cmd(name, text)
    else:
        return await say("Send a file, or bail with /cancel")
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
    ui["mid"] = c.message.id
    show = say

    if action == "home":
        state.clear()
        return await show(*await home())
    if action == "new":
        state.clear()
        state["step"] = "name"
        return await say(head("New App") + "Name your app.")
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
        return await say("Send a Git URL or a file.")
    if action == "done":
        state.clear()
        if doc["cmd"] is None:
            return await ask_vars(name)
        return await say("✓ Files saved. Hit restart.", (await panel(name))[1])
    if action == "skip":
        return await ask_cmd(name)
    if action == "rb":
        names = state.get("branches", [])
        if state.get("name") != name or int(arg) >= len(names):
            return await ask_cmd(name)
        if lock(name).locked():
            return
        async with lock(name):
            new = {**doc, "branch": names[int(arg)]}
            try:
                await core.fetch(new, update=True)
                await db.update_one({"_id": name}, {"$set": {"branch": new["branch"]}})
            except Exception as e:
                return await say(f"✕ <pre>{esc(str(e)[-800:])}</pre>", KB([[b("‹ Back", f"setup:{name}")]]))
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
        return await show(head(f"{name} ▸ {key}") + f"Right now:\n<code>{esc(value[:3000]) or '(empty)'}</code>\n\nSend the new value.",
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
        ask = {"add": "Send <code>KEY=value ; KEY2=value</code>", "cmd": "Send the new run command.",
               "token": "Send the new PAT.", "up": "Send the new file / zip."}[action]
        return await say(ask)
    if action == "logs":
        return await say(head(f"{name} ▸ Logs") + f"<pre>{esc(core.tail(name)) or 'No logs yet'}</pre>",
                         KB([[b("⟳ Refresh", f"logs:{name}"), b("‹ Back", f"open:{name}")]]))
    if action == "ask":
        return await show(head(name) + "Delete fr? No undo.", KB([[
            b("✕ Delete", f"delete:{name}", S.DANGER), b("‹ Nah", f"open:{name}", S.SUCCESS)]]))
    if lock(name).locked():
        return await say("◌ This app's busy, give it a sec.")
    async with lock(name):
        try:
            if action == "br":
                names = (await core.branches(doc))[:80]
                state.clear()
                state.update(name=name, branches=names)
                rows = [[b(f"● {x}" if x == doc.get("branch") else x, f"use:{name}:{i}",
                           S.SUCCESS if x == doc.get("branch") else S.DEFAULT)] for i, x in enumerate(names)]
                flat = [row[0] for row in rows]
                rows = [flat[i:i + 3] for i in range(0, len(flat), 3)]
                rows.append([b("‹ Back", f"open:{name}")])
                return await show(head(f"{name} ▸ Branches") + "Pick the branch to ship.", KB(rows))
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
                    await say("App ain't running.")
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
                await alert(f"✕ {d['_id']}: {esc(str(e)[-1000:])}")


async def main():
    app = web.Application()
    app.router.add_get("/", lambda _: asyncio.sleep(0, web.Response(text="Hostgram is online")))
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", 8080))).start()
    await bot.start()
    ui["mid"] = (await db.database.ui.find_one({"_id": "panel"}) or {}).get("mid")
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
