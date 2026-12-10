"""Акаунти (вхід через Google), особисті ключі та завантаження відео в YouTube.
Лише стандартна бібліотека (+ pg8000, якщо задано DATABASE_URL)."""
import os, re, json, time, secrets, sqlite3, http.client, threading, calendar
import urllib.request, urllib.parse, urllib.error

ROOT = os.path.dirname(os.path.abspath(__file__))
CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
ADMINS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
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
                "google_email TEXT DEFAULT ''", "top_videos TEXT DEFAULT ''", "x_refresh TEXT DEFAULT ''", "x_name TEXT DEFAULT ''"):
        try:
            db("ALTER TABLE channels ADD COLUMN " + col)
        except Exception:
            pass  # колонка вже існує
    for col in ("status TEXT DEFAULT 'approved'", "is_admin INTEGER DEFAULT 0", "note TEXT DEFAULT ''", "requested BIGINT DEFAULT 0"):
        try:
            db("ALTER TABLE users ADD COLUMN " + col)  # наявні користувачі лишаються зі статусом approved
        except Exception:
            pass
    if ADMINS:
        for em in ADMINS:
            db("UPDATE users SET is_admin=1, status='approved' WHERE lower(email)=?", (em,))
    elif not db("SELECT id FROM users WHERE is_admin=1"):  # адміна немає: власником стає найстаріший користувач
        old = db("SELECT id FROM users ORDER BY created LIMIT 1")
        if old:
            db("UPDATE users SET is_admin=1, status='approved' WHERE id=?", (old[0][0],))
    db("CREATE TABLE IF NOT EXISTS snaps(channel_id TEXT, t BIGINT, subs BIGINT, views BIGINT, videos BIGINT, vids TEXT, PRIMARY KEY(channel_id, t))")
    db("CREATE TABLE IF NOT EXISTS watch(user_id TEXT, channel_id TEXT, title TEXT, thumb TEXT, added BIGINT, PRIMARY KEY(user_id, channel_id))")
    db("CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, user_id TEXT, date TEXT, project TEXT, title TEXT, action TEXT, "
       "status TEXT DEFAULT 'plan', note TEXT DEFAULT '', created BIGINT, updated BIGINT)")
    try:
        db("ALTER TABLE tasks ADD COLUMN time TEXT DEFAULT ''")
    except Exception:
        pass  # колонка вже існує
    # міграція: старий єдиний ключ користувача стає першим каналом
    for uid, rt, key in db("SELECT id,refresh_token,api_key FROM users"):
        if key and not db("SELECT id FROM channels WHERE user_id=?", (uid,)):
            add_channel(uid, "Канал 1", rt or "", api_key=key)

CH_COLS = "id,user_id,label,refresh_token,api_key,google_email,x_refresh,x_name"

def _ch(r):
    return {"id": r[0], "user_id": r[1], "label": r[2], "refresh_token": r[3], "api_key": r[4],
            "google_email": (r[5] if len(r) > 5 else "") or "",
            "x_refresh": (r[6] if len(r) > 6 else "") or "", "x_name": (r[7] if len(r) > 7 else "") or ""} if r else None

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

def set_x(cid, uid, refresh, name):
    db("UPDATE channels SET x_refresh=?, x_name=? WHERE id=? AND user_id=?", (refresh, name, cid, uid))

def save_x_refresh(cid, refresh):
    db("UPDATE channels SET x_refresh=? WHERE id=?", (refresh, cid))

def forget_x(cid):
    db("UPDATE channels SET x_refresh='' WHERE id=?", (cid,))

def forget_channel(cid):
    db("UPDATE channels SET refresh_token='' WHERE id=?", (cid,))

def _u(r):
    return {"id": r[0], "email": r[1], "status": r[2] or "approved", "admin": bool(r[3])}

def user_by_id(uid):
    r = db("SELECT id,email,status,is_admin FROM users WHERE id=?", (uid,))
    return _u(r[0]) if r else None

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
    r = db("SELECT u.id,u.email,u.status,u.is_admin FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.created>?",
           (tok, int(time.time()) - 30 * 86400))
    return _u(r[0]) if r else None

