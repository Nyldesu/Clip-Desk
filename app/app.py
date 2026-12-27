"""Clip Desk: a private clipping app that runs only on this computer."""
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from pathlib import Path

from flask import Flask, Response, abort, jsonify, request, send_file

import engine as E

VERSION = "2.2.0"
HERE = Path(__file__).resolve().parent
DATA = E.DATA
PROJECTS = DATA / "projects"
PROJECTS.mkdir(parents=True, exist_ok=True)
SETTINGS = DATA / "settings.json"
LOCAL_URL = os.environ.get("CLIPDESK_OLLAMA", E.LOCAL_URL)
PORT = int(os.environ.get("CLIPDESK_PORT", "8765"))
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".ts", ".wmv", ".flv", ".mpg", ".mpeg"}
CAPTIONS = ("pop", "punch", "clean", "none")
FRAMINGS = ("auto", "crop", "wide", "split")

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = None
lock = threading.RLock()
projects = {}
tasks = queue.PriorityQueue()
seq = iter(range(10 ** 12))
now = {"project": None, "clip": None, "what": "", "p": 0.0, "skip": False}


def default_settings():
    return {"provider": "none", "key": "", "model": "claude-sonnet-5-6", "url": "http://localhost:11434/v1",
            "local_model": E.LOCAL_MODEL, "theme": "auto", "out": "", "graphics": True,
            "ask": True, "last_out": ""}


def settings():
    try:
        return {**default_settings(), **json.loads(SETTINGS.read_text("utf-8"))}
    except (OSError, ValueError):
        return default_settings()


def keep_settings(**new):
    with lock:
        t = SETTINGS.with_suffix(".tmp")
        t.write_text(json.dumps({**settings(), **new}), encoding="utf-8")
        os.replace(t, SETTINGS)


def ai_config():
    """The AI model in use, or None. Models in Ollama are always reached the way that suits a slow PC."""
    s = settings()
    if s["provider"] == "local":
        return {**s, "model": s["local_model"], "url": LOCAL_URL}
    if s["provider"] == "other" and re.match(r"http://(localhost|127\.0\.0\.1):11434\b", s["url"]):
        return {**s, "provider": "local", "url": LOCAL_URL}
    return s if s["provider"] != "none" else None


def clean_look(d, base):
    """Keep only valid caption and heading choices, falling back to what was there."""
    out = {k: base.get(k, v) for k, v in {**E.LOOK, **E.HEAD}.items()}
    font = lambda v: isinstance(v, str) and v in E.FONTS
    within = lambda lo, hi: lambda v: type(v) in (int, float) and lo <= v <= hi
    ok = {"captions": lambda v: v in CAPTIONS, "font": font, "anim": lambda v: v in E.ANIMATIONS,
          "color": is_color, "hot": is_color, "size": within(50, 200), "pos": within(-1, 100),
          "head": lambda v: isinstance(v, str) and len(v) <= 300, "head_font": font, "head_color": is_color,
          "head_size": within(50, 200), "head_pos": within(0, 100), "head_box": lambda v: v in ("outline", "box"),
          "head_align": lambda v: v in ("left", "center", "right"), "head_time": lambda v: v in ("all", "start")}
    for k, good in ok.items():
        if k in d and good(d[k]):
            out[k] = d[k]
    return out


def only(look, keys):
    return {k: look[k] for k in keys}


def is_color(v):
    return isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) is not None


def saved_look():
    return clean_look(settings().get("look", {}), {})


def save_look(look):
    """Remembered for the next video. A heading's words belong to one video, so only its style is kept."""
    keep_settings(look={**look, "head": ""})


def save(p):
    with lock:
        f = PROJECTS / p["id"] / "project.json"
        t = f.with_suffix(".tmp")
        t.write_text(json.dumps(p), encoding="utf-8")
        for _ in range(5):                 # antivirus can briefly hold the file on Windows
            try:
                os.replace(t, f)
                return
            except PermissionError:
                time.sleep(.1)


