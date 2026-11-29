"""Акаунти (вхід через Google), особисті ключі та завантаження відео в YouTube.
Лише стандартна бібліотека (+ pg8000, якщо задано DATABASE_URL)."""
import os, re, json, time, secrets, sqlite3, http.client, threading, calendar
import urllib.request, urllib.parse, urllib.error

ROOT = os.path.dirname(os.path.abspath(__file__))
CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
SCOPES = "openid email https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"
CHUNK = 8 * 1024 * 1024  # кратне 256 КБ, як вимагає YouTube


def enabled():
    return bool(CLIENT_ID and CLIENT_SECRET)

# ---------- база даних (SQLite локально, Postgres на Render) ----------
_pool, _plock = [], threading.Lock()

def _pg_new():
    import pg8000.dbapi
    u = urllib.parse.urlparse(DATABASE_URL)
    return pg8000.dbapi.connect(user=urllib.parse.unquote(u.username), password=urllib.parse.unquote(u.password),
                                host=u.hostname, port=u.port or 5432, database=u.path[1:], ssl_context=True)

def db(sql, args=()):
    """SQLite локально; на Render — Postgres зі спільним пулом з'єднань (без нового SSL-рукостискання на кожен запит)."""
    if not DATABASE_URL:
        c = sqlite3.connect(os.path.join(ROOT, "fv.db"))
        try:
            cur = c.cursor(); cur.execute(sql, args)
            rows = cur.fetchall() if cur.description else []
            c.commit()
            return rows
        finally:
            c.close()
    for attempt in (0, 1):
        c = None
        try:
            with _plock:
                c = _pool.pop() if (_pool and attempt == 0) else None
            c = c or _pg_new()
            cur = c.cursor(); cur.execute(sql.replace("?", "%s"), args)
            rows = cur.fetchall() if cur.description else []
            c.commit()
            with _plock:
                if len(_pool) < 8:
                    _pool.append(c); c = None
            if c:
                c.close()
            return rows
        except Exception:
            try:
                c and c.close()
            except Exception:
                pass
            if attempt:
                raise

def init_db():
    db("CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT, refresh_token TEXT, api_key TEXT, created BIGINT)")
    db("CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT, created BIGINT)")
    db("CREATE TABLE IF NOT EXISTS channels(id TEXT PRIMARY KEY, user_id TEXT, label TEXT, refresh_token TEXT, api_key TEXT, created BIGINT)")
    db("CREATE TABLE IF NOT EXISTS stats_history(channel_id TEXT, day BIGINT, subs BIGINT, views BIGINT, videos BIGINT, PRIMARY KEY(channel_id, day))")
    db("CREATE TABLE IF NOT EXISTS messages(id BIGINT PRIMARY KEY, user_id TEXT, nick TEXT, text TEXT, created BIGINT)")
    for col in ("yt_id TEXT DEFAULT ''", "yt_title TEXT DEFAULT ''", "yt_thumb TEXT DEFAULT ''", "yt_handle TEXT DEFAULT ''",
                "subs BIGINT DEFAULT 0", "views BIGINT DEFAULT 0", "videos BIGINT DEFAULT 0", "hidden_subs INTEGER DEFAULT 0",
                "recent TEXT DEFAULT ''", "stats_t BIGINT DEFAULT 0", "stats_err TEXT DEFAULT ''", "public INTEGER DEFAULT 1",
                "google_email TEXT DEFAULT ''", "top_videos TEXT DEFAULT ''"):
        try:
            db("ALTER TABLE channels ADD COLUMN " + col)
        except Exception:
            pass  # колонка вже існує
    db("CREATE TABLE IF NOT EXISTS trend_videos(region TEXT, vid TEXT, data TEXT, PRIMARY KEY(region, vid))")
    db("CREATE TABLE IF NOT EXISTS trend_meta(region TEXT PRIMARY KEY, fetched BIGINT, tried BIGINT, err TEXT)")
    # міграція: старий єдиний ключ користувача стає першим каналом
    for uid, rt, key in db("SELECT id,refresh_token,api_key FROM users"):
        if key and not db("SELECT id FROM channels WHERE user_id=?", (uid,)):
            add_channel(uid, "Канал 1", rt or "", api_key=key)

