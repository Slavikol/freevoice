import asyncio, json, os, re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import edge_tts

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

    def do_GET(self):
        p = urlparse(self.path)
        if p.path == "/api/voices":
            self._send(200, json.dumps(asyncio.run(get_voices())).encode(), "application/json")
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
        else:
            self._send(404, b"not found", "text/plain")

if __name__ == "__main__":
    print("FreeVoice: http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), H).serve_forever()
