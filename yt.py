"""Акаунти (вхід через Google), особисті ключі та завантаження відео в YouTube.
Лише стандартна бібліотека (+ pg8000, якщо задано DATABASE_URL)."""
import os, json, time, secrets, sqlite3, http.client
import urllib.request, urllib.parse, urllib.error

ROOT = os.path.dirname(os.path.abspath(__file__))
CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "")
BASE_URL = os.environ.get("BASE_URL", "http://localhost:8000").rstrip("/")
DATABASE_URL = os.environ.get("DATABASE_URL", "")
SCOPES = "openid email https://www.googleapis.com/auth/youtube.upload"
CHUNK = 8 * 1024 * 1024  # кратне 256 КБ, як вимагає YouTube


def enabled():
    return bool(CLIENT_ID and CLIENT_SECRET)

# ---------- база даних (SQLite локально, Postgres на Render) ----------
def _conn():
    if DATABASE_URL:
        import pg8000.dbapi
        u = urllib.parse.urlparse(DATABASE_URL)
        return pg8000.dbapi.connect(user=urllib.parse.unquote(u.username), password=urllib.parse.unquote(u.password),
                                    host=u.hostname, port=u.port or 5432, database=u.path[1:], ssl_context=True)
    return sqlite3.connect(os.path.join(ROOT, "fv.db"))

def db(sql, args=()):
    c = _conn()
    try:
        cur = c.cursor()
        cur.execute(sql.replace("?", "%s") if DATABASE_URL else sql, args)
        rows = cur.fetchall() if cur.description else []
        c.commit()
        return rows
    finally:
        c.close()

def init_db():
    db("CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT, refresh_token TEXT, api_key TEXT, created BIGINT)")
    db("CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id TEXT, created BIGINT)")

def _user(row):
    return {"id": row[0], "email": row[1], "refresh_token": row[2], "api_key": row[3]} if row else None

def user_by_key(key):
    if not key.startswith("fv_"):
        return None
    return _user((db("SELECT id,email,refresh_token,api_key FROM users WHERE api_key=?", (key,)) or [None])[0])

def user_by_session(tok):
    if not tok:
        return None
    r = db("SELECT u.id,u.email,u.refresh_token,u.api_key FROM sessions s JOIN users u ON u.id=s.user_id "
           "WHERE s.token=? AND s.created>?", (tok, int(time.time()) - 30 * 86400))
    return _user(r[0] if r else None)

def new_session(uid):
    tok = secrets.token_urlsafe(32)
    db("INSERT INTO sessions(token,user_id,created) VALUES(?,?,?)", (tok, uid, int(time.time())))
    return tok

def end_session(tok):
    db("DELETE FROM sessions WHERE token=?", (tok,))

def reset_key(uid):
    k = "fv_" + secrets.token_urlsafe(24)
    db("UPDATE users SET api_key=? WHERE id=?", (k, uid))
    return k

def forget(uid):
    db("UPDATE users SET refresh_token='' WHERE id=?", (uid,))

# ---------- Google OAuth ----------
def _post(url, data):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(),
                                 {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode("utf-8", "ignore")[:300])

def login_url(state):
    q = urllib.parse.urlencode({"client_id": CLIENT_ID, "redirect_uri": BASE_URL + "/auth/callback",
                                "response_type": "code", "scope": SCOPES, "access_type": "offline",
                                "prompt": "consent", "state": state})
    return "https://accounts.google.com/o/oauth2/v2/auth?" + q

def finish_login(code):
    """Обмін коду на токени, створення/оновлення користувача. Повертає id користувача."""
    t = _post("https://oauth2.googleapis.com/token", {
        "code": code, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "redirect_uri": BASE_URL + "/auth/callback", "grant_type": "authorization_code"})
    req = urllib.request.Request("https://openidconnect.googleapis.com/v1/userinfo",
                                 headers={"Authorization": "Bearer " + t["access_token"]})
    with urllib.request.urlopen(req, timeout=30) as r:
        info = json.loads(r.read())
    uid, email = info["sub"], info.get("email", "")
    if "https://www.googleapis.com/auth/youtube.upload" not in t.get("scope", ""):
        raise RuntimeError("Не надано дозвіл на завантаження відео в YouTube. Спробуйте ще раз і поставте всі галочки.")
    rt = t.get("refresh_token", "")
    if db("SELECT id FROM users WHERE id=?", (uid,)):
        if rt:
            db("UPDATE users SET email=?, refresh_token=? WHERE id=?", (email, rt, uid))
        else:
            db("UPDATE users SET email=? WHERE id=?", (email, uid))
    else:
        db("INSERT INTO users(id,email,refresh_token,api_key,created) VALUES(?,?,?,?,?)",
           (uid, email, rt, "fv_" + secrets.token_urlsafe(24), int(time.time())))
    return uid

def access_token(user):
    if not user["refresh_token"]:
        raise RuntimeError("YouTube не підключено. Натисніть «Підключити YouTube» ще раз.")
    try:
        return _post("https://oauth2.googleapis.com/token", {
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "refresh_token": user["refresh_token"], "grant_type": "refresh_token"})["access_token"]
    except RuntimeError as e:
        if "invalid_grant" in str(e):
            forget(user["id"])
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