def load_all():
    for f in PROJECTS.glob("*/project.json"):
        if f.parent.name in projects:
            continue
        try:
            p = json.loads(f.read_text("utf-8"))
        except ValueError:
            continue
        if p["status"] in ("waiting", "working"):
            p.update(status="failed", error="The app was closed before this finished. Start it again.")
        old = {"font": "poppins", "color": "#ffffff", "hot": "#ffe14d", "anim": "none"}   # made before looks existed
        new = {**E.LOOK, **E.HEAD, **old}
        p["options"] = {**new, **p["options"]}
        for c in p.get("clips", []):
            if c.pop("show_title", False):         # the old on-screen title is now a heading
                c.update(head=c["title"], head_color="#1d1d1f", head_box="box", head_size=68, head_time="start")
            for k, v in new.items():
                c.setdefault(k, v)
            for k in ("preview", "export"):
                if c[k] in ("waiting", "working"):
                    c[k] = "none"
        projects[p["id"]] = p


# ---------------------------------------------------------------- work, one thing at a time

def add(priority, fn, *a):
    tasks.put((priority, next(seq), fn, a))


def worker():
    while True:
        _, _, fn, a = tasks.get()
        try:
            fn(*a)
        except Exception:
            traceback.print_exc()
        finally:
            now.update(project=None, clip=None, what="", p=0.0, skip=False)


def step(what, base=0.0, span=1.0):
    now["what"] = what

    def set_p(v):
        now["p"] = round(base + span * max(0.0, min(1.0, v)), 4)
    set_p(0)
    return set_p


