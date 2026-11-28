"""Відео-інструменти: завантаження за посиланням (yt-dlp) та перемонтаж (ffmpeg).
Потрібно: pip install yt-dlp imageio-ffmpeg"""
import os, re, subprocess, tempfile, shutil

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]

def ffmpeg_path():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        p = shutil.which("ffmpeg")
        if not p:
            raise RuntimeError("ffmpeg не встановлено (pip install imageio-ffmpeg)")
        return p

def _cookie_opts():
    """Куки для сайтів, що вимагають вхід (Instagram тощо). Вмикається вами:
    COOKIES_BROWSER=chrome|safari|firefox|edge  або файл cookies.txt поруч із server.py."""
    here = os.path.dirname(os.path.abspath(__file__))
    env = os.environ.get("COOKIES_TXT", "").strip()
    if not env and os.path.exists("/etc/secrets/cookies.txt"):  # Render → Secret Files
        env = open("/etc/secrets/cookies.txt").read().strip()
    if env:  # вміст cookies.txt у змінній середовища (для Render)
        f = os.path.join(tempfile.gettempdir(), "fv_cookies.txt")
        lines = []
        for ln in env.replace("\r", "").split("\n"):
            ln = ln.strip()
            if ln and not ln.startswith("#") and "\t" not in ln:  # пробіли замість табуляцій
                parts = ln.split(None, 6)
                if len(parts) == 7:
                    ln = "\t".join(parts)
            lines.append(ln)
        if not lines or not lines[0].startswith("# Netscape"):
            lines.insert(0, "# Netscape HTTP Cookie File")
        with open(f, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        return {"cookiefile": f}
    f = os.path.join(here, "cookies.txt")
    if os.path.exists(f):
        return {"cookiefile": f}
    b = os.environ.get("COOKIES_BROWSER", "").strip().lower()
    if b:
        return {"cookiesfrombrowser": (b,)}
    return {}

NEEDS_LOGIN = ("empty media response", "login", "cookies", "rate-limit", "private")

def download(url, workdir):
    """Завантажує відео за посиланням, повертає (шлях, назва файлу)."""
    import yt_dlp
    base_opts = {
        "outtmpl": os.path.join(workdir, "%(title).80s.%(ext)s"),
        "format": "bv*[vcodec^=avc1]+ba[ext=m4a]/b[vcodec^=avc1][ext=mp4]/bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b/best",
        "merge_output_format": "mp4",
        "ffmpeg_location": ffmpeg_path(),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    proxy = os.environ.get("PROXY_URL", "").strip()
    if proxy:
        base_opts["proxy"] = proxy
    def run(opts):
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info)
    if shutil.which("node"):  # для розв'язання захисту YouTube (n-challenge)
        base_opts["js_runtimes"] = {"node": {}}
    # Спроби без акаунта: різні "клієнти" YouTube часто обходять вимогу входу
    cookies = _cookie_opts()
    attempts = ([{**base_opts, **cookies}] if cookies else []) + [base_opts]
    for clients in (["tv", "ios"], ["android_vr"], ["mweb"], ["web_safari"]):
        attempts.append({**base_opts, "extractor_args": {"youtube": {"player_client": clients}}})
    path, err = None, None
    for opts in attempts:
        try:
            path = run(opts)
            break
        except Exception as e:
            err = e
            if "unsupported url" in str(e).lower():
                raise
    if path is None:
        raise RuntimeError(
            "Не вдалося завантажити: сервіс блокує запити з сервера (YouTube/Instagram часто так роблять "
            "для хмарних IP). Спробуйте інше посилання (TikTok і публічні відео зазвичай працюють) "
            "або пізніше. Деталі: " + str(err)[:200]) from err
    if not os.path.exists(path):
        alt = os.path.splitext(path)[0] + ".mp4"
        if os.path.exists(alt):
            path = alt
    path = ensure_compatible(path)
    return path, os.path.basename(path)

def _codecs(path):
    r = subprocess.run([ffmpeg_path(), "-hide_banner", "-i", path], capture_output=True, text=True)
    v = re.search(r"Video: (\w+)", r.stderr)
    a = re.search(r"Audio: (\w+)", r.stderr)
    return (v.group(1) if v else None, a.group(1) if a else None)

def ensure_compatible(path):
    """Щоб відео відкривалося всюди (QuickTime, Safari, телефон): H.264 + AAC у .mp4."""
    v, a = _codecs(path)
    ok = v == "h264" and (a in (None, "aac")) and path.lower().endswith(".mp4")
    if ok:
        return path
    out = os.path.splitext(path)[0] + " (mp4).mp4"
    cmd = [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error", "-i", path]
    cmd += ["-c:v", "copy"] if v == "h264" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p"]
    cmd += ["-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("Не вдалося перетворити відео: " + r.stderr.strip()[-300:])
    return out

def _clean(text):
    # прибираємо символи, що ламають фільтр ffmpeg
    return re.sub(r"[\\':%\[\],;=\n\r]", " ", text).strip()[:80]

def edit(src, dst, fmt="916", start=0.0, end=0.0, hook="", hook_secs=3.0):
    """Перемонтаж: формат, обрізка початку/кінця, текст-гачок на старті."""
    sizes = {"916": (1080, 1920), "169": (1920, 1080), "11": (1080, 1080)}
    cmd = [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error"]
    if start > 0:
        cmd += ["-ss", str(start)]
    if end > start:
        cmd += ["-t", str(end - start)]
    cmd += ["-i", src]
    if fmt in sizes:
        w, h = sizes[fmt]
        vf = (f"[0:v]split[a][b];"
              f"[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=25:5[bg];"
              f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
              f"[bg][fg]overlay=(W-w)/2:(H-h)/2")
    else:
        vf = "[0:v]null"
    hook = _clean(hook)
    font = next((f for f in FONT_CANDIDATES if os.path.exists(f)), None)
    if hook and font:
        size = 64 if fmt != "169" else 54
        vf += (f",drawtext=fontfile={font}:text='{hook}':fontsize={size}:fontcolor=white:"
               f"box=1:boxcolor=black@0.65:boxborderw=22:x=(w-text_w)/2:y=h*0.12:"
               f"enable='lt(t,{hook_secs})'")
    cmd += ["-filter_complex", vf + "[v]", "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", dst]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[-400:] or "ffmpeg помилка")


def uniqualize(src, dst, level="medium", flip=False):
    """Унікалізація власного відео: невеликі випадкові зміни кадру, кольору, швидкості,
    чистка метаданих і перекодування. Кожен запуск дає іншу версію."""
    import random
    k = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(level, 1.0)
    crop = random.uniform(0.015, 0.03) * k
    rx, ry = random.random(), random.random()
    speed = 1 + random.choice([-1, 1]) * random.uniform(0.01, 0.025) * k
    br = random.uniform(-0.04, 0.04) * k
    ct = 1 + random.uniform(-0.05, 0.05) * k
    sat = 1 + random.uniform(-0.08, 0.08) * k
    gam = 1 + random.uniform(-0.05, 0.05) * k
    noise = int(round(random.uniform(2, 4) * k))
    vf = []
    if flip:
        vf.append("hflip")
    vf += ["scale='if(gt(iw,ih),min(1280,iw),-2)':'if(gt(iw,ih),-2,min(1280,ih))'",
           f"setpts=PTS/{speed:.4f}",
           f"crop=w=trunc(iw*(1-{crop:.4f})/2)*2:h=trunc(ih*(1-{crop:.4f})/2)*2:"
           f"x=(iw-ow)*{rx:.3f}:y=(ih-oh)*{ry:.3f}",
           f"scale=trunc(iw/(1-{crop:.4f})/2)*2:trunc(ih/(1-{crop:.4f})/2)*2",
           f"eq=brightness={br:.3f}:contrast={ct:.3f}:saturation={sat:.3f}:gamma={gam:.3f}",
           f"noise=alls={noise}:allf=t", "setsar=1"]
    af = f"atempo={speed:.4f},volume={random.uniform(0.96, 1.04):.3f}"
    cmd = [ffmpeg_path(), "-y", "-hide_banner", "-loglevel", "error", "-i", src,
           "-vf", ",".join(vf), "-af", af, "-map", "0:v:0", "-map", "0:a?",
           "-map_metadata", "-1", "-map_chapters", "-1",
           "-c:v", "libx264", "-preset", "ultrafast", "-threads", "2", "-crf", str(random.choice([22, 23, 24])),
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", f"{random.choice([128, 160, 192])}k",
           "-movflags", "+faststart", dst]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[-400:] or "ffmpeg помилка")