def upsert_user(info):
    """Вхід через Google. Новий користувач отримує статус pending, доки власник не відкриє доступ."""
    uid, em = info["id"], info["email"]
    is_adm = em.lower() in ADMINS
    if db("SELECT id FROM users WHERE id=?", (uid,)):
        db("UPDATE users SET email=? WHERE id=?", (em, uid))
        if is_adm:
            db("UPDATE users SET is_admin=1, status='approved' WHERE id=?", (uid,))
    else:
        first = not ADMINS and not db("SELECT id FROM users WHERE is_admin=1")  # перша установка: власник — той, хто зайшов першим
        adm = is_adm or first
        db("INSERT INTO users(id,email,refresh_token,api_key,created,status,is_admin,note,requested) VALUES(?,?,?,?,?,?,?,?,?)",
           (uid, em, "", "", int(time.time()), "approved" if adm else "pending", 1 if adm else 0, "", int(time.time())))
    _sess.clear()
    return uid

# ---------- доступ (адмінка) ----------
def list_users():
    rows = db("SELECT u.id,u.email,u.status,u.is_admin,u.note,u.requested,u.created,"
              "(SELECT COUNT(*) FROM channels c WHERE c.user_id=u.id) FROM users u ORDER BY u.requested DESC, u.created DESC")
    return [{"id": r[0], "email": r[1], "status": r[2] or "approved", "admin": bool(r[3]), "note": r[4] or "",
             "at": r[5] or r[6] or 0, "channels": r[7]} for r in rows]

def pending_count():
    return db("SELECT COUNT(*) FROM users WHERE status='pending'")[0][0]

def set_status(uid, status):
    db("UPDATE users SET status=? WHERE id=?", (status, uid))
    if status != "approved":
        db("DELETE FROM sessions WHERE user_id=?", (uid,))
    _sess.clear()

def delete_user(uid):
    for t in ("sessions", "watch"):
        db(f"DELETE FROM {t} WHERE user_id=?", (uid,))
    db("DELETE FROM channels WHERE user_id=?", (uid,))
    db("DELETE FROM users WHERE id=?", (uid,))
    _sess.clear()

def set_note(uid, text):
    db("UPDATE users SET note=? WHERE id=?", (text[:300], uid))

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


# ---------- графік задач (по днях, спільний для всіх проєктів користувача) ----------
TASK_COLS = "id,user_id,date,project,title,action,status,note,created,updated,time"
TASK_STATUSES = {"plan", "done", "failed", "skipped"}

def _task(r):
    return {"id": r[0], "date": r[2], "project": r[3] or "", "title": r[4], "action": r[5] or "",
            "status": r[6] or "plan", "note": r[7] or "", "created": r[8], "updated": r[9],
            "time": (r[10] if len(r) > 10 else "") or ""} if r else None

def tasks_list(uid, date=None, date_from=None, date_to=None):
    if date:
        rows = db(f"SELECT {TASK_COLS} FROM tasks WHERE user_id=? AND date=? ORDER BY (time='') ,time,created", (uid, date))
    elif date_from and date_to:
        rows = db(f"SELECT {TASK_COLS} FROM tasks WHERE user_id=? AND date>=? AND date<=? ORDER BY date,(time=''),time,created",
                   (uid, date_from, date_to))
    else:
        rows = db(f"SELECT {TASK_COLS} FROM tasks WHERE user_id=? ORDER BY date,(time=''),time,created", (uid,))
    return [_task(r) for r in rows]

def task_add(uid, date, project, title, action, time_=""):
    tid = secrets.token_hex(5)
    now = int(time.time())
    db("INSERT INTO tasks(id,user_id,date,project,title,action,status,note,created,updated,time) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
       (tid, uid, date, (project or "").strip()[:60], title.strip()[:200], (action or "").strip()[:2000], "plan", "", now, now,
        (time_ or "").strip()[:5]))
    return _task((db(f"SELECT {TASK_COLS} FROM tasks WHERE id=?", (tid,)) or [None])[0])

