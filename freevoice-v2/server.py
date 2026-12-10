import asyncio, json, os, re, secrets, shutil, tempfile, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote, unquote
import yt
import xapi
import edge_tts

MAX_UPLOAD = 2 * 1024 * 1024 * 1024  # 2 ГБ
JOBS = {}  # id -> {uid, status, error, video, progress, t}
SECURE = yt.BASE_URL.startswith("https")
PRIVACY = (
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>Політика конфіденційності — Hivecast</title><body style='font:16px/1.6 sans-serif;max-width:700px;margin:40px auto;padding:0 16px'>"
    "<h1>Політика конфіденційності Hivecast</h1>"
    "<p>Hivecast дозволяє увійти через Google і завантажувати ваші відео на ваш канал YouTube.</p>"
    "<p><b>Що ми зберігаємо:</b> ваш email і ідентифікатор Google, токен доступу для завантаження відео, особистий ключ сервісу. "
    "Відеофайли зберігаються тимчасово на сервері лише на час завантаження в YouTube і потім видаляються.</p>"
    "<p><b>X (Twitter):</b> якщо ви самі підключите акаунт X, ми зберігаємо токен доступу й публікуємо від вашого імені лише ті відео й тексти, які ви вказали. Відключити можна кнопкою на сторінці «Мої канали» або в налаштуваннях X.</p>"
    "<p><b>Що ми робимо з доступом:</b> дозвіл «завантаження» використовується лише щоб завантажувати відео, які ви самі вказали. "
    "Дозвіл «перегляд» (youtube.readonly) використовується лише щоб показати вам статистику вашого каналу: підписники, перегляди, "
    "кількість відео та перелік останніх відео. Ми не змінюємо й не видаляємо ваші відео і не передаємо дані третім особам.</p>"
    "<p><b>Що бачать інші користувачі:</b> у рейтингу «Топ каналів» показуються лише публічні дані каналу (назва, аватар, підписники, перегляди, "
    "кількість відео). Ви можете сховати свій канал із рейтингу в налаштуваннях. Повідомлення в чаті бачать усі, хто увійшов; ваш email ніколи не показується.</p>"
    "<p><b>Як відключити:</b> кнопка «Відключити» на сайті видаляє збережений токен; доступ можна також скасувати на "
    "<a href='https://myaccount.google.com/permissions'>myaccount.google.com/permissions</a>.</p>"
    "<p>Використання даних Google відповідає <a href='https://developers.google.com/terms/api-services-user-data-policy'>"
    "Google API Services User Data Policy</a>, включно з вимогами Limited Use.</p>"
    "<p><a href='/'>← На головну</a></p>").encode()

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = {"/static/studio.css": ("static/studio.css", "text/css; charset=utf-8"),
          "/static/app.js": ("static/app.js", "application/javascript; charset=utf-8")}
CHAT_LAST, REFRESH_LAST, RUNNING = {}, {}, set()
CACHE, RATE = {}, {}

def cached(key, fn):
    """Публічні відповіді кешуємо в памʼяті: fn() -> (значення, ttl_сек). Менше запитів до бази Render."""
    e = CACHE.get(key)
    if e and time.time() < e[0]:
        return e[1]
    v, ttl = fn()
    CACHE[key] = (time.time() + ttl, v)
    return v