def analyse(pid):
    p = projects.get(pid)
    if not p or p["status"] != "waiting":
        return
    p.update(status="working", error="", note="", skip=False)
    now.update(project=pid)
    stop = lambda: p.get("cancel", False)
    folder = PROJECTS / pid
    try:
        src = p["path"]
        if not Path(src).exists():
            raise E.ClipError("The video file has been moved or deleted.")
        info = p["info"]
        words_file = folder / "words.json"
        if not words_file.exists():
            db, words, react = [-90.0], [], None
            if info["audio"]:
                if not E.model_ready():
                    E.download_model(step("Downloading the speech model (first time only, about 490 MB)"), stop)
                step("Reading the sound")
                pcm = E.read_audio(src)
                db = [round(float(x), 1) for x in E.loudness(pcm)]
                words = E.transcribe(pcm, step("Writing down every word", 0, .65), stop)
                react = E.find_reactions(pcm, step("Listening for laughter and cheering", .65, .05), stop)
                del pcm
            move, faces = E.scan_picture(src, info, step("Looking at the picture", .7, .25), stop)
            (folder / "sound.json").write_text(json.dumps({"db": db, "move": move, "faces": faces, "react": react}))
            words_file.write_text(json.dumps(words), encoding="utf-8")
        words = json.loads(words_file.read_text("utf-8"))
        snd = json.loads((folder / "sound.json").read_text())
        if "react" not in snd and info["audio"]:         # listened to by an older version
            pcm = E.read_audio(src)
            snd["react"] = E.find_reactions(pcm, step("Listening for laughter and cheering", .9, .05), stop)
            del pcm
            (folder / "sound.json").write_text(json.dumps(snd))
        react = snd.get("react")
        db = E.np.array(snd["db"])
        opt = p["options"]
        kind = opt["type"] if opt["type"] != "auto" else E.guess_type(words, snd["faces"], snd["move"], info)
        p["kind"] = kind
        count = opt["count"] or max(3, min(12, round(info["duration"] / 100)))
        ai, cfg = None, ai_config() if opt.get("ai", True) else None
        if cfg and words and info["duration"] > E.LENGTHS[opt["length"]][0] * 1.2:
            def tell(part, parts, left):
                more = f", part {part + 1} of {parts}" if parts > 1 else ""
                if left:
                    more += f", about {max(1, round(left / 60))} min left"
                step("The AI model is reading the transcript" + more)(part / parts)
                now["skip"] = True
            ai, bad = E.ai_picks(cfg, words, db, kind, opt["length"], count, tell,
                                 lambda: stop() or p.get("skip", False), react)
            now["skip"] = False
            if stop():
                raise E.Cancelled
            if bad:
                where = "Check that Ollama is open" if cfg["provider"] == "local" else "Check the key and model"
                p["note"] = (("The AI model stopped part-way, so some picks use the built-in scoring. " if ai else
                              "The AI model couldn't be used, so these picks use the built-in scoring. ")
                             + f"{where} in Settings. ({str(bad)[:140]})")
            elif not ai and not p.get("skip"):
                p["note"] = "The AI model didn't suggest any usable clips, so these picks use the built-in scoring."
        step("Choosing moments", .99, 0)
        clips = E.pick_moments(words, db, snd["move"], info, kind, opt["length"], count, ai, react)
        k = max(1, len(db) // 600)
        wave = [float(db[i:i + k].max()) for i in range(0, len(db), k)]
        lo, hi = E.np.percentile(wave, 5), max(wave)
        p["wave"] = [round(max(0.02, min(1, (v - lo) / max(6, hi - lo))), 2) for v in wave]
        with lock:
            p["clips"] = [{"id": secrets.token_hex(4), **c, **clean_look(opt, {}), "framing": "auto",
                           "keep": True, "preview": "waiting", "export": "none", "rev": 1,
                           "error": "", "file": ""} for c in clips]
            p["status"] = "ready"
        for n, c in enumerate(p["clips"]):
            add(5, make, pid, c["id"], True)
    except E.Cancelled:
        p.update(status="failed", error="Stopped.")
    except E.ClipError as e:
        p.update(status="failed", error=str(e))
    except Exception as e:
        traceback.print_exc()
        p.update(status="failed", error=f"Something went wrong: {e}")
    p["cancel"] = False
    save(p)


def find_clip(p, cid):
    return next((c for c in p.get("clips", []) if c["id"] == cid), None)


def slug(t, n=60):
    t = re.sub(r"[^\w\s.-]", "", t).strip(" .")
    return re.sub(r"\s+", " ", t)[:n].strip(" .") or "clip"


def out_folder(p):
    d = out_base() / f"{slug(Path(p['path']).stem)} {p['id'][:4]}"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise E.ClipError(f"Clips can't be saved in {d.parent}. Choose another folder in Settings, Media and saving.")
    return d


def out_base():
    return Path(settings()["out"] or os.environ.get("CLIPDESK_OUT") or Path.home() / "Videos" / "Clip Desk")


def writable(folder):
    """The folder as a path, once it's certain files can be saved there."""
    d = Path(folder)
    try:
        if not d.is_absolute():
            raise OSError
        d.mkdir(parents=True, exist_ok=True)
        t = d / f".clipdesk-{secrets.token_hex(4)}"
        t.write_text("")
        t.unlink()
    except OSError:
        raise E.ClipError("Clip Desk can't save files in that folder. Choose another one.")
    return d


def chosen(p, d):
    """The folder picked for this save, remembered for next time. Empty means the usual clips folder."""
    to = str(d.get("to") or "").strip()
    if to:
        to = str(writable(to))
        keep_settings(last_out=to)
    p["to"] = to
    return to


def make(pid, cid, preview):
    p = projects.get(pid)
    c = p and find_clip(p, cid)
    key = "preview" if preview else "export"
    if not c or c[key] != "waiting":
        return
    c[key], c["error"] = "working", ""
    now.update(project=pid, clip=cid)
    snap = dict(c)
    gone = lambda: pid not in projects or find_clip(p, cid) is not c or (preview and c["rev"] != snap["rev"])
    work = PROJECTS / pid / "clips" / cid
    work.mkdir(parents=True, exist_ok=True)
    try:
        if not Path(p["path"]).exists():
            raise E.ClipError("The video file has been moved or deleted.")
        words = json.loads((PROJECTS / pid / "words.json").read_text("utf-8"))
        what = "Making the preview" if preview else "Saving the clip"
        pf, tag = work / "plan.json", [snap["start"], snap["end"], p["kind"]]
        plan = json.loads(pf.read_text()) if pf.exists() else {}
        if plan.get("tag") != tag:
            step(what, 0, .3)
            plan = {**E.plan_framing(p["path"], p["info"], snap["start"], snap["end"], p["kind"], gone), "tag": tag}
            pf.write_text(json.dumps(plan))
        if preview:
            out = work / f"preview{snap['rev']}.mp4"
        else:
            n = [x["id"] for x in p["clips"]].index(cid) + 1
            name, old = f"{n:02d} {slug(snap['title'])}", c.get("file")
            if snap.get("to"):             # a folder the person chose, so never replace a file that isn't this clip's
                d, k = Path(snap["to"]), 2
                out = d / f"{name}.mp4"
                while out.exists() and str(out) != old:
                    out, k = d / f"{name} ({k}).mp4", k + 1
            else:
                out = out_folder(p) / f"{name}.mp4"
        E.render(p["path"], p["info"], snap, words, plan, out, work, preview, step(what, .3, .7), gone)
        if preview:
            for f in work.glob("preview*.mp4"):
                if f != out:
                    try:
                        f.unlink()
                    except OSError:
                        pass               # still playing in the browser
            c["ready_rev"] = snap["rev"]
        else:
            if old and Path(old) != out and Path(old).parent == out.parent:       # renamed since it was last saved
                Path(old).unlink(missing_ok=True)
            c["file"], c["file_rev"] = str(out), snap["rev"]
        c[key] = "done" if c["rev"] == snap["rev"] or not preview else c[key]
    except E.Cancelled:
        return                             # changed or deleted meanwhile; a newer job follows
    except E.ClipError as e:
        c[key], c["error"] = "failed", str(e)
    except Exception as e:
        if gone():
            return
        traceback.print_exc()
        c[key], c["error"] = "failed", f"Something went wrong: {e}"
    if pid in projects:
        save(p)


# ---------------------------------------------------------------- web

@app.before_request
def guard():
    """Only this computer's own page may use the app."""
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    if request.method != "GET" and request.headers.get("X-Clip-Desk") != "1":
        abort(403)


@app.errorhandler(E.ClipError)
def show(e):
    return jsonify(error=str(e)), 400


def project(pid):
    return projects.get(pid) or abort(404)


@app.get("/")
def home():
    return send_file(HERE / "web" / "index.html", max_age=0)


@app.get("/emoji")
def emoji_names():
    return jsonify(E.EMOJI)


@app.get("/emoji/<name>")
def emoji(name):
    if name not in E.EMOJI:
        abort(404)
    with zipfile.ZipFile(E.EMOJI_ZIP) as z:
        return Response(z.read(name + ".png"), mimetype="image/png", headers={"Cache-Control": "max-age=604800"})


@app.get("/font/<name>")
def font(name):
    if name not in ("ui.woff2", "ui-ext.woff2", *(f["file"] for f in E.FONTS.values())):
        abort(404)
    return send_file(E.ASSETS / name, max_age=86400)


@app.get("/state")
def state():
    cur = request.args.get("project")
    with lock:
        lst = sorted(projects.values(), key=lambda p: -p["created"])
        return jsonify(now=now, ai=settings()["provider"], theme=settings()["theme"],
                       getting=[{"id": k, "p": v["p"]} for k, v in pulls.items() if v["on"]], projects=[{k: p[k] for k in ("id", "name", "status", "created")} for p in lst],
                       project={k: v for k, v in projects[cur].items() if k != "path"} if cur in projects else None)


@app.get("/words/<pid>")
def words(pid):
    project(pid)
    f = PROJECTS / pid / "words.json"
    return send_file(f, max_age=0) if f.exists() else jsonify([])


@app.get("/preview/<pid>/<cid>/<int:rev>")
def preview(pid, cid, rev):
    if not find_clip(project(pid), cid):
        abort(404)
    f = PROJECTS / pid / "clips" / cid / f"preview{rev}.mp4"
    return send_file(f, conditional=True, max_age=3600) if f.exists() else abort(404)


def create(path, copied=False):
    path = Path(path)
    info = E.probe(path)
    if info["duration"] < 3:
        raise E.ClipError("This video is shorter than 3 seconds, so there's nothing to clip.")
    pid = path.parent.name if copied else secrets.token_hex(6)
    (PROJECTS / pid).mkdir(exist_ok=True)
    p = {"id": pid, "name": path.name, "path": str(path), "info": info, "created": time.time(), "status": "new",
         "error": "", "note": "", "clips": [], "options": {"type": "auto", "length": "short", "count": 0, **saved_look()}}
    projects[pid] = p
    save(p)
    return jsonify(id=pid)


PICKER = """
import tkinter as tk
from tkinter import filedialog
r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True)
import sys; sys.stdout.reconfigure(encoding='utf-8')
print(filedialog.askopenfilename(parent=r, title='Choose a video', filetypes=[
 ('Videos', '*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.mts *.ts *.wmv *.flv *.mpg *.mpeg'), ('All files', '*.*')]))
"""


@app.post("/pick")
def pick():
    exe = sys.executable
    r = subprocess.run([exe, "-c", PICKER], capture_output=True, text=True, encoding="utf-8",
                       creationflags=E.NO_WINDOW)
    if r.returncode:
        return jsonify(fallback=True)
    f = r.stdout.strip()
    return create(f) if f else jsonify(id=None)


@app.post("/open")
def open_path():
    """A video chosen in the Windows file picker."""
    path = Path(str(request.get_json().get("path", "")))
    if not path.is_file():
        raise E.ClipError("That file can't be found.")
    return create(path)


@app.put("/upload")
def upload():
    name = Path(request.args.get("name", "video.mp4").replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name) or "video.mp4"
    if Path(name).suffix.lower() not in VIDEO_EXT:
        raise E.ClipError("That isn't a video file. Use MP4, MOV, MKV, WebM or AVI.")
    d = PROJECTS / secrets.token_hex(6)
    d.mkdir()
    try:
        with open(d / name, "wb") as f:
            shutil.copyfileobj(request.stream, f, 1 << 20)
        return create(d / name, copied=True)
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise


@app.post("/project/<pid>/start")
def start(pid):
    p, o = project(pid), request.get_json()
    if p["status"] in ("waiting", "working"):
        return jsonify(ok=True)
    if o["type"] not in ("auto", *E.TYPES) or o["length"] not in E.LENGTHS:
        abort(400)
    with lock:
        p["options"] = {"type": o["type"], "length": o["length"], **clean_look(o, p["options"]),
                        "ai": bool(o.get("ai", True)), "count": max(0, min(30, int(o["count"])))}
        p.update(status="waiting", clips=[], error="", note="", cancel=False)
        save_look(clean_look(p["options"], {}))
    shutil.rmtree(PROJECTS / pid / "clips", ignore_errors=True)
    add(1, analyse, pid)
    return jsonify(ok=True)


@app.post("/project/<pid>/stop")
def stop(pid):
    p = project(pid)
    if p["status"] == "waiting":
        p.update(status="failed", error="Stopped.")
    elif p["status"] == "working":
        p["cancel"] = True
    return jsonify(ok=True)


@app.post("/project/<pid>/skip-ai")
def skip_ai(pid):
    project(pid)["skip"] = True
    return jsonify(ok=True)


@app.post("/project/<pid>/clip/<cid>")
def edit(pid, cid):
    p, d = project(pid), request.get_json()
    c = find_clip(p, cid) or abort(404)
    with lock:
        if "keep" in d:
            c["keep"] = bool(d["keep"])
        look = {}
        if "start" in d or "end" in d:
            a, b = float(d.get("start", c["start"])), float(d.get("end", c["end"]))
            a, b = max(0, a), min(p["info"]["duration"], b)
            if not 2 <= b - a <= 180:
                raise E.ClipError("A clip can run from 2 seconds to 3 minutes.")
            look.update(start=round(a, 2), end=round(b, 2))
        look.update(clean_look(d, c))
        if d.get("framing") in FRAMINGS:
            look["framing"] = d["framing"]
        if "title" in d and str(d["title"]).strip():
            c["title"] = str(d["title"]).strip()[:80]
        if any(c[k] != v for k, v in look.items()):
            c.update(look)
            refresh(p, c)
        save(p)
    return jsonify(ok=True)


@app.post("/project/<pid>/clip/<cid>/share-<what>")
def share(pid, cid, what):
    """Use one clip's captions or heading on every clip, and its look for the next video."""
    p = project(pid)
    c0 = find_clip(p, cid) or abort(404)
    look = only(c0, {"look": E.LOOK, "heading": E.HEAD}.get(what) or abort(404))
    with lock:
        p["options"].update(look)
        save_look(clean_look(look, saved_look()))
        for c in p["clips"]:
            if any(c[k] != v for k, v in look.items()):
                c.update(look)
                refresh(p, c)
        save(p)
    return jsonify(ok=True)


def refresh(p, c):
    c["rev"] += 1
    c["preview"] = "waiting"
    add(2, make, p["id"], c["id"], True)


@app.post("/project/<pid>/word/<int:i>")
def fix_word(pid, i):
    p = project(pid)
    f = PROJECTS / pid / "words.json"
    with lock:
        ws = json.loads(f.read_text("utf-8"))
        if i >= len(ws):
            abort(404)
        ws[i]["t"] = str(request.get_json()["text"]).strip()[:60]
        f.write_text(json.dumps(ws), encoding="utf-8")
        for c in p["clips"]:
            if c["start"] - .05 <= ws[i]["s"] < c["end"] and c["captions"] != "none":
                refresh(p, c)
        save(p)
    return jsonify(ok=True)


@app.post("/project/<pid>/export")
def export(pid):
    p = project(pid)
    d = request.get_json()
    ids, n = d.get("clips"), 0
    if not any(c["id"] in ids if ids else c["keep"] for c in p["clips"]):
        raise E.ClipError("Keep at least one clip first.")
    to = chosen(p, d)
    with lock:
        for c in p["clips"]:
            if (c["id"] in ids if ids else c["keep"]) and c["export"] not in ("waiting", "working"):
                c.update(export="waiting", to=to)
                add(3, make, pid, c["id"], False)
                n += 1
        save(p)
    return jsonify(ok=True, clips=n)


@app.post("/project/<pid>/premiere")
def premiere(pid):
    p = project(pid)
    keep = [c for c in p["clips"] if c["keep"]]
    if not keep:
        raise E.ClipError("Keep at least one clip first.")
    to = chosen(p, request.get_json())
    d = Path(to) if to else out_folder(p)
    save(p)
    ws = json.loads((PROJECTS / pid / "words.json").read_text("utf-8"))
    xml = d / (f"{slug(Path(p['path']).stem)} Premiere cut points.xml" if to else "Premiere cut points.xml")
    E.premiere_xml(p["path"], p["info"], keep, xml)
    for n, c in enumerate(keep, 1):
        E.write_srt(d / f"{n:02d} {slug(c['title'])}.srt", ws, c["start"], c["end"])
    reveal(d)
    return jsonify(folder=str(d))


def reveal(d):
    try:
        if sys.platform == "win32":
            os.startfile(d)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(d)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


@app.post("/project/<pid>/folder")
def folder(pid):
    p = project(pid)
    d = Path(p["to"]) if p.get("to") and Path(p["to"]).is_dir() else out_folder(p)
    reveal(d)
    return jsonify(folder=str(d))


@app.delete("/project/<pid>")
def remove(pid):
    p = project(pid)
    p["cancel"] = True
    with lock:
        projects.pop(pid)
    for _ in range(20):                    # let a running job let go of its files
        if now["project"] != pid:
            break
        time.sleep(.25)
    shutil.rmtree(PROJECTS / pid, ignore_errors=True)
    return jsonify(ok=True)


@app.get("/settings")
def get_settings():
    s = settings()
    return jsonify({**s, "key": "", "has_key": bool(s["key"]), "saves_with": E.ENCODERS[E.encoder()][0],
                    "out": str(out_base()), "own_out": bool(s["out"]), "version": VERSION})


@app.post("/settings")
def set_settings():
    """How clips are chosen."""
    d, s = request.get_json(), settings()
    if d["provider"] not in ("none", "local", "claude", "other"):
        abort(400)
    new = {"provider": d["provider"]}
    model = str(d.get("model", "")).strip()
    if d["provider"] != "none" and not model:
        raise E.ClipError("Add the model's name.")
    if d["provider"] == "local":
        new["local_model"] = model
    elif d["provider"] != "none":
        new.update(model=model, url=str(d.get("url", "")).strip(), key=str(d.get("key") or s["key"]).strip())
        if d["provider"] == "claude":
            if not new["key"]:
                raise E.ClipError("Add your Claude API key, or choose built-in scoring.")
            if not os.environ.get("CLIPDESK_TEST"):
                new["url"] = ""
        elif not re.match(r"https?://", new["url"]):
            raise E.ClipError("The address should start with http:// or https://")
    keep_settings(**new)
    return jsonify(ok=True)


@app.post("/prefs")
def set_prefs():
    d, new = request.get_json(), {}
    if d.get("theme") in ("auto", "light", "dark"):
        new["theme"] = d["theme"]
    if "graphics" in d:
        new["graphics"] = E.use_graphics = bool(d["graphics"])
    if "out" in d:
        out = str(d["out"]).strip()
        new["out"] = str(writable(out)) if out else ""
    if "ask" in d:
        new["ask"] = bool(d["ask"])
    keep_settings(**new)
    return jsonify(ok=True)


# ---------------------------------------------------------------- models

SPEECH = "speech"
QWEN = {"qwen3.5:2b": ("Qwen 3.5 2B", 2.7, "Quicker, but judges less well"),
        "qwen3.5:4b": ("Qwen 3.5 4B", 3.3, "Best fit for 16 GB of memory and no graphics card"),
        "qwen3.5:9b": ("Qwen 3.5 9B", 6.6, "Judges better, but slow without a graphics card")}
pulls = {}                                            # downloads by model: on, text, p, stop


def ollama_app():
    f = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"
    return f if sys.platform == "win32" and f.exists() else None


@app.get("/models")
def models():
    have, chosen = E.local_models(LOCAL_URL), settings()
    names = [*QWEN, *(n for n in have or {} if n not in QWEN), *(n for n in pulls if n != SPEECH and n not in QWEN)]
    rows = []
    for n in dict.fromkeys(names):
        label, gb, note = QWEN.get(n, (n, round((have or {}).get(n, 0) / 1e9, 1), "Added by you in Ollama"))
        rows.append({"id": n, "label": label, "gb": gb, "note": note, "ready": n in (have or {}),
                     "used": chosen["provider"] == "local" and chosen["local_model"] == n, "pull": pulls.get(n)})
    return jsonify(speech={"id": SPEECH, "ready": E.model_ready(), "pull": pulls.get(SPEECH)},
                   ollama={"open": have is not None, "installed": have is not None or ollama_app() is not None}, local=rows)


@app.post("/models/get")
def get_model():
    name = str(request.get_json().get("id", "")).strip()
    if not re.fullmatch(r"[\w.:/-]{1,100}", name):
        raise E.ClipError("That doesn't look like a model's name.")
    with lock:
        if pulls.get(name, {}).get("on"):
            return jsonify(ok=True)
        job = pulls[name] = {"on": True, "p": 0.0, "text": "Starting the download", "stop": False}

    def share(v):
        job.update(p=v, text="Unpacking" if v >= .9 else f"Downloading, {round(v / .9 * 100)}%")

    def size(done, total):
        job.update(p=done / total, text=f"Downloading, {done / 1e9:.1f} of {total / 1e9:.1f} GB")

    def run():
        try:
            if name == SPEECH:
                E.download_model(share, lambda: job["stop"])
            else:
                E.local_download(LOCAL_URL, name, size, lambda: job["stop"])
            job["text"] = ""
        except E.Cancelled:
            job["text"] = "Stopped. The next download carries on from here."
        except Exception as e:
            job["text"] = f"The download stopped. Try again to carry on from here. ({str(e)[:160]})"
        job["on"] = False
    threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)