def task_update(uid, tid, fields):
    row = (db(f"SELECT {TASK_COLS} FROM tasks WHERE id=? AND user_id=?", (tid, uid)) or [None])[0]
    if not row:
        return None
    sets, args = [], []
    if "status" in fields and fields["status"] in TASK_STATUSES:
        sets.append("status=?"); args.append(fields["status"])
    for k in ("title", "action", "project", "date", "note", "time"):
        if k in fields:
            sets.append(f"{k}=?"); args.append(str(fields[k])[:2000])
    if sets:
        sets.append("updated=?"); args.append(int(time.time()))
        args += [tid, uid]
        db(f"UPDATE tasks SET {','.join(sets)} WHERE id=? AND user_id=?", tuple(args))
    return _task((db(f"SELECT {TASK_COLS} FROM tasks WHERE id=?", (tid,)) or [None])[0])

def task_projects(uid, limit=50):
    """Проєкти, якими реально користувались, найновіші спочатку (без повторів)."""
    rows = db("SELECT project, MAX(created) FROM tasks WHERE user_id=? AND project<>'' GROUP BY project ORDER BY MAX(created) DESC LIMIT ?",
              (uid, limit))
    return [r[0] for r in rows]

def task_delete(uid, tid):
    before = db("SELECT id FROM tasks WHERE id=? AND user_id=?", (tid, uid))
    db("DELETE FROM tasks WHERE id=? AND user_id=?", (tid, uid))
    return bool(before)


# ---------- аналітика будь-якого каналу YouTube ----------
# Орієнтовний RPM, $ за 1000 переглядів (мін, макс), якщо відео монетизоване. ПРИБЛИЗНІ ринкові діапазони, не дані YouTube.
RPM = {
    "US": {"long": (4.0, 10.0), "short": (0.05, 0.20)},
    "DE": {"long": (3.5, 8.0), "short": (0.04, 0.15)},
    "FR": {"long": (2.0, 5.0), "short": (0.03, 0.10)},
    "ES": {"long": (1.5, 3.5), "short": (0.02, 0.07)},
    "OTHER": {"long": (1.0, 3.0), "short": (0.01, 0.05)},
}
_PUB = {"tok": None, "cands": [], "t": 0}
_CORE, _RES = {}, {}   # кеші в памʼяті: аналіз каналу (30 хв), результати пошуку (24 год)
CORE_TTL = 1800

def _dur(iso):
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0) if m else 0

def _trend_tokens():
    """Токени підключених каналів (для публічних запитів), якщо немає YT_API_KEY."""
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

NOKEY = "Додайте змінну YT_API_KEY у Render → Environment (ключ YouTube Data API v3)."

def _pub(path, params):
    """Публічний запит до YouTube: за YT_API_KEY, а якщо його немає — за токеном підключеного каналу."""
    if os.environ.get("YT_API_KEY"):
        return _yt_get(path, params, None)
    if _PUB["tok"] is None or time.time() - _PUB["t"] > 2700:
        toks = _trend_tokens()
        if not toks:
            raise RuntimeError(NOKEY)
        _PUB.update(tok=toks[0], cands=toks[1:], t=time.time())
    try:
        return _call(path, params, _PUB)
    except RuntimeError as e:
        if "insufficient" in str(e).lower():
            raise RuntimeError("Підключені канали не мають права на перегляд чужих каналів. " + NOKEY)
        raise

def _chan(it):
    sn, st = it.get("snippet", {}), it.get("statistics", {})
    th = sn.get("thumbnails", {})
    return {"id": it["id"], "title": sn.get("title", "")[:100], "desc": sn.get("description", "")[:300],
            "handle": sn.get("customUrl", "")[:60], "country": sn.get("country", ""),
            "thumb": (th.get("high") or th.get("medium") or th.get("default") or {}).get("url", ""),
            "created": sn.get("publishedAt", "")[:10], "subs": int(st.get("subscriberCount", 0)),
            "views": int(st.get("viewCount", 0)), "videos": int(st.get("videoCount", 0)),
            "hidden_subs": bool(st.get("hiddenSubscriberCount"))}