CH_COLS = "id,user_id,label,refresh_token,api_key,google_email"

def _ch(r):
    return {"id": r[0], "user_id": r[1], "label": r[2], "refresh_token": r[3], "api_key": r[4],
            "google_email": (r[5] if len(r) > 5 else "") or ""} if r else None

def channels(uid):
    return [_ch(r) for r in db(f"SELECT {CH_COLS} FROM channels WHERE user_id=? ORDER BY created", (uid,))]

def channel(cid, uid):
    return _ch((db(f"SELECT {CH_COLS} FROM channels WHERE id=? AND user_id=?", (cid, uid)) or [None])[0])

def channel_by_key(key):
    if not key.startswith("fv_"):
        return None
    return _ch((db(f"SELECT {CH_COLS} FROM channels WHERE api_key=?", (key,)) or [None])[0])

def add_channel(uid, label, rt, api_key=None):
    cid = secrets.token_hex(8)
    db("INSERT INTO channels(id,user_id,label,refresh_token,api_key,created) VALUES(?,?,?,?,?,?)",
       (cid, uid, (label or "Канал").strip()[:60] or "Канал", rt, api_key or "fv_" + secrets.token_urlsafe(24), int(time.time())))
    return cid

def set_channel_token(cid, uid, rt, email=""):
    db("UPDATE channels SET refresh_token=?, google_email=? WHERE id=? AND user_id=?", (rt, email, cid, uid))

def set_channel_email(cid, email):
    db("UPDATE channels SET google_email=? WHERE id=?", (email, cid))

def reset_channel_key(cid, uid):
    k = "fv_" + secrets.token_urlsafe(24)
    db("UPDATE channels SET api_key=? WHERE id=? AND user_id=?", (k, cid, uid))
    return k

def delete_channel(cid, uid):
    db("DELETE FROM channels WHERE id=? AND user_id=?", (cid, uid))

def forget_channel(cid):
    db("UPDATE channels SET refresh_token='' WHERE id=?", (cid,))

def user_by_id(uid):
    r = db("SELECT id,email FROM users WHERE id=?", (uid,))
    return {"id": r[0][0], "email": r[0][1]} if r else None

_sess = {}

def user_by_session(tok):
    if not tok:
        return None
    hit = _sess.get(tok)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    u = _user_by_session(tok)
    if u:
        _sess[tok] = (time.time(), u)
    return u

def _user_by_session(tok):
    r = db("SELECT u.id,u.email FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.created>?",
           (tok, int(time.time()) - 30 * 86400))
    return {"id": r[0][0], "email": r[0][1]} if r else None

def upsert_user(info):
    uid = info["id"]
    if db("SELECT id FROM users WHERE id=?", (uid,)):
        db("UPDATE users SET email=? WHERE id=?", (info["email"], uid))
    else:
        db("INSERT INTO users(id,email,refresh_token,api_key,created) VALUES(?,?,?,?,?)",
           (uid, info["email"], "", "", int(time.time())))
    return uid

def new_session(uid):
    tok = secrets.token_urlsafe(32)
    db("INSERT INTO sessions(token,user_id,created) VALUES(?,?,?)", (tok, uid, int(time.time())))
    return tok

def end_session(tok):
    _sess.pop(tok, None)
    db("DELETE FROM sessions WHERE token=?", (tok,))

# ---------- Google OAuth ----------
def _post(url, data):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode("utf-8", "ignore")[:300])

def login_url(state, select=False):
    q = urllib.parse.urlencode({"client_id": CLIENT_ID, "redirect_uri": BASE_URL + "/auth/callback",
                                "response_type": "code", "scope": SCOPES, "access_type": "offline",
                                "prompt": "select_account consent" if select else "consent", "state": state})
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q

