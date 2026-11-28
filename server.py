import asyncio, json, os, re, shutil, tempfile, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote
import edge_tts

try:
    import tools
except Exception:  # інструменти відео необов'язкові
    tools = None
ACCESS_KEY = os.environ.get("ACCESS_KEY", "")  # якщо задано — потрібен для відео-інструментів
MAX_UPLOAD = 1024 * 1024 * 1024  # 1 ГБ

JOBS = {}  # id -> {status, error, path, name, dir, t}

def _gc_jobs():
    tmp = tempfile.gettempdir()
    for n in os.listdir(tmp):
        if n.startswith("fvup_") and time.time() - os.path.getmtime(os.path.join(tmp, n)) > 3600:
            shutil.rmtree(os.path.join(tmp, n), ignore_errors=True)
    for k, j in list(JOBS.items()):
        if time.time() - j['t'] > 1800:
            shutil.rmtree(j['dir'], ignore_errors=True); JOBS.pop(k, None)

ROOT = os.path.dirname(os.path.abspath(__file__))
_voices = None
ALLOWED = {"en-US", "de-DE", "fr-FR", "es-ES"}

CURATED = {
    "en-US": ["AvaMultilingual", "EmmaMultilingual", "BrianMultilingual", "Jenny", "Guy", "Aria"],
    "de-DE": ["SeraphinaMultilingual", "FlorianMultilingual", "Katja", "Conrad", "Amala", "Tanja", "Christoph"],
    "fr-FR": ["VivienneMultilingual", "RemyMultilingual", "Denise", "Henri", "Eloise"],
    "es-ES": ["Elvira", "Alvaro", "Ximena"],
}
# Голоси, яких немає у списку сервісу, але вони працюють
EXTRA = [
    {"id": "de-DE-SeraphinaMultilingualNeural", "lang": "de-DE", "gender": "Female"},
    {"id": "de-DE-FlorianMultilingualNeural", "lang": "de-DE", "gender": "Male"},
]

async def get_voices():
    global _voices
    if _voices is None:
        vs = await edge_tts.list_voices()
        pool = {v["ShortName"]: {"id": v["ShortName"], "lang": v["Locale"], "gender": v["Gender"]} for v in vs}
        for e in EXTRA:
            pool.setdefault(e["id"], e)
        out = []
        for lang, names in CURATED.items():
            for i, n in enumerate(names):
                v = pool.get(f"{lang}-{n}Neural")
                if v:
                    star = "Multilingual" in n
                    out.append({**v, "name": n.replace("Multilingual", "") + (" ★" if star else ""), "order": i})
        _voices = sorted(out, key=lambda v: (v["lang"], v["order"]))
    return _voices

async def _run(text, voice, rate, pitch):
    c = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz")
    out = bytearray()
    async for ch in c.stream():
        if ch["type"] == "audio":
            out += ch["data"]
    return bytes(out)

def split_text(text, limit=500):
    """Ділимо текст на шматки за реченнями, щоб озвучувати їх паралельно."""
    parts = re.split(r"(?<=[.!?…])\s+|\n+", text)
    chunks, cur = [], ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        while len(p) > limit:  # дуже довге речення ріжемо по пробілу
            cut = p.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            chunks.append(p[:cut]); p = p[cut:].strip()
        if len(cur) + len(p) + 1 <= limit:
            cur = f"{cur} {p}".strip()
        else:
            if cur: chunks.append(cur)
            cur = p
    if cur: chunks.append(cur)
    return chunks or [text]

async def _one(text, voice, rate, pitch):
    try:
        return await _run(text, voice, rate, pitch)
    except edge_tts.exceptions.NoAudioReceived:
        # Деякі голоси не підтримують зміну швидкості/тембру — пробуємо без неї
        if rate or pitch:
            return await _run(text, voice, 0, 0)
        raise

async def synth(text, voice, rate, pitch):
    chunks = split_text(text)
    if len(chunks) == 1:
        return await _one(chunks[0], voice, rate, pitch)
    sem = asyncio.Semaphore(6)
    async def work(c):
        async with sem:
            return await _one(c, voice, rate, pitch)
    return b"".join(await asyncio.gather(*(work(c) for c in chunks)))