def find_channels(q):
    """Назва, @handle, посилання або ID -> список каналів. Пошук за назвою коштує 100 одиниць квоти, решта — 1."""
    q = q.strip()[:200]
    if len(q) < 2:
        raise RuntimeError("Введіть назву каналу, @handle або посилання")
    key = q.lower()
    hit = _RES.get(key)
    if hit and time.time() - hit[0] < 86400:
        return hit[1]
    m = re.search(r"(UC[\w-]{22})", q)
    h = re.search(r"youtube\.com/(@[^/?#\s]+)", q) or re.fullmatch(r"(@[^/?#\s]+)", q)
    base = {"part": "snippet,statistics"}
    if m:
        d = _pub("channels", {**base, "id": m.group(1)})
    elif h:
        d = _pub("channels", {**base, "forHandle": urllib.parse.unquote(h.group(1))})
    else:
        s = _pub("search", {"part": "snippet", "type": "channel", "q": q, "maxResults": 6})
        ids = ",".join(i["id"]["channelId"] for i in s.get("items", []) if i.get("id", {}).get("channelId"))
        d = _pub("channels", {**base, "id": ids}) if ids else {"items": []}
    res = [_chan(i) for i in d.get("items", [])]
    _RES[key] = (time.time(), res)
    return res

def fetch_channel(cid, pages=3):
    d = _pub("channels", {"part": "snippet,statistics,contentDetails", "id": cid})
    if not d.get("items"):
        raise RuntimeError("Канал не знайдено")
    it = d["items"][0]
    ch = _chan(it)
    ids, token = [], None
    try:
        up = it["contentDetails"]["relatedPlaylists"]["uploads"]
        for _ in range(pages):
            p = {"part": "contentDetails", "playlistId": up, "maxResults": 50}
            if token:
                p["pageToken"] = token
            pl = _pub("playlistItems", p)
            ids += [x["contentDetails"]["videoId"] for x in pl.get("items", [])]
            token = pl.get("nextPageToken")
            if not token:
                break
    except RuntimeError as e:
        if "quota" in str(e).lower() or "ліміт" in str(e):
            raise
    videos = []
    for i in range(0, len(ids), 50):
        vs = _pub("videos", {"part": "snippet,statistics,contentDetails", "id": ",".join(ids[i:i + 50])})
        for v in vs.get("items", []):
            s2, sn = v.get("statistics", {}), v["snippet"]
            th = sn.get("thumbnails", {})
            videos.append({"id": v["id"], "title": sn.get("title", "")[:120],
                           "thumb": (th.get("medium") or th.get("default") or {}).get("url", ""),
                           "at": sn.get("publishedAt", "")[:19] + "Z", "views": int(s2.get("viewCount", 0)),
                           "likes": int(s2.get("likeCount", 0)), "comments": int(s2.get("commentCount", 0)),
                           "dur": _dur(v.get("contentDetails", {}).get("duration"))})
    videos.sort(key=lambda x: x["at"], reverse=True)
    return {"channel": ch, "videos": videos, "fetched": int(time.time())}

def store_snapshot(core, force=False, min_gap=1200):
    cid, now = core["channel"]["id"], int(time.time())
    last = db("SELECT MAX(t) FROM snaps WHERE channel_id=?", (cid,))[0][0] or 0
    if now - last < min_gap and not force:
        return
    ch = core["channel"]
    vids = {v["id"]: v["views"] for v in core["videos"][:30]}
    db("INSERT INTO snaps(channel_id,t,subs,views,videos,vids) VALUES(?,?,?,?,?,?)",
       (cid, now, ch["subs"], ch["views"], ch["videos"], json.dumps(vids)))

