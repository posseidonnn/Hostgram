"""Hostgram engine: git, files, config detection, processes. Credit: @AnnihilusOP"""
import ast, asyncio, base64, hashlib, io, os, re, shutil, signal, sys, time, zipfile
from pathlib import Path

from cryptography.fernet import Fernet
from motor.motor_asyncio import AsyncIOMotorClient

# any long random string works as SECRET_KEY
fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(os.environ["SECRET_KEY"].encode()).digest()))
db = AsyncIOMotorClient(os.environ["MONGO_URI"]).hostgram.apps
ROOT = Path("apps").resolve()
ROOT.mkdir(exist_ok=True)
procs, since = {}, {}
ENV_FILES = (".env", "config.env")
KEY = r"[A-Za-z_]\w*"


def enc(text):
    return fernet.encrypt(text.encode()).decode()


def dec(text):
    return fernet.decrypt(text.encode()).decode()


def status(name):
    p = procs.get(name)
    if not p or p.returncode is not None:
        return "stopped"
    return "paused" if p.paused else "running"


def parse_vars(text):
    """A=1 ; B=2 (or one per line). Returns None on bad input."""
    out = {}
    for part in re.split(rf"[;\n]+(?=\s*(?:export\s+)?{KEY}\s*=|\s*$)", text.strip()):
        if not part.strip():
            continue
        m = re.fullmatch(rf"\s*(?:export\s+)?({KEY})\s*=(.*)", part, re.S)
        if not m:
            return None
        out[m[1]] = m[2].strip().strip("\"'")
    return out


# ---------- config.py / .env ----------
def py_vars(src):
    """[(key, value, node or None)]; node is set for hardcoded literals."""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    body = list(tree.body)
    for n in tree.body:
        if isinstance(n, ast.ClassDef):
            body += n.body
    found = []
    for n in body:
        if not (isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value):
            continue
        target = n.targets[0] if isinstance(n, ast.Assign) else n.target
        if not (isinstance(target, ast.Name) and target.id.isupper()):
            continue
        env_call = None
        for c in ast.walk(n.value):
            if isinstance(c, ast.Call) and c.args and isinstance(c.args[0], ast.Constant):
                fn = ast.unparse(c.func)
                if fn.endswith("getenv") or fn.endswith("environ.get"):
                    env_call = c
            elif isinstance(c, ast.Subscript) and ast.unparse(c.value).endswith("environ") \
                    and isinstance(c.slice, ast.Constant):
                found.append((c.slice.value, "", None))
                env_call = False
        if env_call:
            default = env_call.args[1] if len(env_call.args) > 1 else None
            value = default.value if isinstance(default, ast.Constant) else ""
            found.append((env_call.args[0].value, str(value), None))
        elif env_call is None:
            try:
                found.append((target.id, str(ast.literal_eval(n.value)), n.value))
            except ValueError:
                pass
    return found


def detect(path):
    found = {}
    cfg = path / "config.py"
    if cfg.exists():
        for k, v, _ in py_vars(cfg.read_text(errors="replace")):
            found[k] = v
    for f in ENV_FILES:
        if (path / f).exists():
            for line in (path / f).read_text(errors="replace").splitlines():
                m = re.fullmatch(rf"\s*(?:export\s+)?({KEY})\s*=(.*)", line)
                if m:
                    found[m[1]] = m[2].strip().strip("\"'")
    return found


def apply_vars(path, values):
    """Write user values over config files, so hardcoded settings change too."""
    for f in ENV_FILES:
        file = path / f
        if not file.exists():
            continue
        lines = file.read_text(errors="replace").splitlines()
        for i, line in enumerate(lines):
            key = line.split("=")[0].replace("export ", "").strip()
            if "=" in line and key in values:
                lines[i] = f"{key}={values[key]}"
        file.write_text("\n".join(lines) + "\n")
    cfg = path / "config.py"
    if not cfg.exists():
        return
    src = cfg.read_text(errors="replace")
    lines = src.encode().splitlines(keepends=True)
    nodes = [(k, n) for k, _, n in py_vars(src) if n is not None and k in values]
    for key, node in sorted(nodes, key=lambda x: x[1].lineno, reverse=True):
        old, new = ast.literal_eval(node), values[key]
        if isinstance(old, str):
            lit = repr(new)
        elif isinstance(old, (list, tuple, set)):
            items = [x.strip() for x in new.strip("[](){}").split(",") if x.strip()]
            items = [int(x) if re.fullmatch(r"-?\d+", x) else x.strip("\"'") for x in items]
            lit = repr(type(old)(items))
        else:
            try:
                lit = repr(ast.literal_eval(new))
            except (ValueError, SyntaxError):
                lit = repr(new)
        a, b = node.lineno - 1, node.end_lineno - 1
        joined = lines[a][:node.col_offset] + lit.encode() + lines[b][node.end_col_offset:]
        lines[a:b + 1] = [joined]
    cfg.write_bytes(b"".join(lines))


