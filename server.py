import asyncio, json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import edge_tts

ROOT = os.path.dirname(os.path.abspath(__file__))
_voices = None
ALLOWED = {"en-US", "de-DE", "fr-FR", "es-ES"}

async def get_voices():
    global _voices
    if _voices is None:
        vs = await edge_tts.list_voices()
        _voices = sorted(
            [{"id": v["ShortName"], "name": v["ShortName"].split("-", 2)[2].replace("Neural", ""), "lang": v["Locale"], "gender": v["Gender"]}
             for v in vs if v["Locale"] in ALLOWED],
            key=lambda v: (v["lang"], v["name"]),
        )
    return _voices

async def synth(text, voice, rate, pitch):
    c = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz")
    out = bytearray()
    async for ch in c.stream():
        if ch["type"] == "audio":
            out += ch["data"]
    return bytes(out)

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
        if self.path != "/api/tts":
            return self._send(404, b"not found", "text/plain")
        try:
            d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            text = d["text"][:20000]
            audio = asyncio.run(synth(text, d["voice"], int(d.get("rate", 0)), int(d.get("pitch", 0))))
            self._send(200, audio, "audio/mpeg")
        except Exception as e:
            self._send(500, str(e).encode(), "text/plain")

if __name__ == "__main__":
    print("FreeVoice: http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), H).serve_forever()