def _live(cid, core):
    """Приріст за 1 год / 24 год / 7 днів і швидкозростаючі відео — з наших знімків статистики."""
    now = int(time.time())
    rows = db("SELECT t,subs,views,videos,vids FROM snaps WHERE channel_id=? AND t>? ORDER BY t", (cid, now - 14 * 86400))
    hist = [{"t": r[0], "subs": r[1], "views": r[2], "videos": r[3]} for r in rows][-300:]
    out = {"history": hist, "deltas": {}, "gainers": {"hours": 0, "items": []}, "snapshots": len(rows)}
    if len(rows) < 2:
        return out
    last = rows[-1]
    def pick(lo, hi, target):
        best = None
        for r in rows[:-1]:
            el = (last[0] - r[0]) / 3600
            if lo <= el <= hi and (best is None or abs(el - target) < abs((last[0] - best[0]) / 3600 - target)):
                best = r
        return best
    for key, lo, hi, tg in (("h1", 0.33, 1.75, 1), ("h24", 18, 30, 24), ("d7", 144, 192, 168)):
        r = pick(lo, hi, tg)
        if r:
            out["deltas"][key] = {"hours": round((last[0] - r[0]) / 3600, 2), "views": last[2] - r[2], "subs": last[1] - r[1]}
    ref = pick(18, 30, 24) or next((r for r in rows[:-1] if (last[0] - r[0]) >= 2 * 3600), None)
    if ref:
        el = (last[0] - ref[0]) / 3600
        a, b = json.loads(last[4] or "{}"), json.loads(ref[4] or "{}")
        titles = {v["id"]: v for v in core["videos"]}
        g = sorted(({"id": k, "gain": a[k] - b[k], "title": titles[k]["title"], "thumb": titles[k]["thumb"]}
                    for k in a if k in b and k in titles and a[k] > b[k]), key=lambda x: x["gain"], reverse=True)[:8]
        for x in g:
            x["per_hour"] = round(x["gain"] / el, 1)
        out["gainers"] = {"hours": round(el, 1), "items": g}
    return out

def analyze(cid, force=False):
    hit = _CORE.get(cid)
    if not hit or force or time.time() - hit["fetched"] > CORE_TTL:
        hit = _CORE[cid] = fetch_channel(cid)
        store_snapshot(hit)
    return {**hit, **_live(cid, hit), "rpm": RPM, "age": int(time.time()) - hit["fetched"]}

def light_snapshot(cid):
    """Дешевий знімок для каналів у стеженні (~3 одиниці квоти)."""
    core = fetch_channel(cid, pages=1)
    _CORE[cid] = {**core, "videos": core["videos"]} if cid in _CORE and len(_CORE[cid]["videos"]) > len(core["videos"]) else core
    store_snapshot(core, min_gap=3000)

# ---------- стеження ----------
def watch_set(uid, ch, on):
    db("DELETE FROM watch WHERE user_id=? AND channel_id=?", (uid, ch["id"]))
    if on:
        if db("SELECT COUNT(*) FROM watch WHERE user_id=?", (uid,))[0][0] >= 12:
            raise RuntimeError("У стеженні може бути до 12 каналів")
        db("INSERT INTO watch(user_id,channel_id,title,thumb,added) VALUES(?,?,?,?,?)", (uid, ch["id"], ch["title"], ch["thumb"], int(time.time())))

def watch_ids(uid):
    return [r[0] for r in db("SELECT channel_id FROM watch WHERE user_id=?", (uid,))]

def watch_list(uid):
    rows = db("SELECT channel_id,title,thumb FROM watch WHERE user_id=? ORDER BY added", (uid,))
    if not rows:
        return []
    ids = [r[0] for r in rows]
    snaps = {}
    for cid, t, s, v in db("SELECT channel_id,t,subs,views FROM snaps WHERE t>? AND channel_id IN (%s) ORDER BY t" % ",".join("?" * len(ids)),
                           (int(time.time()) - 3 * 86400, *ids)):
        snaps.setdefault(cid, []).append((t, s, v))
    out = []
    for cid, title, thumb in rows:
        sn = snaps.get(cid, [])
        item = {"id": cid, "title": title, "thumb": thumb, "subs": 0, "views": 0, "d_views": None, "d_hours": 0}
        if sn:
            last = sn[-1]; item["subs"], item["views"] = last[1], last[2]
            ref = min((r for r in sn[:-1] if last[0] - r[0] >= 3600), key=lambda r: abs((last[0] - r[0]) - 86400), default=None)
            if ref:
                item["d_views"] = last[2] - ref[2]; item["d_hours"] = round((last[0] - ref[0]) / 3600, 1)
        out.append(item)
    return out

def watched_channel_ids(limit=40):
    return [r[0] for r in db("SELECT DISTINCT channel_id FROM watch")][:limit]

def last_snap_time(cid):
    return db("SELECT MAX(t) FROM snaps WHERE channel_id=?", (cid,))[0][0] or 0

def prune_snaps(days=30):
    db("DELETE FROM snaps WHERE t<?", (int(time.time()) - days * 86400,))
