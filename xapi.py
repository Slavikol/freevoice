"""Публікація відео в X (Twitter): OAuth 2.0 з PKCE, завантаження відео (media v2) і створення допису.
Лише стандартна бібліотека. Налаштування через змінні оточення Render: X_CLIENT_ID (обовʼязково), X_CLIENT_SECRET (для confidential-додатка).
Redirect URI в налаштуваннях X-додатка: <BASE_URL>/auth/x/callback"""
import os, json, time, base64, hashlib, secrets, uuid
import urllib.request, urllib.parse, urllib.error
import yt

CLIENT_ID = os.environ.get("X_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("X_CLIENT_SECRET", "")
SCOPES = "tweet.read tweet.write users.read media.write offline.access"
API = "https://api.x.com"
CHUNK = 4 * 1024 * 1024  # X приймає до 5 МБ на один append


def enabled():
    return bool(CLIENT_ID)


# ---------- OAuth 2.0 + PKCE ----------
def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def login_url(state, challenge):
    q = urllib.parse.urlencode({"response_type": "code", "client_id": CLIENT_ID, "redirect_uri": yt.BASE_URL + "/auth/x/callback",
                                "scope": SCOPES, "state": state, "code_challenge": challenge, "code_challenge_method": "S256"})
    return "https://x.com/i/oauth2/authorize?" + q


def _err(body):
    try:
        e = json.loads(body)
        return (e.get("detail") or e.get("error_description") or e.get("title") or e.get("error") or str(e))[:250]
    except Exception:
        return body.decode("utf-8", "ignore")[:250] if isinstance(body, bytes) else str(body)[:250]


def _token(data):
    h = {"Content-Type": "application/x-www-form-urlencoded"}
    if CLIENT_SECRET:
        h["Authorization"] = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    else:
        data = {**data, "client_id": CLIENT_ID}
    req = urllib.request.Request(API + "/2/oauth2/token", urllib.parse.urlencode(data).encode(), h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError("X: " + _err(e.read()))


def _get(path, token):
    req = urllib.request.Request(API + path, headers={"Authorization": "Bearer " + token})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError("X: " + _err(e.read()))


def finish_login(code, verifier):
    """Обмін коду на токени. Повертає {refresh_token, username}."""
    t = _token({"grant_type": "authorization_code", "code": code, "redirect_uri": yt.BASE_URL + "/auth/x/callback", "code_verifier": verifier})
    if not t.get("refresh_token"):
        raise RuntimeError("X не видав refresh-токен (потрібен дозвіл offline.access)")
    me = _get("/2/users/me", t["access_token"])
    return {"refresh_token": t["refresh_token"], "username": (me.get("data") or {}).get("username", "")}


def access_token(ch):
    """ch — канал із полями id, x_refresh. X обертає refresh-токен: новий одразу зберігаємо."""
    if not ch.get("x_refresh"):
        raise RuntimeError("X не підключено для цього каналу")
    try:
        t = _token({"grant_type": "refresh_token", "refresh_token": ch["x_refresh"]})
    except RuntimeError as e:
        if "invalid" in str(e).lower():
            yt.forget_x(ch["id"])
            raise RuntimeError("Доступ до X закінчився. Підключіть X ще раз.")
        raise
    if t.get("refresh_token"):
        yt.save_x_refresh(ch["id"], t["refresh_token"])
        ch["x_refresh"] = t["refresh_token"]
    return t["access_token"]


# ---------- завантаження відео (media v2: initialize, append, finalize, status) ----------
def _json_req(method, path, token, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data, {"Authorization": "Bearer " + token, "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError("X: " + _err(e.read()))


def _multipart(fields, fname, data):
    b = uuid.uuid4().hex
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += f'--{b}\r\nContent-Disposition: form-data; name="media"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    out += data + f"\r\n--{b}--\r\n".encode()
    return bytes(out), "multipart/form-data; boundary=" + b


def upload_video(path, token, progress=None):
    """Повертає media_id відео, готового до прикріплення до допису."""
    size = os.path.getsize(path)
    if size == 0:
        raise RuntimeError("Файл порожній")
    init = _json_req("POST", "/2/media/upload/initialize", token,
                     {"media_type": "video/mp4", "total_bytes": size, "media_category": "tweet_video"})
    mid = (init.get("data") or init).get("id")
    if not mid:
        raise RuntimeError("X не повернув id медіа")
    sent, idx = 0, 0
    with open(path, "rb") as f:
        while sent < size:
            data = f.read(CHUNK)
            body, ct = _multipart({"segment_index": idx}, "video.mp4", data)
            for attempt in range(3):
                req = urllib.request.Request(f"{API}/2/media/upload/{mid}/append", body, {"Authorization": "Bearer " + token, "Content-Type": ct})
                try:
                    urllib.request.urlopen(req, timeout=120).read()
                    break
                except urllib.error.HTTPError as e:
                    if e.code < 500 or attempt == 2:
                        raise RuntimeError("X: " + _err(e.read()))
                except OSError:
                    if attempt == 2:
                        raise RuntimeError("Збій з'єднання з X")
                time.sleep(2 * (attempt + 1))
            sent += len(data); idx += 1
            if progress:
                progress(sent / size)
    fin = _json_req("POST", f"/2/media/upload/{mid}/finalize", token)
    info = (fin.get("data") or fin).get("processing_info")
    for _ in range(60):  # до ~5 хв обробки відео
        if not info or info.get("state") == "succeeded":
            break
        if info.get("state") == "failed":
            raise RuntimeError("X не прийняв відео: " + str((info.get("error") or {}).get("message", ""))[:150])
        time.sleep(max(2, min(10, int(info.get("check_after_secs", 5)))))
        st = _get(f"/2/media/upload?command=STATUS&media_id={mid}", token)
        info = (st.get("data") or st).get("processing_info")
    return mid


def post(token, text, media_id=None):
    """Створює допис. Повертає id допису."""
    body = {"text": text}
    if media_id:
        body["media"] = {"media_ids": [media_id]}
    r = _json_req("POST", "/2/tweets", token, body)
    return (r.get("data") or {}).get("id", "")


def fit_text(text, link=""):
    """Допис ≤ 280 символів; посилання X рахує як 23."""
    text = " ".join((text or "").split())
    room = 280 - (24 if link else 0)
    if len(text) > room:
        text = text[:room - 1].rstrip() + "…"
    return (text + " " + link).strip()


# ---------- статистика акаунтів X ----------
def init_db():
    yt.db("CREATE TABLE IF NOT EXISTS x_stats(channel_id TEXT PRIMARY KEY, t BIGINT, err TEXT, data TEXT)")
    yt.db("CREATE TABLE IF NOT EXISTS x_history(channel_id TEXT, day BIGINT, followers BIGINT, posts BIGINT, impr BIGINT, likes BIGINT, PRIMARY KEY(channel_id, day))")


def refresh_stats(ch):
    """Оновлює статистику акаунта X (2 запити до API) і пише денний знімок. Помилку зберігає в x_stats.err."""
    now = int(time.time())
    try:
        tok = access_token(ch)
        me = _get("/2/users/me?" + urllib.parse.urlencode({"user.fields": "public_metrics,profile_image_url,name,username"}), tok).get("data") or {}
        if not me.get("id"):
            raise RuntimeError("X не повернув дані акаунта")
        pm = me.get("public_metrics") or {}
        recent = []
        try:
            tw = _get(f"/2/users/{me['id']}/tweets?" + urllib.parse.urlencode(
                {"max_results": 20, "exclude": "retweets,replies", "tweet.fields": "created_at,public_metrics"}), tok)
            for t in tw.get("data") or []:
                m = t.get("public_metrics") or {}
                recent.append({"id": t["id"], "text": (t.get("text") or "")[:140], "at": (t.get("created_at") or "")[:10],
                               "impr": int(m.get("impression_count", 0)), "likes": int(m.get("like_count", 0)),
                               "reposts": int(m.get("retweet_count", 0)), "replies": int(m.get("reply_count", 0)),
                               "quotes": int(m.get("quote_count", 0)), "bookmarks": int(m.get("bookmark_count", 0))})
        except RuntimeError:
            pass  # дані акаунта важливіші за список дописів
        top = sorted(recent, key=lambda x: x["impr"], reverse=True)[:5]
        data = {"id": me["id"], "username": me.get("username", ""), "name": me.get("name", ""),
                "thumb": (me.get("profile_image_url") or "").replace("_normal", "_200x200"),
                "followers": int(pm.get("followers_count", 0)), "following": int(pm.get("following_count", 0)),
                "posts": int(pm.get("tweet_count", 0)), "recent": recent, "top": top}
        yt.db("DELETE FROM x_stats WHERE channel_id=?", (ch["id"],))
        yt.db("INSERT INTO x_stats(channel_id,t,err,data) VALUES(?,?,?,?)", (ch["id"], now, "", json.dumps(data)))
        day = now // 86400
        yt.db("DELETE FROM x_history WHERE channel_id=? AND day=?", (ch["id"], day))
        yt.db("INSERT INTO x_history(channel_id,day,followers,posts,impr,likes) VALUES(?,?,?,?,?,?)",
              (ch["id"], day, data["followers"], data["posts"], sum(r["impr"] for r in recent), sum(r["likes"] for r in recent)))
        return ""
    except Exception as e:
        msg = str(e)[:200]
        old = yt.db("SELECT data FROM x_stats WHERE channel_id=?", (ch["id"],))
        yt.db("DELETE FROM x_stats WHERE channel_id=?", (ch["id"],))
        yt.db("INSERT INTO x_stats(channel_id,t,err,data) VALUES(?,?,?,?)", (ch["id"], now, msg, old[0][0] if old else ""))
        return msg


def user_xstats(uid, history_days=90):
    out = []
    for c in yt.channels(uid):
        if not c.get("x_refresh"):
            continue
        r = yt.db("SELECT t,err,data FROM x_stats WHERE channel_id=?", (c["id"],))
        d = json.loads(r[0][2]) if r and r[0][2] else {}
        hist = [{"day": a, "followers": f, "posts": p, "impr": i, "likes": l} for a, f, p, i, l in
                yt.db("SELECT day,followers,posts,impr,likes FROM x_history WHERE channel_id=? AND day>? ORDER BY day",
                      (c["id"], int(time.time()) // 86400 - history_days))]
        out.append({"id": c["id"], "label": c["label"], "username": d.get("username") or c.get("x_name", ""), "title": d.get("name", ""),
                    "thumb": d.get("thumb", ""), "followers": d.get("followers", 0), "following": d.get("following", 0),
                    "posts": d.get("posts", 0), "recent": d.get("recent", []), "top": d.get("top", []),
                    "stats_t": (r[0][0] if r else 0) or 0, "err": (r[0][1] if r else "") or "", "history": hist})
    return out


def stale_x(uid, older=3600):
    """Канали користувача з підключеним X, статистику яких давно не оновлювали."""
    res = []
    for c in yt.channels(uid):
        if c.get("x_refresh"):
            r = yt.db("SELECT t FROM x_stats WHERE channel_id=?", (c["id"],))
            if not r or time.time() - (r[0][0] or 0) > older:
                res.append(c)
    return res


def all_stale_x(older=3300):
    """Усі канали з підключеним X (усіх користувачів), статистику яких не оновлювали більше `older` секунд."""
    res = []
    for r in yt.db("SELECT id FROM channels WHERE x_refresh<>''"):
        t = yt.db("SELECT t FROM x_stats WHERE channel_id=?", (r[0],))
        if not t or time.time() - (t[0][0] or 0) > older:
            c = yt._ch((yt.db(f"SELECT {yt.CH_COLS} FROM channels WHERE id=?", (r[0],)) or [None])[0])
            if c:
                res.append(c)
    return res


def leaderboard(sort="followers", limit=50):
    """Рейтинг акаунтів X спільноти (лише канали, які дозволили показ у рейтингу)."""
    rows = yt.db("SELECT s.data FROM x_stats s JOIN channels c ON c.id=s.channel_id WHERE c.x_refresh<>'' AND c.public=1 AND s.data<>''")
    best = {}
    for (raw,) in rows:
        d = json.loads(raw)
        if not d.get("id"):
            continue
        d["impr"] = sum(r["impr"] for r in d.get("recent", []))
        d["likes"] = sum(r["likes"] for r in d.get("recent", []))
        d.pop("recent", None); d.pop("top", None)
        if d["id"] not in best or d["followers"] > best[d["id"]]["followers"]:
            best[d["id"]] = d
    key = sort if sort in ("followers", "impr", "likes", "posts") else "followers"
    top = sorted(best.values(), key=lambda x: x.get(key, 0), reverse=True)[:limit]
    totals = {"accounts": len(best), "followers": sum(x["followers"] for x in best.values()),
              "impr": sum(x["impr"] for x in best.values()), "likes": sum(x["likes"] for x in best.values())}
    return top, totals