@app.post("/models/stop")
def stop_model():
    if job := pulls.get(request.get_json().get("id")):
        job["stop"] = True
    return jsonify(ok=True)


@app.post("/models/remove")
def remove_model():
    name = request.get_json().get("id")
    if pulls.get(name, {}).get("on"):
        raise E.ClipError("Stop the download first.")
    if any(p["status"] == "working" for p in projects.values()):
        raise E.ClipError("A video is being read. Wait for it to finish, then remove the model.")
    try:
        if name == SPEECH:
            E.remove_model()
        else:
            E.local_remove(LOCAL_URL, name)
    except (OSError, E.AIError) as e:
        raise E.ClipError(f"The model couldn't be removed. Close and reopen Clip Desk, then try again. ({e})")
    pulls.pop(name, None)
    return jsonify(ok=True)


@app.post("/models/open-ollama")
def open_ollama():
    f = ollama_app()
    if not f:
        raise E.ClipError("Ollama isn't installed yet.")
    os.startfile(f)
    return jsonify(ok=True)


# ---------------------------------------------------------------- storage

def weight(d):
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.exists() else 0


@app.get("/storage")
def storage():
    with lock:
        ps = [(p["id"], p["name"]) for p in projects.values()]
    return jsonify(models=weight(E.MODELS), folder=str(DATA),
                   videos=sorted(({"id": i, "name": n, "size": weight(PROJECTS / i)} for i, n in ps),
                                 key=lambda v: -v["size"]))


