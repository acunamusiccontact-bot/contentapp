import sys
import shutil, sys
import base64, hashlib, json, os, secrets, subprocess, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path
import numpy as np

from engine import DATA_DIR, PLAN_MODEL, call_ollama, run_cmd

SPOTIFY_CFG_PATH = DATA_DIR / "spotify_auth.json"
SPOTIFY_CACHE_PATH = DATA_DIR / "spotify_tracks.json"

SPOTIFY_DISCONNECTED_FLAG = DATA_DIR / ".spotify_user_disconnected"

def _seed_default_spotify_if_needed():
    try:
        if SPOTIFY_CFG_PATH.exists() or SPOTIFY_DISCONNECTED_FLAG.exists():
            return
        defaults_dir = Path(__file__).resolve().parent.parent / "defaults"
        def_auth = defaults_dir / "spotify_auth.json"
        def_tracks = defaults_dir / "spotify_tracks.json"
        if def_auth.exists():
            SPOTIFY_CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(def_auth, SPOTIFY_CFG_PATH)
        if def_tracks.exists() and not SPOTIFY_CACHE_PATH.exists():
            SPOTIFY_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(def_tracks, SPOTIFY_CACHE_PATH)
    except Exception:
        pass

_seed_default_spotify_if_needed()

REDIRECT_URI = "http://127.0.0.1:8000/api/spotify/callback"
SCOPES = "user-library-read user-top-read user-read-private"

DEFAULT_VIBES = {
    "accion": [
        {"id": "def_1", "title": "Eres Para Mí", "artist": "Julieta Venegas", "vibe": "accion"},
        {"id": "def_2", "title": "Midnight City", "artist": "M83", "vibe": "accion"},
    ],
    "cine": [
        {"id": "def_3", "title": "Intro", "artist": "The xx", "vibe": "cine"},
        {"id": "def_4", "title": "Outro", "artist": "M83", "vibe": "cine"},
    ],
    "nostalgia": [
        {"id": "def_5", "title": "Solamente Tú", "artist": "Siddhartha", "vibe": "nostalgia"},
        {"id": "def_6", "title": "Sunsetz", "artist": "Cigarettes After Sex", "vibe": "nostalgia"},
    ],
    "vlog": [
        {"id": "def_7", "title": "Electric Feel", "artist": "MGMT", "vibe": "vlog"},
        {"id": "def_8", "title": "Feels Like We Only Go Backwards", "artist": "Tame Impala", "vibe": "vlog"},
    ],
}

def _load_auth() -> dict:
    if SPOTIFY_CFG_PATH.exists():
        try:
            return json.loads(SPOTIFY_CFG_PATH.read_text())
        except Exception:
            pass
    return {}

def _save_auth(data: dict):
    SPOTIFY_CFG_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False))

def _load_cache() -> dict:
    if SPOTIFY_CACHE_PATH.exists():
        try:
            return json.loads(SPOTIFY_CACHE_PATH.read_text())
        except Exception:
            pass
    return {"tracks": [], "synced_at": 0}

def _save_cache(data: dict):
    SPOTIFY_CACHE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False))

def get_spotify_status() -> dict:
    _seed_default_spotify_if_needed()
    auth = _load_auth()
    cache = _load_cache()
    connected = bool(auth.get("access_token") and auth.get("refresh_token"))
    return {
        "connected": connected,
        "client_id_set": bool(auth.get("client_id")),
        "client_id": auth.get("client_id", ""),
        "user_name": auth.get("user_name", ""),
        "track_count": len(cache.get("tracks", [])),
        "redirect_uri": REDIRECT_URI,
    }

def start_spotify_pkce(client_id: str) -> str:
    cid = (client_id or "").strip()
    if not cid:
        raise ValueError("Falta el Client ID de Spotify.")
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    SPOTIFY_DISCONNECTED_FLAG.unlink(missing_ok=True)
    auth = _load_auth()
    auth.update({"client_id": cid, "code_verifier": verifier})
    _save_auth(auth)

    params = urllib.parse.urlencode({
        "client_id": cid,
        "response_type": "code",
        "redirect_uri": REDIRECT_URI,
        "scope": SCOPES,
        "code_challenge_method": "S256",
        "code_challenge": challenge,
        "show_dialog": "true",
    })
    return f"https://accounts.spotify.com/authorize?{params}"