class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, name, ctype="video/mp4"):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(os.path.getsize(path)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.send_header("X-Filename", quote(name))
        self.send_header("Access-Control-Expose-Headers", "X-Filename")
        self.end_headers()
        with open(path, "rb") as f:
            shutil.copyfileobj(f, self.wfile)

    def _authorized(self):
        return not ACCESS_KEY or self.headers.get("X-Key") == ACCESS_KEY

    def do_GET(self):
        p = urlparse(self.path)
        if p.path == "/api/voices":
            self._send(200, json.dumps(asyncio.run(get_voices())).encode(), "application/json")
        elif p.path == "/api/config":
            self._send(200, json.dumps({"video": tools is not None, "key": bool(ACCESS_KEY)}).encode(), "application/json")
        elif p.path in ("/api/job", "/api/result"):
            if not self._authorized():
                return self._send(401, "Невірний ключ доступу".encode(), "text/plain")
            j = JOBS.get(parse_qs(p.query).get("id", [""])[0])
            if not j:
                return self._send(404, "Завдання не знайдено (можливо, застаріло). Спробуйте ще раз".encode(), "text/plain")
            if p.path == "/api/job":
                self._send(200, json.dumps({"status": j["status"], "error": j.get("error", "")}).encode(), "application/json")
            elif j["status"] != "done":
                self._send(409, b"not ready", "text/plain")
            else:
                self._send_file(j["path"], j["name"])
        elif p.path in ("/", "/index.html"):
            self._send(200, open(os.path.join(ROOT, "index.html"), "rb").read(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        p = urlparse(self.path)
        if p.path == "/api/tts":
            try:
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                text = d["text"][:20000]
                audio = asyncio.run(synth(text, d["voice"], int(d.get("rate", 0)), int(d.get("pitch", 0))))
                self._send(200, audio, "audio/mpeg")
            except Exception as e:
                self._send(500, str(e).encode(), "text/plain")
        elif p.path == "/api/up":
            self._chunk(p)
        elif p.path in ("/api/dl", "/api/edit", "/api/uniq"):
            self._video(p)
        else:
            self._send(404, b"not found", "text/plain")

    def _chunk(self, p):
        if not self._authorized():
            return self._send(401, "Невірний ключ доступу".encode(), "text/plain")
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        uid = q.get("id", "")
        if not re.fullmatch(r"[0-9a-f]{32}", uid):
            return self._send(400, b"bad id", "text/plain")
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > 32 * 1024 * 1024:
            return self._send(400, b"bad chunk", "text/plain")
        d = os.path.join(tempfile.gettempdir(), "fvup_" + uid)
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "in.bin")
        first = q.get("i", "0") == "0"
        if not first and not os.path.exists(f):
            return self._send(400, b"upload lost", "text/plain")
        left = n
        with open(f, "wb" if first else "ab") as fh:
            while left > 0:
                c = self.rfile.read(min(1 << 20, left))
                if not c:
                    break
                fh.write(c); left -= len(c)
        if os.path.getsize(f) > MAX_UPLOAD:
            shutil.rmtree(d, ignore_errors=True)
            return self._send(400, "Файл завеликий (макс. 1 ГБ)".encode(), "text/plain")
        self._send(200, b"ok", "text/plain")

    def _video(self, p):
        if tools is None:
            return self._send(501, "Відео-інструменти не встановлені на сервері".encode(), "text/plain")
        if not self._authorized():
            return self._send(401, "Невірний ключ доступу".encode(), "text/plain")
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        work = tempfile.mkdtemp(prefix="fv_")
        keep = False
        try:
            if p.path == "/api/dl":
                url = q.get("url", "").strip()
                if not re.match(r"^https?://", url):
                    return self._send(400, "Потрібне посилання http(s)".encode(), "text/plain")
                path, name = tools.download(url, work)
                self._send_file(path, name)
            else:
                src = os.path.join(work, "in.bin")
                uid = q.get("up", "")
                if re.fullmatch(r"[0-9a-f]{32}", uid):
                    ud = os.path.join(tempfile.gettempdir(), "fvup_" + uid)
                    if not os.path.exists(os.path.join(ud, "in.bin")):
                        return self._send(400, "Файл не завантажено, спробуйте ще раз".encode(), "text/plain")
                    shutil.move(os.path.join(ud, "in.bin"), src)
                    shutil.rmtree(ud, ignore_errors=True)
                else:
                    return self._send(400, "Немає файлу".encode(), "text/plain")
                dst = os.path.join(work, "out.mp4")
                base = os.path.splitext(q.get("name", "video"))[0]
                _gc_jobs()
                jid = uuid.uuid4().hex
                j = JOBS[jid] = {"status": "work", "dir": work, "t": time.time(), "path": dst}
                keep = True
                def task():
                    try:
                        if p.path == "/api/uniq":
                            tools.uniqualize(src, dst, q.get("level", "medium"), q.get("flip") == "1")
                            j["name"] = f"{base} унікальне.mp4"
                        else:
                            tools.edit(src, dst, q.get("fmt", "916"), float(q.get("start", 0) or 0),
                                       float(q.get("end", 0) or 0), q.get("hook", ""))
                            j["name"] = f"{base} {q.get('tag', 'нова версія')}.mp4"
                        os.remove(src)
                        j["status"] = "done"
                    except Exception as e:
                        j["status"], j["error"] = "error", str(e)[:500]
                    j["t"] = time.time()
                threading.Thread(target=task, daemon=True).start()
                return self._send(200, json.dumps({"job": jid}).encode(), "application/json")
        except Exception as e:
            try:
                self._send(500, str(e)[:500].encode(), "text/plain")
            except Exception:
                pass
        finally:
            if not keep:
                shutil.rmtree(work, ignore_errors=True)

if __name__ == "__main__":
    print("FreeVoice: http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), H).serve_forever()