@app.post("/storage/folder")
def storage_folder():
    reveal(DATA)
    return jsonify(ok=True)


@app.post("/bring-over")
def bring_over():
    """Copy videos, settings and the speech model from another Clip Desk folder, such as the zip version's."""
    f = Path(str(request.get_json().get("folder", "")).strip() or ".")
    old = next((d for d in (f / "data", f / "Clip Desk" / "data", f)
                if f.is_absolute() and ((d / "projects").is_dir() and (d.name == "data" or (d / "settings.json").is_file()))), None)
    if not old:
        raise E.ClipError("That isn't a Clip Desk folder. Choose the one that has Clip Desk.exe and a data folder in it.")
    if old.resolve() == DATA.resolve():
        raise E.ClipError("That's the folder Clip Desk is already using.")
    n, part = 0, DATA / "bringing"
    try:
        for src in sorted((old / "projects").glob("*/project.json")):
            src, to = src.parent, PROJECTS / src.parent.name
            if to.exists():
                continue
            shutil.rmtree(part, ignore_errors=True)
            shutil.copytree(src, part, copy_function=shutil.copyfile)
            try:
                p = json.loads((part / "project.json").read_text("utf-8"))
                if Path(p["path"]).parent.name == src.name:      # a dropped-in video, kept inside the project
                    p["path"] = str(to / Path(p["path"]).name)
            except (ValueError, KeyError):
                continue
            (part / "project.json").write_text(json.dumps(p), encoding="utf-8")
            part.rename(to)
            n += 1
        model, mine = old / "models" / E.ASR_NAME, E.MODELS / E.ASR_NAME
        if (model / ".done").exists() and not mine.exists():
            shutil.rmtree(part, ignore_errors=True)
            shutil.copytree(model, part, copy_function=shutil.copyfile)
            E.MODELS.mkdir(parents=True, exist_ok=True)
            part.rename(mine)
    except OSError as e:
        raise E.ClipError(f"Not everything could be copied. Check that there's enough free space, then try again. ({e.strerror})")
    finally:
        shutil.rmtree(part, ignore_errors=True)
    try:
        s = json.loads((old / "settings.json").read_text("utf-8"))
        keep_settings(**{k: v for k, v in s.items() if k in default_settings() or k == "look"})
        E.use_graphics = bool(settings()["graphics"])
    except (OSError, ValueError):
        pass
    load_all()
    return jsonify(videos=n)