# ---------- source ----------
async def sh(*cmd, cwd=None, env=None):
    p = await asyncio.create_subprocess_exec(
        *cmd, cwd=cwd, env=env, start_new_session=True,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), 600)
    except asyncio.TimeoutError:
        os.killpg(p.pid, signal.SIGKILL)
        raise RuntimeError("Timeout (10 min)")
    out = out.decode(errors="replace")
    if p.returncode:
        raise RuntimeError(out[-1500:])
    return out


async def git(doc, *args, cwd=None):
    env = {"PATH": os.environ["PATH"], "GIT_TERMINAL_PROMPT": "0"}
    if doc.get("token"):  # PAT is never written to .git/config
        auth = base64.b64encode(f"x-access-token:{dec(doc['token'])}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="http.extraHeader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {auth}")
    return await sh("git", *args, cwd=cwd, env=env)


async def branches(doc):
    out = await git(doc, "ls-remote", "--heads", doc["repo"])
    return [l.split("refs/heads/", 1)[1] for l in out.splitlines() if "refs/heads/" in l]


def unpack(path, filename, data):
    """Save an uploaded file or zip into path."""
    path.mkdir(parents=True, exist_ok=True)
    if not filename.lower().endswith(".zip"):
        (path / Path(filename).name).write_bytes(data)
        return
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 100_000_000:
            raise RuntimeError("Zip too thicc (max 100 MB)")
        files = [i for i in z.infolist() if not i.is_dir()]
        tops = {i.filename.split("/")[0] for i in files}
        strip = len(tops) == 1 and all("/" in i.filename for i in files)
        for i in files:
            rel = i.filename.split("/", 1)[1] if strip else i.filename
            dest = (path / rel).resolve()
            if not dest.is_relative_to(path.resolve()):
                raise RuntimeError("Unsafe zip")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(i))


async def fetch(doc, update=False):
    path = ROOT / doc["_id"]
    if doc.get("repo"):
        if not (path / ".git").exists():
            shutil.rmtree(path, ignore_errors=True)
            branch = ["--branch", doc["branch"]] if doc.get("branch") else []
            await git(doc, "clone", "--depth=1", *branch, doc["repo"], str(path))
        elif update:
            await git(doc, "fetch", "--depth=1", "origin", doc.get("branch") or "HEAD", cwd=path)
            await git(doc, "reset", "--hard", "FETCH_HEAD", cwd=path)
    elif update or not path.exists():
        for f in doc.get("files", []):
            unpack(path, f["name"], f["data"])
    return path


async def commit(doc):
    try:
        return (await git(doc, "log", "-1", "--format=%h  %s", cwd=ROOT / doc["_id"])).strip()
    except (RuntimeError, OSError):
        return ""


# ---------- process ----------
async def stop(name):
    p = procs.pop(name, None)
    if not p or p.returncode is not None:
        return
    try:
        os.killpg(p.pid, signal.SIGCONT)  # a paused process cannot exit
        os.killpg(p.pid, signal.SIGTERM)
        await asyncio.wait_for(p.wait(), 10)
    except asyncio.TimeoutError:
        os.killpg(p.pid, signal.SIGKILL)
        await p.wait()
    except ProcessLookupError:
        pass


def pause(name, on):
    p = procs[name]
    os.killpg(p.pid, signal.SIGSTOP if on else signal.SIGCONT)
    p.paused = on


async def start(name, update=False):
    doc = await db.find_one({"_id": name})
    path = await fetch(doc, update)
    venv = path / ".venv"
    py, req, ready = str(venv / "bin/python"), path / "requirements.txt", venv / ".ready"
    digest = hashlib.sha256(req.read_bytes() if req.exists() else b"").hexdigest()
    if not ready.exists() or ready.read_text() != digest:
        await sh(sys.executable, "-m", "venv", str(venv))
        if req.exists():
            await sh(py, "-m", "pip", "install", "--no-cache-dir", "-r", "requirements.txt", cwd=path)
        ready.write_text(digest)
    values = {k: dec(v) for k, v in doc.get("env", {}).items()}
    await stop(name)
    apply_vars(path, values)
    env = {"PATH": f"{venv / 'bin'}:{os.environ['PATH']}", "HOME": str(path),
           "PYTHONUNBUFFERED": "1", **values}
    log = path / "hostgram.log"
    mode = "wb" if log.exists() and log.stat().st_size > 2_000_000 else "ab"
    with open(log, mode) as out:
        p = await asyncio.create_subprocess_exec(
            "bash", "-c", doc["cmd"], cwd=path, env=env,
            stdout=out, stderr=out, start_new_session=True)
    p.paused = False
    procs[name], since[name] = p, time.time()
    await db.update_one({"_id": name}, {"$set": {"on": True, "paused": False}})
    return p


def tail(name, size=3000):
    f = ROOT / name / "hostgram.log"
    if not f.exists():
        return ""
    with open(f, "rb") as fh:
        fh.seek(max(0, f.stat().st_size - size))
        return fh.read().decode(errors="replace")