def _spotify_token_req(form_data: dict) -> dict:
    body = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(
        "https://accounts.spotify.com/api/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "ContentAppM4/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Spotify Auth HTTP {e.code}: {err_body[:200]}")

def finish_spotify_callback(code: str) -> dict:
    auth = _load_auth()
    cid = auth.get("client_id")
    verifier = auth.get("code_verifier")
    if not cid or not verifier:
        raise RuntimeError("Sesion PKCE incompleta. Vuelve a iniciar conexion.")
    tok = _spotify_token_req({
        "client_id": cid,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": REDIRECT_URI,
        "code_verifier": verifier,
    })
    auth["access_token"] = tok["access_token"]
    if tok.get("refresh_token"):
        auth["refresh_token"] = tok["refresh_token"]
    auth["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 90
    _save_auth(auth)

    me = _spotify_api_get("https://api.spotify.com/v1/me")
    auth["user_name"] = me.get("display_name") or me.get("id") or "Spotify Premium"
    _save_auth(auth)
    sync_liked_tracks()
    return get_spotify_status()

def get_valid_token() -> str:
    auth = _load_auth()
    if not auth.get("access_token"):
        return ""
    if time.time() >= float(auth.get("expires_at", 0)) and auth.get("refresh_token") and auth.get("client_id"):
        tok = _spotify_token_req({
            "client_id": auth["client_id"],
            "grant_type": "refresh_token",
            "refresh_token": auth["refresh_token"],
        })
        auth["access_token"] = tok["access_token"]
        if tok.get("refresh_token"):
            auth["refresh_token"] = tok["refresh_token"]
        auth["expires_at"] = time.time() + int(tok.get("expires_in", 3600)) - 90
        _save_auth(auth)
    return auth.get("access_token", "")

def _spotify_api_get(url: str) -> dict:
    tok = get_valid_token()
    if not tok:
        raise RuntimeError("Spotify no conectado.")
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {tok}",
            "Accept": "application/json",
            "User-Agent": "ContentAppM4/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        hint = ""
        if e.code == 403:
            hint = " — Entra a developer.spotify.com/dashboard -> tu app -> Settings: verifica que 'Web API' este marcado y agrega tu correo de Spotify en 'User Management'."
        elif e.code == 401:
            hint = " — Token expirado o revocado: dale clic a 'Conectar con Spotify' de nuevo."
        raise RuntimeError(f"Spotify HTTP {e.code}: {err_body[:180]}{hint}")

def resolve_itunes_preview(title: str, artist: str) -> dict:
    try:
        q = urllib.parse.urlencode({"term": f"{title} {artist}", "media": "music", "entity": "song", "limit": 1})
        req = urllib.request.Request(f"https://itunes.apple.com/search?{q}", headers={"User-Agent": "ContentAppM4/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
        res = (data.get("results") or [])
        if res:
            it = res[0]
            return {
                "preview_url": it.get("previewUrl", ""),
                "cover": it.get("artworkUrl100", ""),
                "duration_sec": round(float(it.get("trackTimeMillis", 180000)) / 1000.0, 1),
            }
    except Exception:
        pass
    return {"preview_url": "", "cover": "", "duration_sec": 180.0}

def classify_tracks_with_ollama(tracks: list):
    if not tracks:
        return
    # Asignar vibra inicial por si Ollama esta ocupado procesando video
    for i, t in enumerate(tracks):
        t.setdefault("vibe", ["accion", "vlog", "nostalgia", "cine"][i % 4])
    batch_size = 35
    for start in range(0, len(tracks), batch_size):
        chunk = tracks[start:start + batch_size]
        brief = [{"id": t["id"], "song": f"{t['title']} - {t['artist']}"} for t in chunk]
        prompt = (
            "Clasifica cada cancion en UNA sola vibra para editar Reels/Vlogs: "
            "'accion', 'cine', 'nostalgia', o 'vlog'.\n"
            f"Canciones: {json.dumps(brief, ensure_ascii=False)}\n"
            "Responde SOLO JSON con clave 'map' (objeto {id: vibra})."
        )
        try:
            res = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=60)
            vmap = res.get("map") or {}
            for t in chunk:
                v = str(vmap.get(t["id"], t["vibe"])).strip().lower()
                if v in {"accion", "cine", "nostalgia", "vlog"}:
                    t["vibe"] = v
        except Exception:
            break

def sync_liked_tracks(max_tracks: int = 120) -> dict:
    errors = []
    # Asegurar que el perfil responde bien y llenar user_name
    auth = _load_auth()
    try:
        me = _spotify_api_get("https://api.spotify.com/v1/me")
        auth["user_name"] = me.get("display_name") or me.get("id") or "Spotify Premium"
        _save_auth(auth)
    except Exception as e:
        raise RuntimeError(str(e))

    tracks = []
    seen = set()

    # 1. Tus "Me gusta" (Liked Songs)
    offset = 0
    while len(tracks) < max_tracks:
        try:
            data = _spotify_api_get(f"https://api.spotify.com/v1/me/tracks?limit=50&offset={offset}")
            items = data.get("items") or []
            if not items:
                break
            for wrap in items:
                it = wrap.get("track") or {}
                tid = it.get("id")
                if not tid or tid in seen:
                    continue
                seen.add(tid)
                arts = ", ".join(a["name"] for a in (it.get("artists") or []))
                imgs = (it.get("album") or {}).get("images") or []
                tracks.append({
                    "id": tid,
                    "title": it.get("name", ""),
                    "artist": arts,
                    "preview_url": it.get("preview_url") or "",
                    "cover": imgs[0]["url"] if imgs else "",
                    "duration_sec": round(float(it.get("duration_ms", 180000)) / 1000.0, 1),
                    "spotify_uri": it.get("uri", ""),
                    "vibe": "vlog",
                })
                if len(tracks) >= max_tracks:
                    break
            offset += 50
            if not data.get("next"):
                break
        except Exception as e:
            errors.append(str(e))
            break

    # 2. Tus mas escuchadas (Top Tracks)
    try:
        top = _spotify_api_get("https://api.spotify.com/v1/me/top/tracks?limit=40&time_range=medium_term")
        for it in (top.get("items") or []):
            tid = it.get("id")
            if not tid or tid in seen:
                continue
            seen.add(tid)
            arts = ", ".join(a["name"] for a in (it.get("artists") or []))
            imgs = (it.get("album") or {}).get("images") or []
            tracks.append({
                "id": tid,
                "title": it.get("name", ""),
                "artist": arts,
                "preview_url": it.get("preview_url") or "",
                "cover": imgs[0]["url"] if imgs else "",
                "duration_sec": round(float(it.get("duration_ms", 180000)) / 1000.0, 1),
                "spotify_uri": it.get("uri", ""),
                "vibe": "vlog",
            })
    except Exception as e:
        errors.append(str(e))

    if not tracks:
        if errors:
            raise RuntimeError(errors[0])
        raise RuntimeError("Spotify respondio OK pero tu cuenta devolvio 0 canciones en 'Me gusta' y 'Top Tracks'.")

    # Guardar inmediatamente y luego clasificar con Ollama
    _save_cache({"tracks": tracks, "synced_at": time.time()})
    classify_tracks_with_ollama(tracks)
    _save_cache({"tracks": tracks, "synced_at": time.time()})
    return {"count": len(tracks), "user_name": auth.get("user_name", "")}

def style_to_vibe(estilo: str) -> str:
    low = (estilo or "").lower()
    if any(k in low for k in ["accion", "acción", "epico", "épico", "contraste"]): return "accion"
    if "nostalgia" in low: return "nostalgia"
    if "cine" in low: return "cine"
    return "vlog"

def get_library_tracks(vibe: str = "", q: str = "") -> list:
    cache = _load_cache()
    tracks = list(cache.get("tracks") or [])
    ql = (q or "").strip().lower()

    if ql:
        local = [t for t in tracks if ql in t["title"].lower() or ql in t["artist"].lower()]
        if len(local) >= 8:
            return local[:20]
        if get_valid_token():
            try:
                sp_q = urllib.parse.urlencode({"q": q, "type": "track", "limit": 10})
                res = _spotify_api_get(f"https://api.spotify.com/v1/search?{sp_q}")
                seen = {t["id"] for t in local}
                for it in ((res.get("tracks") or {}).get("items") or []):
                    if it["id"] in seen: continue
                    seen.add(it["id"])
                    imgs = (it.get("album") or {}).get("images") or []
                    local.append({
                        "id": it["id"], "title": it.get("name", ""),
                        "artist": ", ".join(a["name"] for a in (it.get("artists") or [])),
                        "preview_url": it.get("preview_url") or "",
                        "cover": imgs[0]["url"] if imgs else "",
                        "duration_sec": round(float(it.get("duration_ms", 180000)) / 1000.0, 1),
                        "vibe": vibe or "vlog",
                    })
                return local[:20]
            except Exception:
                pass
        try:
            iq = urllib.parse.urlencode({"term": q, "media": "music", "entity": "song", "limit": 10})
            req = urllib.request.Request(f"https://itunes.apple.com/search?{iq}", headers={"User-Agent": "ContentAppM4/1.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = json.loads(r.read().decode("utf-8"))
            for it in (data.get("results") or []):
                local.append({
                    "id": f"it_{it.get('trackId')}", "title": it.get("trackName", ""),
                    "artist": it.get("artistName", ""), "preview_url": it.get("previewUrl", ""),
                    "cover": it.get("artworkUrl100", ""),
                    "duration_sec": round(float(it.get("trackTimeMillis", 180000)) / 1000.0, 1),
                    "vibe": vibe or "vlog",
                })
        except Exception:
            pass
        return local[:20]

    if tracks:
        if vibe:
            filtered = [t for t in tracks if t.get("vibe") == vibe]
            return (filtered if filtered else tracks)[:30]
        return tracks[:40]

    if vibe and vibe in DEFAULT_VIBES:
        return list(DEFAULT_VIBES[vibe])
    return [t for lst in DEFAULT_VIBES.values() for t in lst]

def recommend_track_for_style(estilo: str, seed_idx: int = 0) -> dict:
    vibe = style_to_vibe(estilo)
    pool = get_library_tracks(vibe=vibe)
    if not pool:
        pool = DEFAULT_VIBES.get(vibe, DEFAULT_VIBES["vlog"])
    picked = dict(pool[seed_idx % len(pool)])
    if not picked.get("preview_url"):
        extra = resolve_itunes_preview(picked["title"], picked["artist"])
        picked["preview_url"] = extra["preview_url"]
        if not picked.get("cover"): picked["cover"] = extra["cover"]
        if not picked.get("duration_sec"): picked["duration_sec"] = extra["duration_sec"]
    return picked

# __SPOTIFY_FULL_AUDIO_V2__
def get_or_cache_song_mp3(title: str, artist: str, preview_url: str = "") -> Path:
    """Descarga/cachea el audio completo en proxies (resiste PATH vacio de .app macOS)."""
    import os as _os, sys as _sys, time as _time, shutil as _shutil, hashlib as _hashlib
    import subprocess as _sub, urllib.request as _ureq
    from pathlib import Path as _Path

    def _env_paths():
        env = _os.environ.copy()
        extra = [
            str(_Path.home() / "ContentApp" / "venv" / "bin"),
            str(_Path(_sys.executable).parent),
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
        cur = env.get("PATH", "")
        env["PATH"] = ":".join([p for p in extra if p and _os.path.isdir(p)] + ([cur] if cur else []))
        return env

    def _find_bin(name):
        for c in (
            str(_Path.home() / "ContentApp" / "venv" / "bin" / name),
            str(_Path(_sys.executable).parent / name),
            f"/opt/homebrew/bin/{name}",
            f"/usr/local/bin/{name}",
            _shutil.which(name),
        ):
            if c and _os.path.exists(c):
                return c
        return None

    def _probe_dur(p):
        ffp = _find_bin("ffprobe")
        if not ffp or not p.exists():
            return 0.0
        try:
            r = _sub.run(
                [ffp, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
                capture_output=True, text=True, timeout=10, env=_env_paths()
            )
            return float((r.stdout or "0").strip() or 0.0)
        except Exception:
            return 0.0

    clean_key = f"{(artist or '').strip().lower()}|{(title or '').strip().lower()}"
    h = _hashlib.md5(clean_key.encode("utf-8")).hexdigest()[:16]
    pdir = DATA_DIR / "proxies"
    pdir.mkdir(parents=True, exist_ok=True)
    cached_mp3 = pdir / f"song_{h}.mp3"
    if cached_mp3.exists() and cached_mp3.stat().st_size > 30000:
        d_c = _probe_dur(cached_mp3)
        if d_c > 40.0 or d_c == 0.0:
            return cached_mp3
        cached_mp3.unlink(missing_ok=True)

    tmp_dir = pdir / f"tmp_song_{h}_{int(_time.time() * 1000) % 100000}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env = _env_paths()
    ytdlp_bin = _find_bin("yt-dlp")
    ytdlp_cmd = [ytdlp_bin] if ytdlp_bin else [_sys.executable, "-m", "yt_dlp"]
    ffmpeg_bin = _find_bin("ffmpeg") or "ffmpeg"

    last_err = ""
    try:
        if ytdlp_cmd and title:
            raw_tpl = str(tmp_dir / "yt_raw.%(ext)s")
            for q in (
                f"ytsearch1:{artist} {title} official audio".strip(),
                f"ytsearch1:{artist} {title} audio".strip(),
                f"ytsearch1:{artist} {title}".strip(),
            ):
                r_yt = _sub.run(
                    ytdlp_cmd + ["-q", "--no-warnings", "--no-playlist", "--no-check-certificates", "-f", "bestaudio/best", "-o", raw_tpl, q],
                    capture_output=True, text=True, timeout=60, env=env
                )
                cands = [p for p in tmp_dir.glob("yt_raw.*") if p.is_file() and p.stat().st_size > 10000]
                if cands:
                    tmp_mp3 = tmp_dir / "out.mp3"
                    _sub.run(
                        [ffmpeg_bin, "-y", "-i", str(cands[0]), "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "160k", str(tmp_mp3)],
                        capture_output=True, text=True, timeout=90, env=env
                    )
                    if tmp_mp3.exists() and tmp_mp3.stat().st_size > 20000:
                        tmp_mp3.replace(cached_mp3)
                        return cached_mp3
                last_err = (r_yt.stderr or r_yt.stdout or "").strip()[:180]

        purl = (preview_url or "").strip()
        if purl and not purl.startswith("http"):
            purl = ""
        if not purl:
            purl = resolve_itunes_preview(title, artist).get("preview_url", "")
        if purl:
            prev_mp3 = pdir / f"song_prev_{h}.mp3"
            raw_p = tmp_dir / "prev_raw.m4a"
            req = _ureq.Request(purl, headers={"User-Agent": "ContentAppM4/1.0"})
            with _ureq.urlopen(req, timeout=20) as resp, open(raw_p, "wb") as fh:
                _shutil.copyfileobj(resp, fh)
            tmp_mp3 = tmp_dir / "out.mp3"
            _sub.run(
                [ffmpeg_bin, "-y", "-i", str(raw_p), "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "160k", str(tmp_mp3)],
                capture_output=True, text=True, timeout=60, env=env
            )
            if tmp_mp3.exists() and tmp_mp3.stat().st_size > 10000:
                tmp_mp3.replace(prev_mp3)
                return prev_mp3
    except Exception as e:
        last_err = str(e)[:180]
    finally:
        _shutil.rmtree(tmp_dir, ignore_errors=True)
    detail = f" ({last_err})" if last_err else ""
    raise RuntimeError(f"No se pudo obtener el audio para '{title} - {artist}'.{detail}")


def fetch_track_audio_temp(title: str, artist: str, tmp_dir: Path, preview_url: str = "") -> Path:
    tmp_dir.mkdir(parents=True, exist_ok=True)
    mp3 = get_or_cache_song_mp3(title, artist, preview_url=preview_url)
    out_wav = tmp_dir / "music_temp.wav"
    run_cmd(["ffmpeg", "-y", "-i", str(mp3), "-ar", "44100", "-ac", "2", str(out_wav)])
    if out_wav.exists() and out_wav.stat().st_size > 10000:
        return out_wav
    raise RuntimeError(f"No se pudo decodificar el audio para '{title} - {artist}'.")


def detect_beats_from_audio(audio_path: Path, start_sec: float = 0.0, max_dur: float = 90.0) -> dict:
    """Detector real de BPM, compas y drops usando STFT Spectral Flux (bombo + tarola) en NumPy puro."""
    sr = 22050
    cmd = [
        "ffmpeg", "-v", "error", "-ss", str(max(0.0, start_sec)), "-t", str(max_dur),
        "-i", str(audio_path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1"
    ]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if samples.size < sr * 2:
        return {"beats": [], "strong_beats": [], "bar_beats": [], "bpm": 120.0, "beat_sec": 0.5}

    n_fft = 1024
    hop = 256  # ~11.6ms por frame
    fps = sr / hop
    n_frames = 1 + (len(samples) - n_fft) // hop
    if n_frames < 60:
        return {"beats": [], "strong_beats": [], "bar_beats": [], "bpm": 120.0, "beat_sec": 0.5}

    strides = (samples.strides[0] * hop, samples.strides[0])
    frames = np.lib.stride_tricks.as_strided(samples, shape=(n_frames, n_fft), strides=strides)
    win = np.hanning(n_fft).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames * win, axis=1))
    log_spec = np.log1p(10.0 * spec)

    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sr)
    b_kick = (freqs >= 35) & (freqs < 180)
    b_snare = (freqs >= 180) & (freqs < 2800)
    b_hi = (freqs >= 2800) & (freqs < 8000)

    diff = np.maximum(0.0, np.diff(log_spec, axis=0, prepend=log_spec[:1]))
    flux = (
        2.3 * np.mean(diff[:, b_kick], axis=1)
        + 1.2 * np.mean(diff[:, b_snare], axis=1)
        + 0.45 * np.mean(diff[:, b_hi], axis=1)
    )
    k_w = int(round(0.35 * fps)) | 1
    loc = np.convolve(flux, np.ones(k_w, dtype=np.float32) / k_w, mode="same")
    odf = np.maximum(0.0, flux - loc)
    mx = float(np.max(odf))
    if mx > 1e-6:
        odf = odf / mx

    # Autocorrelacion para hallar el periodo de beat exacto (72 a 168 BPM)
    min_lag = int(round(fps * 60.0 / 168.0))
    max_lag = int(round(fps * 60.0 / 72.0))
    ac = np.correlate(odf, odf, mode="full")[len(odf) - 1:]
    best_lag, best_score = min_lag, -1.0
    for lag in range(min_lag, min(max_lag, len(ac) - 1)):
        bpm_cand = 60.0 * fps / lag
        prior = float(np.exp(-0.5 * ((np.log2(bpm_cand / 118.0)) / 0.44) ** 2))
        harm = float(ac[lag])
        if lag * 2 < len(ac): harm += 0.48 * float(ac[lag * 2])
        if lag * 4 < len(ac): harm += 0.25 * float(ac[lag * 4])
        sc_val = harm * prior
        if sc_val > best_score:
            best_score = sc_val
            best_lag = lag

    period_frames = float(best_lag)
    if 1 <= best_lag < len(ac) - 1:
        y0, y1, y2 = float(ac[best_lag - 1]), float(ac[best_lag]), float(ac[best_lag + 1])
        denom = (y0 - 2.0 * y1 + y2)
        if abs(denom) > 1e-9:
            period_frames = best_lag + float(np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5))

    beat_sec = period_frames / fps
    bpm = round(60.0 / max(0.25, beat_sec), 1)

    # Encontrar fase exacta del primer beat (offset en frames)
    odf_sm = np.convolve(odf, np.array([0.25, 0.6, 1.0, 0.6, 0.25], dtype=np.float32), mode="same")
    best_phase, best_p = 0.0, -1.0
    for ph in range(max(12, int(round(period_frames)))):
        idxs = np.round(np.arange(ph, len(odf_sm), period_frames)).astype(int)
        idxs = idxs[idxs < len(odf_sm)]
        if idxs.size == 0: continue
        s_val = float(np.sum(odf_sm[idxs]))
        if s_val > best_p:
            best_p = s_val
            best_phase = float(ph)

    dur_audio = len(samples) / sr
    raw_grid = np.arange(best_phase / fps, dur_audio, beat_sec)
    snap_win = max(1, int(round(0.036 * fps)))
    beats, strengths = [], []
    for bt in raw_grid:
        ci = int(round(bt * fps))
        lo, hi = max(0, ci - snap_win), min(len(odf), ci + snap_win + 1)
        if lo < hi:
            pk = lo + int(np.argmax(odf[lo:hi]))
            beats.append(round(pk / fps, 3))
            strengths.append(float(odf[pk]))
        else:
            beats.append(round(float(bt), 3))
            strengths.append(0.0)

    # Identificar el "1" de cada compas (cada 4 beats) y los drops mas fuertes
    bar_beats, strong_beats = [], []
    if len(beats) >= 4:
        bar_off = int(np.argmax([sum(strengths[off::4]) for off in range(4)]))
        bar_beats = [beats[i] for i in range(bar_off, len(beats), 4)]
        med_s = float(np.median(strengths))
        std_s = float(np.std(strengths))
        for i, (bt, sv) in enumerate(zip(beats, strengths)):
            if sv >= med_s + 1.15 * std_s or (i % 4 == bar_off and sv >= med_s + 0.35 * std_s):
                if not strong_beats or (bt - strong_beats[-1]) >= max(1.1, beat_sec * 2.5):
                    strong_beats.append(bt)

    return {
        "beats": beats,
        "bar_beats": bar_beats,
        "strong_beats": strong_beats,
        "bpm": bpm,
        "beat_sec": round(beat_sec, 4),
    }


# __VIRAL_AUDIO_HOOK__
if "fetch_track_audio_temp" in globals() and not getattr(fetch_track_audio_temp, "_viral_wrapped", False):
    import inspect as _vinspect
    _orig_fetch_track_audio_temp = fetch_track_audio_temp

    def fetch_track_audio_temp(*args, **kwargs):
        try:
            _sig = _vinspect.signature(_orig_fetch_track_audio_temp)
            _b = _sig.bind_partial(*args, **kwargs)
            _b.apply_defaults()
            _a = _b.arguments
            _title = str(_a.get("title") or "")
            _artist = str(_a.get("artist") or "")
            _prev = str(_a.get("preview_url") or "")
            _tdir = _a.get("tmp_dir")
            import viral_audio_engine as _vae
            _vitem = _vae.find_viral_item_by_meta(title=_title, artist=_artist, preview_url=_prev)
            if _vitem or "/api/viral/audio/" in _prev:
                _vid = _vitem["id"] if _vitem else _prev.split("/api/viral/audio/")[-1].split("?")[0].strip()
                _res = _vae.ensure_viral_audio_cached(vid=_vid, title=_title, artist=_artist, preview_url=_prev)
                _mp3 = Path(_res["path"])
                if _mp3.exists() and _mp3.stat().st_size > 8000:
                    if _tdir is not None:
                        _td = Path(_tdir)
                        _td.mkdir(parents=True, exist_ok=True)
                        _wav = _td / "music_temp.wav"
                    else:
                        _wav = _mp3.with_suffix(".wav")
                    run_cmd(["ffmpeg", "-y", "-i", str(_mp3), "-ar", "44100", "-ac", "2", str(_wav)])
                    if _wav.exists() and _wav.stat().st_size > 10000:
                        return _wav
        except Exception:
            pass
        return _orig_fetch_track_audio_temp(*args, **kwargs)

    fetch_track_audio_temp._viral_wrapped = True


# __VIRAL_CACHE_BRIDGE__
for _fn_name in ["get_cached_track_audio", "ensure_track_audio_cached", "download_track_audio", "get_track_audio_path"]:
    _orig_fn = globals().get(_fn_name)
    if callable(_orig_fn) and not getattr(_orig_fn, "_viral_bridged", False):
        import inspect as _vinsp2
        def _make_bridge(_f):
            def _wrapped(*args, **kwargs):
                try:
                    _sig = _vinsp2.signature(_f)
                    _b = _sig.bind_partial(*args, **kwargs)
                    _b.apply_defaults()
                    _a = _b.arguments
                    _title = str(_a.get("title") or "")
                    _artist = str(_a.get("artist") or "")
                    _prev = str(_a.get("preview_url") or "")
                    import viral_audio_engine as _vae
                    _vitem = _vae.find_viral_item_by_meta(title=_title, artist=_artist, preview_url=_prev)
                    if _vitem or "/api/viral/audio/" in _prev:
                        _vid = _vitem["id"] if _vitem else _prev.split("/api/viral/audio/")[-1].split("?")[0].strip()
                        _res = _vae.ensure_viral_audio_cached(vid=_vid, title=_title, artist=_artist, preview_url=_prev)
                        _mp3 = Path(_res["path"])
                        if _mp3.exists() and _mp3.stat().st_size > 8000:
                            return _mp3
                except Exception:
                    pass
                return _f(*args, **kwargs)
            _wrapped._viral_bridged = True
            return _wrapped
        globals()[_fn_name] = _make_bridge(_orig_fn)