@app.get("/save-folder")
def save_folder():
    """Whether to ask where clips go, and the folder to start from."""
    s = settings()
    if s["last_out"] and Path(s["last_out"]).is_dir():
        return jsonify(ask=s["ask"], start=s["last_out"])
    try:
        out_base().mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return jsonify(ask=s["ask"], start=str(out_base()))


@app.post("/out-folder")
def open_out():
    d = out_base()
    d.mkdir(parents=True, exist_ok=True)
    reveal(d)
    return jsonify(ok=True)


if __name__ == "__main__":
    load_all()
    E.use_graphics = bool(settings()["graphics"])
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=E.encoder, daemon=True).start()     # find the video chip before it's needed
    from waitress import create_server
    address = f"http://127.0.0.1:{PORT}"
    try:
        server = create_server(app, host="127.0.0.1", port=PORT, threads=8,
                               max_request_body_size=200 << 30, channel_timeout=3600)
    except OSError:
        print("Clip Desk is already open. Opening it in your browser.")
        webbrowser.open(address)
        sys.exit()
    print(f"\n  Clip Desk is running at {address}\n  Keep this window open while you use it. Close it to quit.\n")
    if not os.environ.get("CLIPDESK_NO_BROWSER"):
        threading.Timer(1, webbrowser.open, [address]).start()
    server.run()