def finish_login(code):
    """Обмін коду на токени. Повертає {id, email, refresh_token} (без запису в базу)."""
    t = _post("https://oauth2.googleapis.com/token", {
        "code": code, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "redirect_uri": BASE_URL + "/auth/callback", "grant_type": "authorization_code"})
    req = urllib.request.Request("https://openidconnect.googleapis.com/v1/userinfo",
                                 headers={"Authorization": "Bearer " + t["access_token"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        info = json.loads(r.read())
    if "https://www.googleapis.com/auth/youtube.upload" not in t.get("scope", ""):
        raise RuntimeError("Не надано дозвіл на завантаження відео в YouTube.")
    return {"id": info["sub"], "email": info.get("email", ""), "refresh_token": t.get("refresh_token", "")}

def access_token(user):
    """user тут — канал (dict із refresh_token та id)."""
    if not user["refresh_token"]:
        raise RuntimeError("YouTube не підключено. Натисніть «Підключити YouTube» ще раз.")
    try:
        return _post("https://oauth2.googleapis.com/token", {
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "refresh_token": user["refresh_token"], "grant_type": "refresh_token"})["access_token"]
    except RuntimeError as e:
        if "invalid_grant" in str(e):
            forget_channel(user["id"])
            raise RuntimeError("Доступ до YouTube закінчився. Підключіть YouTube ще раз.")
        raise

# ---------- завантаження відео в YouTube ----------
def upload(path, access, title, description="", privacy="private", publish_at="", progress=None):
    """Відновлюване завантаження. Повертає id відео."""
    if privacy not in ("private", "unlisted", "public"):
        privacy = "private"
    status = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if publish_at:
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at
    meta = {"snippet": {"title": (title or "Відео")[:100], "description": description[:5000], "categoryId": "22"},
            "status": status}
    size = os.path.getsize(path)
    if size == 0:
        raise RuntimeError("Файл порожній")
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        json.dumps(meta).encode(),
        {"Authorization": "Bearer " + access, "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Type": "video/*", "X-Upload-Content-Length": str(size)})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            loc = r.headers["Location"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(_yt_err(e.read()))
    u = urllib.parse.urlparse(loc)
    sent = 0
    with open(path, "rb") as f:
        while sent < size:
            data = f.read(CHUNK)
            end = sent + len(data) - 1
            for attempt in range(4):
                try:
                    c = http.client.HTTPSConnection(u.netloc, timeout=300)
                    c.request("PUT", u.path + "?" + u.query, body=data,
                              headers={"Content-Length": str(len(data)),
                                       "Content-Range": f"bytes {sent}-{end}/{size}"})
                    resp = c.getresponse(); body = resp.read(); c.close()
                    if resp.status in (200, 201):
                        return json.loads(body)["id"]
                    if resp.status == 308:
                        break
                    if resp.status < 500:
                        raise RuntimeError(_yt_err(body))
                except (OSError, http.client.HTTPException):
                    pass
                time.sleep(2 * (attempt + 1))
            else:
                raise RuntimeError("Збій з'єднання з YouTube")
            sent += len(data)
            if progress:
                progress(sent / size)
    raise RuntimeError("YouTube не підтвердив завантаження")

def set_thumbnail(video_id, access, data):
    """Ставить обкладинку відео. Потрібен підтверджений канал (youtube.com/verify)."""
    if len(data) > 2 * 1024 * 1024:
        raise RuntimeError("Превʼю більше 2 МБ")
    ct = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/thumbnails/set?uploadType=media&videoId=" + video_id, data,
        {"Authorization": "Bearer " + access, "Content-Type": ct, "Content-Length": str(len(data))})
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e:
        msg = _yt_err(e.read())
        if "thumbnail" in msg.lower() or "forbidden" in msg.lower():
            msg = "YouTube не дозволяє власні превʼю на цьому каналі. Підтвердіть канал за телефоном: youtube.com/verify"
        raise RuntimeError(msg)

def _yt_err(body):
    try:
        e = json.loads(body)["error"]
        msg = e.get("message", "")
        reasons = " ".join(x.get("reason", "") for x in e.get("errors", []))
        if "quotaExceeded" in reasons:
            return "Вичерпано добовий ліміт YouTube API. Спробуйте завтра."
        if "uploadLimitExceeded" in reasons:
            return "Досягнуто ліміт завантажень на каналі YouTube."
        return f"YouTube: {msg} ({reasons})"[:300]
    except Exception:
        return "YouTube: " + body.decode("utf-8", "ignore")[:200]


# ---------- статистика каналів ----------
STAT_COLS = "id,yt_id,yt_title,yt_thumb,yt_handle,subs,views,videos,hidden_subs,recent,stats_t,stats_err,public,label,top_videos"

def _yt_get(path, params, token):
    if not token:  # публічні дані за API-ключем
        params = {**params, "key": os.environ.get("YT_API_KEY", "")}
    req = urllib.request.Request("https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(params),
                                 headers={"Authorization": "Bearer " + token} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(_yt_err(e.read()))

def refresh_stats(ch):
    """Оновлює статистику каналу з YouTube і пише денний знімок. Помилку зберігає в stats_err."""
    now = int(time.time())
    try:
        tok = access_token(ch)
        d = _yt_get("channels", {"part": "snippet,statistics,contentDetails", "mine": "true"}, tok)
        if not d.get("items"):
            raise RuntimeError("На цьому акаунті немає каналу YouTube")
        it = d["items"][0]
        st, sn = it.get("statistics", {}), it.get("snippet", {})
        recent, top = [], []
        try:
            up = it["contentDetails"]["relatedPlaylists"]["uploads"]
            pl = _yt_get("playlistItems", {"part": "contentDetails", "playlistId": up, "maxResults": 50}, tok)
            ids = ",".join(x["contentDetails"]["videoId"] for x in pl.get("items", []))
            if ids:
                vs = _yt_get("videos", {"part": "snippet,statistics", "id": ids}, tok)
                allv = []
                for v in vs.get("items", []):
                    s2 = v.get("statistics", {})
                    th = v["snippet"].get("thumbnails", {})
                    allv.append({"id": v["id"], "title": v["snippet"]["title"][:100],
                                 "thumb": (th.get("medium") or th.get("default") or {}).get("url", ""),
                                 "at": v["snippet"].get("publishedAt", "")[:10],
                                 "views": int(s2.get("viewCount", 0)), "likes": int(s2.get("likeCount", 0)),
                                 "comments": int(s2.get("commentCount", 0))})
                recent = sorted(allv, key=lambda x: x["at"], reverse=True)[:12]
                top = sorted(allv, key=lambda x: x["views"], reverse=True)[:5]
        except RuntimeError:
            pass  # статистика каналу важливіша за список відео
        subs, views, vids = int(st.get("subscriberCount", 0)), int(st.get("viewCount", 0)), int(st.get("videoCount", 0))
        th = sn.get("thumbnails", {})
        db("UPDATE channels SET yt_id=?,yt_title=?,yt_thumb=?,yt_handle=?,subs=?,views=?,videos=?,hidden_subs=?,recent=?,top_videos=?,stats_t=?,stats_err='' WHERE id=?",
           (it["id"], sn.get("title", "")[:100], (th.get("default") or {}).get("url", ""), sn.get("customUrl", "")[:60],
            subs, views, vids, 1 if st.get("hiddenSubscriberCount") else 0, json.dumps(recent), json.dumps(top), now, ch["id"]))
        day = now // 86400
        db("DELETE FROM stats_history WHERE channel_id=? AND day=?", (ch["id"], day))
        db("INSERT INTO stats_history(channel_id,day,subs,views,videos) VALUES(?,?,?,?,?)", (ch["id"], day, subs, views, vids))
        return ""
    except Exception as e:
        msg = str(e)
        if "insufficient" in msg.lower() or "scope" in msg.lower():
            msg = "noscope"
        db("UPDATE channels SET stats_t=?,stats_err=? WHERE id=?", (now, msg[:200], ch["id"]))
        return msg

def _stat(r):
    return {"id": r[0], "yt_id": r[1] or "", "title": r[2] or "", "thumb": r[3] or "", "handle": r[4] or "",
            "subs": r[5] or 0, "views": r[6] or 0, "videos": r[7] or 0, "hidden_subs": bool(r[8]),
            "recent": json.loads(r[9]) if r[9] else [], "top": json.loads(r[14]) if len(r) > 14 and r[14] else [], "stats_t": r[10] or 0, "err": r[11] or "",
            "public": bool(r[12]) if r[12] is not None else True, "label": r[13]}

def user_stats(uid, history_days=90):
    out = [_stat(r) for r in db(f"SELECT {STAT_COLS} FROM channels WHERE user_id=? ORDER BY created", (uid,))]
    hist = {}
    for cid, d, s, v, n in db("SELECT h.channel_id,h.day,h.subs,h.views,h.videos FROM stats_history h JOIN channels c ON c.id=h.channel_id "
                              "WHERE c.user_id=? AND h.day>? ORDER BY h.day", (uid, int(time.time()) // 86400 - history_days)):
        hist.setdefault(cid, []).append({"day": d, "subs": s, "views": v, "videos": n})
    for c in out:
        c["history"] = hist.get(c["id"], [])
    return out

def stale_channels(uid=None, older=3600):
    q = "SELECT id,user_id,label,refresh_token,api_key FROM channels WHERE refresh_token<>'' AND (stats_t<? OR (top_videos='' AND stats_err='' AND yt_id<>''))"
    args = [int(time.time()) - older]
    if uid:
        q += " AND user_id=?"; args.append(uid)
    return [_ch(r) for r in db(q, tuple(args))]

def set_public(cid, uid, v):
    db("UPDATE channels SET public=? WHERE id=? AND user_id=?", (1 if v else 0, cid, uid))

def leaderboard(sort="subs", limit=50):
    rows = db(f"SELECT {STAT_COLS} FROM channels WHERE yt_id<>'' AND public=1")
    best = {}
    for r in rows:  # один і той самий канал YouTube може бути підключений двічі
        c = _stat(r)
        if c["yt_id"] not in best or c["views"] > best[c["yt_id"]]["views"]:
            best[c["yt_id"]] = c
    key = sort if sort in ("subs", "views", "videos") else "subs"
    top = sorted(best.values(), key=lambda c: c[key], reverse=True)
    totals = {"channels": len(best), "subs": sum(c["subs"] for c in best.values()),
              "views": sum(c["views"] for c in best.values()), "videos": sum(c["videos"] for c in best.values())}
    pub = [{**{k: c[k] for k in ("yt_id", "title", "thumb", "handle", "subs", "views", "videos", "hidden_subs")}, "top": c["top"][:3]} for c in top[:limit]]
    return pub, totals

def user_count():
    return db("SELECT COUNT(*) FROM users")[0][0]

# ---------- чат ----------
def nick_for(u):
    r = db("SELECT yt_title FROM channels WHERE user_id=? AND yt_title<>'' ORDER BY created LIMIT 1", (u["id"],))
    return (r[0][0] if r else (u["email"].split("@")[0] or "user"))[:24]

def post_message(u, text):
    mid = time.time_ns() // 1000
    db("INSERT INTO messages(id,user_id,nick,text,created) VALUES(?,?,?,?,?)", (mid, u["id"], nick_for(u), text, int(time.time())))
    return mid

def messages_after(after, uid, limit=80):
    if after:
        rows = db("SELECT id,user_id,nick,text,created FROM messages WHERE id>? ORDER BY id LIMIT ?", (after, limit))
    else:
        rows = list(reversed(db("SELECT id,user_id,nick,text,created FROM messages ORDER BY id DESC LIMIT ?", (limit,))))
    return [{"id": r[0], "nick": r[2], "text": r[3], "at": r[4], "me": r[1] == uid} for r in rows]


# ---------- тренди: нові ШІ-відео за 24 години (США, Франція, Німеччина, Іспанія) ----------
REGIONS = {
    "US": {"lang": "en", "q": 'AI|"AI generated"|"AI story"|"AI voice"|"AI cartoon"'},
    "FR": {"lang": "fr", "q": 'IA|"généré par IA"|"histoire IA"|"voix IA"|"dessin animé IA"'},
    "DE": {"lang": "de", "q": 'KI|"KI generiert"|"KI Geschichte"|"KI Stimme"|"KI Cartoon"'},
    "ES": {"lang": "es", "q": 'IA|"generado con IA"|"historia IA"|"voz IA"|"dibujos IA"'},
}
# Орієнтовний RPM, $ за 1000 переглядів (мін, макс) для відео, на яких ввімкнено монетизацію.
# Це ПРИБЛИЗНІ ринкові діапазони, а не дані YouTube: реальний дохід чужих відео публічно недоступний.
RPM = {
    "US": {"long": (4.0, 10.0), "short": (0.05, 0.20)},
    "DE": {"long": (3.5, 8.0), "short": (0.04, 0.15)},
    "FR": {"long": (2.0, 5.0), "short": (0.03, 0.10)},
    "ES": {"long": (1.5, 3.5), "short": (0.02, 0.07)},
}
THEMES = {
    "horror": ("Жахи", ["horror", "scary", "creepy", "ghost", "haunted", "nightmare", "horreur", "peur", "effrayant", "gruselig", "grusel", "horror", "miedo", "terror", "aterrador"]),
    "story": ("Історії", ["story", "storytime", "true story", "histoire", "geschichte", "erzählt", "historia", "cuento", "relato"]),
    "cartoon": ("Мультики", ["cartoon", "animation", "animated", "3d", "dessin animé", "zeichentrick", "animation", "dibujos", "animado"]),
    "facts": ("Факти", ["facts", "did you know", "fact", "faits", "savais-tu", "fakten", "wusstest", "datos", "sabías", "curiosidades"]),
    "kids": ("Дітям", ["kids", "bedtime", "fairy", "lullaby", "enfants", "conte", "kinder", "märchen", "niños", "infantil"]),
    "motivation": ("Мотивація", ["motivation", "success", "mindset", "stoic", "motivación", "erfolg", "réussite"]),
    "tools": ("ШІ-інструменти", ["chatgpt", "tutorial", "how to", "prompt", "tool", "tools", "sora", "midjourney", "veo", "tuto", "anleitung", "herramienta"]),
    "music": ("Музика", ["song", "music", "cover", "musique", "musik", "música", "canción", "lied"]),
}
_trend_tok = [0, ""]
TREND_LOCK = threading.Lock()
TREND_EVERY = 4 * 3600

def themes_of(text):
    t = text.lower()
    out = [k for k, (_, words) in THEMES.items() if any(w in t for w in words)]
    return out or ["other"]

def _dur(iso):
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0) if m else 0

def _trend_tokens():
    """Токени підключених каналів (для публічного пошуку), якщо немає YT_API_KEY."""
    out = []
    for ch in stale_channels(None, -10**9)[:6]:
        try:
            out.append(access_token(ch))
        except Exception:
            continue
    return out

def _call(path, params, st):
    """Запит з автоматичним переходом на наступний токен, якщо в поточного немає потрібного дозволу."""
    while True:
        try:
            return _yt_get(path, params, st["tok"])
        except RuntimeError as e:
            if "insufficient" in str(e).lower() and st["cands"]:
                st["tok"] = st["cands"].pop(0)
                continue
            raise

def trends_stale():
    """Свіжі дані — раз на 4 год; після помилки пробуємо знову вже через 5 хв."""
    rows = db("SELECT tried,err FROM trend_meta")
    if len(rows) < len(REGIONS):
        return True
    now = time.time()
    return any((t or 0) < now - (300 if e else TREND_EVERY) for t, e in rows)

def refresh_trends():
    """Шукає нові ШІ-відео за 24 год у кожній країні (~100 одиниць квоти на країну)."""
    if not TREND_LOCK.acquire(False):
        return
    try:
        now = int(time.time())
        st = {"tok": None, "cands": []}
        if not os.environ.get("YT_API_KEY"):
            toks = _trend_tokens()
            if not toks:
                for r in REGIONS:
                    db("DELETE FROM trend_meta WHERE region=?", (r,))
                    db("INSERT INTO trend_meta(region,fetched,tried,err) VALUES(?,?,?,?)", (r, 0, now, "Додайте змінну YT_API_KEY у Render або підключіть канал YouTube"))
                return
            st = {"tok": toks[0], "cands": toks[1:]}
        after = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 86400))
        for region, cfg in REGIONS.items():
            try:
                s = _call("search", {"part": "snippet", "type": "video", "q": cfg["q"], "regionCode": region,
                                       "relevanceLanguage": cfg["lang"], "publishedAfter": after, "order": "viewCount",
                                       "maxResults": 30}, st)
                ids = ",".join(i["id"]["videoId"] for i in s.get("items", []) if i.get("id", {}).get("videoId"))
                items = []
                if ids:
                    vs = _call("videos", {"part": "snippet,statistics,contentDetails", "id": ids}, st)
                    for v in vs.get("items", []):
                        sn, vst = v["snippet"], v.get("statistics", {})
                        th = sn.get("thumbnails", {})
                        text = sn.get("title", "") + " " + " ".join(sn.get("tags", [])[:15])
                        items.append({"id": v["id"], "title": sn.get("title", "")[:120], "channel": sn.get("channelTitle", "")[:60],
                                      "channel_id": sn.get("channelId", ""), "thumb": (th.get("medium") or th.get("default") or {}).get("url", ""),
                                      "at": sn.get("publishedAt", "")[:19] + "Z", "views": int(vst.get("viewCount", 0)),
                                      "likes": int(vst.get("likeCount", 0)), "comments": int(vst.get("commentCount", 0)),
                                      "dur": _dur(v.get("contentDetails", {}).get("duration")), "themes": themes_of(text)})
                db("DELETE FROM trend_videos WHERE region=?", (region,))
                for it in items:
                    db("INSERT INTO trend_videos(region,vid,data) VALUES(?,?,?)", (region, it["id"], json.dumps(it)))
                db("DELETE FROM trend_meta WHERE region=?", (region,))
                db("INSERT INTO trend_meta(region,fetched,tried,err) VALUES(?,?,?,?)", (region, now, now, ""))
            except Exception as e:
                db("DELETE FROM trend_meta WHERE region=?", (region,))
                msg = str(e)
                if "insufficient" in msg.lower():
                    msg = "Підключені канали не мають права на пошук. Натисніть «Підключити знову» в «Мої канали» і дозвольте перегляд, або додайте YT_API_KEY у Render → Environment."
                db("INSERT INTO trend_meta(region,fetched,tried,err) VALUES(?,?,?,?)", (region, 0, now, msg[:200]))
    finally:
        TREND_LOCK.release()

def get_trends(region="all", sort="views", theme="", limit=40):
    now = time.time()
    regs = list(REGIONS) if region == "all" else ([region] if region in REGIONS else list(REGIONS))
    items = []
    for r, data in db("SELECT region,data FROM trend_videos"):
        if r in regs:
            it = json.loads(data); it["region"] = r
            age = max(0.5, (now - calendar.timegm(time.strptime(it["at"], "%Y-%m-%dT%H:%M:%SZ"))) / 3600)
            if age > 30:
                continue
            it["age_h"] = round(age, 1); it["speed"] = round(it["views"] / age)
            kind = "short" if 0 < it["dur"] <= 180 else "long"
            lo, hi = RPM[r][kind]
            it["kind"] = kind; it["est"] = [round(it["views"] * lo / 1000, 2), round(it["views"] * hi / 1000, 2)]
            items.append(it)
    tally = {}
    for it in items:
        for t in it["themes"]:
            a = tally.setdefault(t, {"key": t, "name": THEMES.get(t, ("Інше",))[0], "count": 0, "views": 0})
            a["count"] += 1; a["views"] += it["views"]
    themes = sorted(tally.values(), key=lambda a: a["views"], reverse=True)
    if theme:
        items = [i for i in items if theme in i["themes"]]
    items.sort(key=lambda i: i["speed" if sort == "speed" else "views"], reverse=True)
    totals = {"videos": len(items), "views": sum(i["views"] for i in items),
              "est": [round(sum(i["est"][0] for i in items)), round(sum(i["est"][1] for i in items))]}
    meta = db("SELECT region,fetched,tried,err FROM trend_meta")
    return {"items": items[:limit], "themes": themes, "totals": totals,
            "fetched": max([m[1] or 0 for m in meta] or [0]), "tried": max([m[2] or 0 for m in meta] or [0]),
            "err": next((m[3] for m in meta if m[3]), "")}