def _bg_refresh():
    """Кожні 10 хв: знімки каналів у стеженні (раз на ~годину). Щогодини: статистика всіх підключених каналів YouTube і акаунтів X. Раз на добу: чистка старих знімків.
    Увага: на безкоштовному Render сервер засинає без відвідувань, тоді оновлення відбувається, щойно хтось відкриє сайт."""
    n = 0
    while True:
        time.sleep(600)
        n += 1
        try:
            for cid in yt.watched_channel_ids():
                if time.time() - yt.last_snap_time(cid) > 3300:
                    try:
                        yt.light_snapshot(cid)
                    except Exception as e:
                        print("snapshot", cid, e)
            if n % 6 == 0:
                for ch in yt.stale_channels(None, 3300):
                    yt.refresh_stats(ch)
                for ch in xapi.all_stale_x(3300):
                    xapi.refresh_stats(ch)
            if n % 144 == 0:
                yt.prune_snaps()
        except Exception as e:
            print("bg refresh:", e)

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
    def _send(self, code, body, ctype, headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200, headers=()):
        self._send(code, json.dumps(obj).encode(), "application/json", headers)

    def _redirect(self, url, headers=()):
        self._send(302, b"", "text/plain", [("Location", url), *headers])

    def _cookie(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def _setcookie(self, name, value, age):
        return ("Set-Cookie", f"{name}={value}; Path=/; Max-Age={age}; HttpOnly; SameSite=Lax" + ("; Secure" if SECURE else ""))

    def _auth(self):
        """(користувач, канал). За ключем — це конкретний канал; за сесією сайту канал = None."""
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            ch = yt.channel_by_key(auth[7:].strip())
            return (yt.user_by_id(ch["user_id"]), ch) if ch else (None, None)
        return yt.user_by_session(self._cookie("fv_s")), None

    def _user(self):
        return self._auth()[0]

    def _gate(self, p):
        """Усе під /api/ (крім /api/me) — лише для користувачів зі схваленим доступом (сесія або ключ каналу)."""
        if p.path.startswith("/api/") and p.path not in ("/api/me", "/api/access/note"):
            u = self._user()
            if not u or u["status"] != "approved":
                self._json({"error": "Потрібен доступ", "access": (u["status"] if u else "login")}, 403 if u else 401)
                return False
        return True

    def do_GET(self):
        p = urlparse(self.path)
        if not self._gate(p):
            return
        if p.path == "/api/voices":
            self._send(200, json.dumps(asyncio.run(get_voices())).encode(), "application/json")
        elif p.path == "/privacy":
            self._send(200, PRIVACY, "text/html; charset=utf-8")
        elif p.path == "/auth/login":
            if not yt.enabled():
                return self._send(501, "Вхід через Google не налаштовано на сервері".encode(), "text/plain; charset=utf-8")
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            mode = ""
            if self._user():
                if q.get("add"):
                    mode = "new:" + quote(q.get("label", "")[:60])
                elif q.get("re"):
                    mode = "re:" + re.sub(r"[^0-9a-f]", "", q["re"])
            st = secrets.token_urlsafe(16)
            self._redirect(yt.login_url(st, bool(mode)), [self._setcookie("fv_state", st, 600), self._setcookie("fv_add", mode, 600)])
        elif p.path == "/auth/callback":
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            if q.get("error") or not q.get("code") or q.get("state") != self._cookie("fv_state"):
                return self._redirect("/?yt=denied")
            try:
                info = yt.finish_login(q["code"])
                mode = self._cookie("fv_add")
                me = self._user()
                clear = [self._setcookie("fv_state", "", 0), self._setcookie("fv_add", "", 0)]
                if me and mode.startswith("new:"):
                    cid = yt.add_channel(me["id"], unquote(mode[4:]) or "Новий канал", info["refresh_token"])
                    yt.set_channel_email(cid, info["email"])
                    threading.Thread(target=lambda: yt.refresh_stats(yt.channel(cid, me["id"])), daemon=True).start()
                    return self._redirect("/?yt=ok", clear)
                if me and mode.startswith("re:"):
                    yt.set_channel_token(mode[3:], me["id"], info["refresh_token"], info["email"])
                    c2 = yt.channel(mode[3:], me["id"])
                    if c2:
                        threading.Thread(target=lambda: yt.refresh_stats(c2), daemon=True).start()
                    return self._redirect("/?yt=ok", clear)
                uid = yt.upsert_user(info)
                chs = yt.channels(uid)
                if not chs:
                    cid = yt.add_channel(uid, "Канал 1", info["refresh_token"])
                    yt.set_channel_email(cid, info["email"])
                elif len(chs) == 1 and not chs[0]["refresh_token"]:
                    yt.set_channel_token(chs[0]["id"], uid, info["refresh_token"], info["email"])
                self._redirect("/?yt=ok", [self._setcookie("fv_s", yt.new_session(uid), 30 * 86400)] + clear)
            except Exception as e:
                print("login error:", e)
                self._redirect("/?yt=error")
        elif p.path == "/auth/x/login":
            u = yt.user_by_session(self._cookie("fv_s"))
            cid = parse_qs(p.query).get("id", [""])[0]
            if not xapi.enabled():
                return self._send(501, "X не налаштовано на сервері (немає X_CLIENT_ID)".encode(), "text/plain; charset=utf-8")
            if not u or u["status"] != "approved" or not yt.channel(cid, u["id"]):
                return self._redirect("/#/channels")
            st, (ver, chal) = secrets.token_urlsafe(16), xapi.pkce()
            self._redirect(xapi.login_url(st, chal), [self._setcookie("fv_xs", st, 600), self._setcookie("fv_xv", ver, 600), self._setcookie("fv_xc", cid, 600)])
        elif p.path == "/auth/x/callback":
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            u = yt.user_by_session(self._cookie("fv_s"))
            clear = [self._setcookie(n, "", 0) for n in ("fv_xs", "fv_xv", "fv_xc")]
            cid = re.sub(r"[^0-9a-f]", "", self._cookie("fv_xc"))
            if not u or q.get("error") or not q.get("code") or q.get("state") != self._cookie("fv_xs") or not yt.channel(cid, u["id"]):
                return self._redirect("/?x=denied#/channels", clear)
            try:
                info = xapi.finish_login(q["code"], self._cookie("fv_xv"))
                yt.set_x(cid, u["id"], info["refresh_token"], info["username"])
                self._redirect("/?x=ok#/channels", clear)
            except Exception as e:
                print("x login error:", e)
                self._redirect("/?x=error#/channels", clear)
        elif p.path == "/api/me":
            u, ch = self._auth()
            ok = bool(u and u["status"] == "approved")
            chs = ([ch] if ch else (yt.channels(u["id"]) if u else [])) if ok else []
            self._json({"enabled": yt.enabled(), "xEnabled": xapi.enabled(),
                        "user": ({"email": u["email"], "status": u["status"], "admin": u["admin"],
                                  "pending": yt.pending_count() if (ok and u["admin"]) else 0,
                                  "channels": [{"id": c["id"], "label": c["label"], "key": c["api_key"], "connected": bool(c["refresh_token"]),
                                                "google": c.get("google_email", ""), "x": c.get("x_name") if c.get("x_refresh") else ""} for c in chs]} if u else None)})
        elif p.path == "/api/tasks/projects":
            u = self._user()
            self._json({"projects": yt.task_projects(u["id"])})
        elif p.path == "/api/tasks":
            u = self._user()
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            if q.get("date"):
                self._json({"tasks": yt.tasks_list(u["id"], date=q["date"])})
            elif q.get("from") and q.get("to"):
                self._json({"tasks": yt.tasks_list(u["id"], date_from=q["from"], date_to=q["to"])})
            else:
                self._json({"tasks": yt.tasks_list(u["id"])})
        elif p.path == "/api/job":
            u = self._user()
            j = JOBS.get(parse_qs(p.query).get("id", [""])[0])
            if not u or not j or j["uid"] != u["id"]:
                return self._json({"status": "error", "error": "Завдання не знайдено"}, 404)
            self._json({k: j[k] for k in ("status", "error", "video", "progress", "warn", "x", "xwarn")})
        elif p.path == "/demo" and os.environ.get("FV_DEMO") == "1":
            self._redirect("/#/overview", [self._setcookie("fv_s", open(os.path.join(ROOT, ".demo_token")).read().strip(), 86400)])
        elif p.path == "/api/admin/users":
            u = self._user()
            if not u or not u["admin"]:
                return self._json({"error": "Лише для власника"}, 403)
            self._json({"users": yt.list_users()})
        elif p.path in ("/api/ch/search", "/api/ch/analyze", "/api/ch/watchlist"):
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "Увійдіть, щоб користуватись аналітикою"}, 401)
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            try:
                if p.path == "/api/ch/watchlist":
                    return self._json({"items": yt.watch_list(u["id"])})
                lim = RATE.setdefault(u["id"], [])
                lim[:] = [t for t in lim if time.time() - t < 3600]
                if len(lim) >= 60:
                    return self._json({"error": "Забагато запитів за годину, спробуйте пізніше"}, 429)
                lim.append(time.time())
                if p.path == "/api/ch/search":
                    return self._json({"results": yt.find_channels(q.get("q", ""))})
                cid = q.get("id", "")
                if not re.fullmatch(r"UC[\w-]{22}", cid):
                    return self._json({"error": "Некоректний ID каналу"}, 400)
                d = yt.analyze(cid, force=bool(q.get("force")) and time.time() - (yt._CORE.get(cid) or {"fetched": 0})["fetched"] > 300)
                d["watching"] = cid in yt.watch_ids(u["id"])
                self._json(d)
            except RuntimeError as e:
                self._json({"error": str(e)[:300]}, 502)
        elif p.path == "/api/xtop":
            sort = parse_qs(p.query).get("sort", ["followers"])[0]
            def buildx():
                top, totals = xapi.leaderboard(sort)
                return {"top": top, "totals": totals}, 60
            self._json(cached(("xtop", sort), buildx))
        elif p.path == "/api/xstats":
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "login"}, 401)
            stale = [c for c in xapi.stale_x(u["id"]) if "x" + c["id"] not in RUNNING]
            if stale:  # оновлюємо у фоні (кожне оновлення = 2 платні запити до X, тому не частіше за раз на годину)
                RUNNING.update("x" + c["id"] for c in stale)
                def work(chs=stale):
                    for c in chs:
                        try:
                            xapi.refresh_stats(c)
                        finally:
                            RUNNING.discard("x" + c["id"])
                threading.Thread(target=work, daemon=True).start()
            self._json({"channels": xapi.user_xstats(u["id"]), "refreshing": bool(stale) or any("x" + c["id"] in RUNNING for c in yt.channels(u["id"]))})
        elif p.path == "/api/stats":
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "login"}, 401)
            stale = [c for c in yt.stale_channels(u["id"], 3600) if c["id"] not in RUNNING]
            if stale:  # оновлюємо у фоні, щоб сторінка відкривалась миттєво
                RUNNING.update(c["id"] for c in stale)
                def work(chs=stale):
                    for c in chs:
                        try:
                            yt.refresh_stats(c)
                        finally:
                            RUNNING.discard(c["id"])
                threading.Thread(target=work, daemon=True).start()
            self._json({"channels": yt.user_stats(u["id"]), "refreshing": bool(stale) or any(
                c["id"] in RUNNING for c in yt.channels(u["id"]))})
        elif p.path == "/api/top":
            sort = parse_qs(p.query).get("sort", ["subs"])[0]
            def build():
                top, totals = yt.leaderboard(sort)
                totals["users"] = yt.user_count()
                return {"top": top, "totals": totals}, 60
            self._json(cached(("top", sort), build))
        elif p.path == "/api/chat":
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "login"}, 401)
            try:
                after = int(parse_qs(p.query).get("after", ["0"])[0])
            except ValueError:
                after = 0
            self._json({"messages": yt.messages_after(after, u["id"])})
        elif p.path in ("/", "/index.html"):
            self._send(200, open(os.path.join(ROOT, "index.html"), "rb").read(), "text/html; charset=utf-8")
        elif p.path in STATIC:
            f, ct = STATIC[p.path]
            # шукаємо і в static/, і поруч із server.py (на випадок, якщо папку не залили)
            for cand in (os.path.join(ROOT, f), os.path.join(ROOT, os.path.basename(f))):
                if os.path.isfile(cand):
                    return self._send(200, open(cand, "rb").read(), ct, [("Cache-Control", "no-cache")])
            self._send(404, b"file missing on server", "text/plain")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        p = urlparse(self.path)
        if p.path == "/api/access/note":
            u = self._user()
            if not u:
                return self._json({"error": "login"}, 401)
            try:
                yt.set_note(u["id"], " ".join(str(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)))).get("text", "")).split()))
                return self._json({"ok": True})
            except Exception:
                return self._json({"error": "bad request"}, 400)
        if not self._gate(p):
            return
        if p.path == "/api/tasks":
            u = self._user()
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                date = (d.get("date") or "").strip()
                title = (d.get("title") or "").strip()
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date) or not title:
                    return self._json({"error": "потрібні date (YYYY-MM-DD) і title"}, 400)
                self._json(yt.task_add(u["id"], date, d.get("project", ""), title, d.get("action", ""), d.get("time", "")))
            except Exception as e:
                self._json({"error": str(e)[:300]}, 400)
        elif p.path == "/api/tasks/update":
            u = self._user()
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            try:
                d = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)))) if self.headers.get("Content-Length", "0") != "0" else {}
            except Exception:
                d = {}
            t = yt.task_update(u["id"], q.get("id", ""), d)
            if not t:
                return self._json({"error": "Задачу не знайдено"}, 404)
            self._json(t)
        elif p.path == "/api/tasks/delete":
            u = self._user()
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            if not yt.task_delete(u["id"], q.get("id", "")):
                return self._json({"error": "Задачу не знайдено"}, 404)
            self._json({"ok": True})
        elif p.path == "/api/tts":
            try:
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                text = d["text"][:20000]
                audio = asyncio.run(synth(text, d["voice"], int(d.get("rate", 0)), int(d.get("pitch", 0))))
                self._send(200, audio, "audio/mpeg")
            except Exception as e:
                self._send(500, str(e).encode(), "text/plain")
        elif p.path == "/auth/logout":
            yt.end_session(self._cookie("fv_s"))
            self._json({"ok": True}, headers=[self._setcookie("fv_s", "", 0)])
        elif p.path == "/api/chat":
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "Увійдіть, щоб писати в чат"}, 401)
            try:
                text = " ".join(str(json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)))).get("text", "")).split())[:500]
            except Exception:
                return self._json({"error": "bad request"}, 400)
            if not text:
                return self._json({"error": "Порожнє повідомлення"}, 400)
            if time.time() - CHAT_LAST.get(u["id"], 0) < 1.5:
                return self._json({"error": "Не так швидко"}, 429)
            CHAT_LAST[u["id"]] = time.time()
            self._json({"id": yt.post_message(u, text)})
        elif p.path == "/api/admin/user":
            u = self._user()
            if not u or not u["admin"]:
                return self._json({"error": "Лише для власника"}, 403)
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            tid, act = q.get("id", ""), q.get("action", "")
            if tid == u["id"]:
                return self._json({"error": "Це ваш акаунт"}, 400)
            tgt = yt.user_by_id(tid)
            if not tgt or tgt["admin"]:
                return self._json({"error": "Користувача не знайдено"}, 404)
            if act in ("approve", "block", "pending"):
                yt.set_status(tid, {"approve": "approved", "block": "blocked", "pending": "pending"}[act])
            elif act == "delete":
                yt.delete_user(tid)
            else:
                return self._json({"error": "bad action"}, 400)
            self._json({"ok": True})
        elif p.path == "/api/channel/x/disconnect":
            u = yt.user_by_session(self._cookie("fv_s"))
            ch = u and yt.channel(parse_qs(p.query).get("id", [""])[0], u["id"])
            if not ch:
                return self._json({"error": "Канал не знайдено"}, 404)
            yt.set_x(ch["id"], u["id"], "", "")
            self._json({"ok": True})
        elif p.path == "/api/xstats/refresh":
            u = yt.user_by_session(self._cookie("fv_s"))
            ch = u and yt.channel(parse_qs(p.query).get("id", [""])[0], u["id"])
            if not ch or not ch.get("x_refresh"):
                return self._json({"error": "Канал не знайдено або X не підключено"}, 404)
            if time.time() - REFRESH_LAST.get("x" + ch["id"], 0) < 300:
                return self._json({"error": "Оновлювати статистику X можна раз на 5 хвилин (кожне оновлення платне)"}, 429)
            REFRESH_LAST["x" + ch["id"]] = time.time()
            self._json({"error": xapi.refresh_stats(ch)})
        elif p.path == "/api/ch/watch":
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "login"}, 401)
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            cid = q.get("id", "")
            core = yt._CORE.get(cid)
            if not re.fullmatch(r"UC[\w-]{22}", cid) or not core:
                return self._json({"error": "Спочатку відкрийте аналітику каналу"}, 400)
            try:
                yt.watch_set(u["id"], core["channel"], q.get("v") == "1")
                if q.get("v") == "1":
                    yt.store_snapshot(core, min_gap=600)
                self._json({"ok": True})
            except RuntimeError as e:
                self._json({"error": str(e)}, 400)
        elif p.path in ("/api/stats/refresh", "/api/channel/public", "/api/channel/rename"):
            u = yt.user_by_session(self._cookie("fv_s"))
            if not u:
                return self._json({"error": "login"}, 401)
            q = {k: v[0] for k, v in parse_qs(p.query).items()}
            ch = yt.channel(q.get("id", ""), u["id"])
            if not ch:
                return self._json({"error": "Канал не знайдено"}, 404)
            if p.path == "/api/channel/rename":
                yt.db("UPDATE channels SET label=? WHERE id=? AND user_id=?", ((q.get("label", "").strip()[:60] or ch["label"]), ch["id"], u["id"]))
                return self._json({"ok": True})
            if p.path == "/api/channel/public":
                yt.set_public(ch["id"], u["id"], q.get("v") == "1")
                return self._json({"ok": True})
            if time.time() - REFRESH_LAST.get(ch["id"], 0) < 60:
                return self._json({"error": "Оновлювати можна раз на хвилину"}, 429)
            REFRESH_LAST[ch["id"]] = time.time()
            self._json({"error": yt.refresh_stats(ch)})
        elif p.path in ("/api/channel/reset", "/api/channel/delete", "/api/up", "/api/publish", "/api/xpost"):
            u, kch = self._auth()
            if not u:
                return self._json({"error": "Потрібно увійти (або вказати ключ)"}, 401)
            cid = parse_qs(p.query).get("id", [""])[0]
            try:
                if p.path == "/api/channel/reset":
                    self._json({"key": yt.reset_channel_key(cid, u["id"])})
                elif p.path == "/api/channel/delete":
                    yt.delete_channel(cid, u["id"]); self._json({"ok": True})
                elif p.path == "/api/up":
                    self._chunk(p, u)
                elif p.path == "/api/xpost":
                    self._xpost(p, u, kch)
                else:
                    self._publish(p, u, kch)
            except Exception as e:
                self._json({"error": str(e)[:300]}, 500)
        else:
            self._send(404, b"not found", "text/plain")

    def _chunk(self, p, u):
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        uid = q.get("id", "")
        if not re.fullmatch(r"[0-9a-f]{32}", uid):
            return self._json({"error": "bad id"}, 400)
        n = int(self.headers.get("Content-Length", 0))
        if n <= 0 or n > 32 * 1024 * 1024:
            return self._json({"error": "bad chunk"}, 400)
        d = os.path.join(tempfile.gettempdir(), "fvup_" + uid)
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, "in.bin")
        first = q.get("i", "0") == "0"
        if not first and not os.path.exists(f):
            return self._json({"error": "upload lost"}, 400)
        left = n
        with open(f, "wb" if first else "ab") as fh:
            while left > 0:
                c = self.rfile.read(min(1 << 20, left))
                if not c:
                    break
                fh.write(c); left -= len(c)
        if os.path.getsize(f) > MAX_UPLOAD:
            shutil.rmtree(d, ignore_errors=True)
            return self._json({"error": "Файл завеликий (макс. 2 ГБ)"}, 400)
        self._json({"ok": True})

    def _xpost(self, p, u, kch):
        """Публікація відео лише в X (без YouTube)."""
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        uid = q.get("up", "")
        src = os.path.join(tempfile.gettempdir(), "fvup_" + uid, "in.bin")
        if not re.fullmatch(r"[0-9a-f]{32}", uid) or not os.path.exists(src):
            return self._json({"error": "Файл не завантажено, спробуйте ще раз"}, 400)
        ch = kch or yt.channel(q.get("channel", ""), u["id"])
        if not ch:
            chs = yt.channels(u["id"])
            ch = chs[0] if len(chs) == 1 else None
        if not ch:
            return self._json({"error": "Оберіть канал"}, 400)
        if not ch.get("x_refresh"):
            return self._json({"error": f"X не підключено для каналу «{ch['label']}». Підключіть його в «Мої канали»"}, 400)
        text = " ".join(q.get("xtext", "").split())
        if not text:
            return self._json({"error": "Напишіть текст допису"}, 400)
        link = q.get("link", "").strip()
        if link and not re.fullmatch(r"https?://[^\s]{4,300}", link):
            link = ""
        for k, j in list(JOBS.items()):
            if time.time() - j["t"] > 3600:
                JOBS.pop(k, None)
        jid = uuid.uuid4().hex
        j = JOBS[jid] = {"uid": u["id"], "status": "work", "error": "", "video": "", "progress": 0, "warn": "", "x": "", "xwarn": "", "t": time.time()}
        def task():
            try:
                xt = xapi.access_token(ch)
                def prog(x): j["progress"] = round(x, 3)
                mid = xapi.upload_video(src, xt, prog)
                tid = xapi.post(xt, xapi.fit_text(text, link), mid)
                j["x"] = f"https://x.com/{ch.get('x_name') or 'i'}/status/{tid}" if tid else ""
                j["status"] = "done"
            except Exception as e:
                j["status"], j["error"] = "error", str(e)[:300]
            finally:
                shutil.rmtree(os.path.dirname(src), ignore_errors=True)
                j["t"] = time.time()
        threading.Thread(target=task, daemon=True).start()
        self._json({"job": jid})

    def _publish(self, p, u, kch):
        q = {k: v[0] for k, v in parse_qs(p.query).items()}
        uid = q.get("up", "")
        src = os.path.join(tempfile.gettempdir(), "fvup_" + uid, "in.bin")
        if not re.fullmatch(r"[0-9a-f]{32}", uid) or not os.path.exists(src):
            return self._json({"error": "Файл не завантажено, спробуйте ще раз"}, 400)
        ch = kch or yt.channel(q.get("channel", ""), u["id"])
        if not ch:
            chs = yt.channels(u["id"])
            ch = chs[0] if len(chs) == 1 else None
        if not ch:
            return self._json({"error": "Оберіть канал для завантаження"}, 400)
        if not ch["refresh_token"]:
            return self._json({"error": f"Канал «{ch['label']}» не підключено. Натисніть «Підключити знову»"}, 400)
        thumb = q.get("thumb", "")
        if thumb and not re.fullmatch(r"[0-9a-f]{32}", thumb):
            thumb = ""
        title = q.get("title", "").strip()
        if not title:
            return self._json({"error": "Вкажіть заголовок"}, 400)
        for k, j in list(JOBS.items()):  # прибираємо старі завдання
            if time.time() - j["t"] > 3600:
                JOBS.pop(k, None)
        want_x = q.get("x") == "1"
        if want_x and not ch.get("x_refresh"):
            return self._json({"error": f"X не підключено для каналу «{ch['label']}». Підключіть його в «Мої канали»"}, 400)
        xtext = q.get("xtext", "").strip() or title
        jid = uuid.uuid4().hex
        j = JOBS[jid] = {"uid": u["id"], "status": "work", "error": "", "video": "", "progress": 0, "warn": "", "x": "", "xwarn": "", "t": time.time()}
        def task():
            try:
                tok = yt.access_token(ch)
                def prog(x): j["progress"] = round(x, 3)
                j["video"] = yt.upload(src, tok, title, q.get("description", ""), q.get("privacy", "private"),
                                       q.get("publishAt", ""), prog)
                if thumb:
                    tp = os.path.join(tempfile.gettempdir(), "fvup_" + thumb, "in.bin")
                    try:
                        if not os.path.exists(tp):
                            raise RuntimeError("файл превʼю не знайдено")
                        yt.set_thumbnail(j["video"], tok, open(tp, "rb").read())
                    except Exception as e:
                        j["warn"] = "Відео завантажено, але превʼю не встановлено: " + str(e)[:200]
                if want_x:  # X: окремий збій не скасовує вже завантажене відео в YouTube
                    try:
                        link = "https://youtu.be/" + j["video"] if (q.get("privacy", "private") == "public" and not q.get("publishAt")) else ""
                        xt = xapi.access_token(ch)
                        mid = xapi.upload_video(src, xt)
                        tid = xapi.post(xt, xapi.fit_text(xtext, link), mid)
                        j["x"] = f"https://x.com/{ch.get('x_name') or 'i'}/status/{tid}" if tid else ""
                    except Exception as e:
                        j["xwarn"] = "Відео завантажено в YouTube, але в X не опубліковано: " + str(e)[:200]
                j["status"] = "done"
            except Exception as e:
                j["status"], j["error"] = "error", str(e)[:300]
            finally:
                shutil.rmtree(os.path.dirname(src), ignore_errors=True)
                if thumb:
                    shutil.rmtree(os.path.join(tempfile.gettempdir(), "fvup_" + thumb), ignore_errors=True)
                j["t"] = time.time()
        threading.Thread(target=task, daemon=True).start()
        self._json({"job": jid})

if __name__ == "__main__":
    yt.init_db()
    xapi.init_db()
    threading.Thread(target=_bg_refresh, daemon=True).start()
    print("Hivecast: http://localhost:8000")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), H).serve_forever()
