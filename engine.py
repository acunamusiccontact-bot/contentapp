from system_env import get_ollama_base_url
from system_env import APP_VERSION, get_data_dir, get_export_dir, get_media_root, is_portable_mode, load_app_config, log_app_error
import os, sys
import base64, json, os, re, shutil, subprocess, time, urllib.request
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageOps
from color_engine import (
    PHOTO_PRESETS,
    analyze_rgb_stats,
    are_photos_too_similar,
    compute_sharpness,
    generate_clip_cube_lut,
    image_signature,
    palette_similarity,
    render_photo_variant,
)

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = get_data_dir()
RAYCUE_DIR = get_media_root()
MODEL_PATH = APP_DIR / "models" / "ggml-base.bin"
VISION_MODEL = os.environ.get("CONTENTAPP_VISION_MODEL") or load_app_config().get("vision_model") or "qwen2.5vl:7b"
PLAN_MODEL = os.environ.get("CONTENTAPP_PLAN_MODEL") or load_app_config().get("plan_model") or "qwen2.5:7b"

for sub in ["pendientes", "en_proceso", "entregados", "mesa_edicion", "proxies", "studio_lab", "ollama_models"]:
    (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)


VIDEO_ENC_ARGS = ["-c:v", "h264_videotoolbox", "-b:v", "8M"] if sys.platform == "darwin" else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]

# __SCAN_USB_V152_START__
import unicodedata as _ud152

_VIDEO_EXTS_V152 = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".3gp", ".mpg", ".mpeg"}
_PHOTO_EXTS_V152 = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"}

def _resolve_dir_v152(raw) -> Path | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for form in (s, _ud152.normalize("NFC", s), _ud152.normalize("NFD", s)):
        try:
            p = Path(form).expanduser()
            if p.exists() and p.is_dir():
                return p.resolve()
        except Exception:
            pass
    for base_name in ("RAYCUE_DIR", "MEDIA_ROOT"):
        base = globals().get(base_name)
        if not base:
            continue
        rel = s.lstrip("/")
        for form in (rel, _ud152.normalize("NFC", rel), _ud152.normalize("NFD", rel)):
            try:
                p2 = Path(base) / form
                if p2.exists() and p2.is_dir():
                    return p2.resolve()
            except Exception:
                pass
    return None

def _scan_media_files_v152(folders, want_kind: str = "video", as_str: bool = False) -> list:
    if isinstance(folders, (str, Path)):
        folders = [folders]
    exts = _PHOTO_EXTS_V152 if want_kind == "photo" else _VIDEO_EXTS_V152
    found = []
    seen = set()
    for raw in (folders or []):
        root = _resolve_dir_v152(raw)
        if not root:
            continue
        for cur_root, dirnames, filenames in os.walk(str(root), followlinks=True):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in sorted(filenames):
                if fn.startswith(".") or fn.startswith("._"):
                    continue
                fp = Path(cur_root) / fn
                if fp.suffix.lower() in exts:
                    try:
                        rp = str(fp.resolve())
                    except Exception:
                        rp = str(fp)
                    if rp not in seen:
                        seen.add(rp)
                        found.append(rp if as_str else fp)
    return found
# __SCAN_USB_V152_END__

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".3gp", ".MP4", ".MOV", ".M4V", ".MKV", ".AVI", ".WEBM", ".MTS", ".3GP"}
PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".JPG", ".JPEG", ".PNG", ".HEIC"}

AVAILABLE_TAGS = [
    {"id": "mar_playa", "label": "Mar / Playa", "emoji": "🌊"},
    {"id": "snorkel", "label": "Snorkel / Submarino", "emoji": "🤿"},
    {"id": "rio_cascada", "label": "Río / Cascada", "emoji": "🏞️"},
    {"id": "hot_springs", "label": "Hot Springs / Termales", "emoji": "♨️"},
    {"id": "montana_hike", "label": "Montaña / Hike", "emoji": "⛰️"},
    {"id": "vinedo_campo", "label": "Viñedo / Campo", "emoji": "🍷"},
    {"id": "camping", "label": "Camping / Fogata", "emoji": "⛺"},
    {"id": "ciudad", "label": "Ciudad / Urbano", "emoji": "🏙️"},
    {"id": "roadtrip", "label": "Carretera / Roadtrip", "emoji": "🚗"},
    {"id": "cliff_aventura", "label": "Aventura / Cliff Jump", "emoji": "🪂"},
    {"id": "surf_deporte", "label": "Surf / Deportes", "emoji": "🏄"},
    {"id": "gym_entreno", "label": "Gym / Entreno", "emoji": "🏋️"},
    {"id": "amigos_social", "label": "Amigos / Social", "emoji": "👥"},
    {"id": "fiesta_noche", "label": "Fiesta / Noche", "emoji": "🎉"},
    {"id": "dia_vida", "label": "Día en la vida / Vlog", "emoji": "📹"},
    {"id": "viaje_europa", "label": "Viaje / Europa", "emoji": "✈️"},
    {"id": "desierto_cabos", "label": "Desierto / Los Cabos", "emoji": "🌵"},
    {"id": "comida_cafe", "label": "Comida / Café", "emoji": "☕"},
    {"id": "musica", "label": "Música / Concierto", "emoji": "🎸"},
    {"id": "solo_reflexivo", "label": "Solo / Reflexivo", "emoji": "🌅"},
]

INTENT_TAGS = [
    {"id": "accion", "label": "Acción / Adrenalina", "emoji": "⚡"},
    {"id": "humor", "label": "Humor Crudo", "emoji": "😂"},
    {"id": "epico", "label": "Momento Épico", "emoji": "🔥"},
    {"id": "cine", "label": "Cinematográfico", "emoji": "🎞️"},
    {"id": "nostalgia", "label": "Nostalgia", "emoji": "⏳"},
    {"id": "vlog", "label": "Mini Vlog (~1 min)", "emoji": "📹"},
    {"id": "youtube", "label": "YouTube (16:9)", "emoji": "📺"},
]

WATER_TAGS = {"mar_playa", "snorkel", "surf_deporte"}

DUR_LIMITS = {
    "accion": (0.7, 1.4),
    "nostalgia": (0.9, 1.5),
    "cine": (3.0, 5.2),
    "epico": (4.0, 8.5),
    "humor": (2.5, 6.0),
    "vlog": (4.2, 6.8),
    "youtube": (6.0, 14.0),
}

BANNED_CLICHES = [
    "el agua no miente", "cada reto", "lo que no mata", "instante eterno",
    "supera la ficcion", "supera la ficción", "belleza en movimiento",
    "momento perfecto", "cada toma es una", "sumergete", "sumérgete",
    "fluyen como el agua", "silencio de las profundidades", "nadando con pensamientos",
    "no tienes nada que perder", "emocion en estado puro", "emoción en estado puro",
    "listo para la adrenalina", "solo los mejores momentos", "estos momentos son unicos",
    "estos momentos son únicos", "vividos y crudos", "vívidos y crudos",
    "bienvenidos a nuestro", "hola hoy vengo", "chapuzon", "chapuzón",
    "la brisa", "si tienes un sueno", "si tienes un sueño", "belleza a traves",
    "belleza a través", "reflexiona con cada", "nunca subestimes",
    "el agua puede ser cruel", "la risa cura", "vamos, es solo agua",
    "out of office", "fuera de ruta", "fuera de la ruta", "modo vacaciones",
    "desconectar para conectar", "viviendo el momento", "viviendo al maximo",
    "viviendo al máximo", "aventura inolvidable", "escapada perfecta",
]

TAG_TONE_HINTS = {
    "dia_vida": "Día en la vida / Vlog: tono cotidiano, cercano y honesto (rutina real, café, pendientes, ritmo del día). NUNCA usar clichés de vacaciones ni frases de viaje tipo 'out of office' o 'fuera de la ruta'.",
    "ciudad": "Ciudad / Urbano: ritmo de calle, cafés, movimiento, tráfico, vida diaria sin romantizar de más.",
    "comida_cafe": "Comida / Café: antojo real, ritual de café o comida buena sin sonar a reseña patrocinada.",
    "vinedo_campo": "Viñedo / Campo: sobremesa, tarde tranquila, aire libre y buena copa sin cursilería.",
    "montana_hike": "Montaña / Hike: esfuerzo físico real, subida, altura, aire frío, piernas cansadas, recompensa de la vista.",
    "rio_cascada": "Río / Cascada: agua fría, caminata, naturaleza cruda, piedras, ruido del agua.",
    "hot_springs": "Hot Springs / Termales: contraste frío/calor, descanso real después de caminar.",
    "camping": "Camping / Fogata: humo, frío nocturno, café en la mañana, casa de campaña, calma sin señal.",
    "roadtrip": "Carretera / Roadtrip: kilómetros, paradas improvisadas, tanque lleno, playlist, ventana abajo.",
    "desierto_cabos": "Desierto / Los Cabos: polvo, calor seco, atardecer, tierra y carretera.",
    "viaje_europa": "Viaje / Europa: caminar mucho, calles nuevas, jetlag, detalles reales de viaje.",
    "cliff_aventura": "Aventura / Cliff Jump: adrenalina cruda, nervios antes de saltar, risa nerviosa.",
    "surf_deporte": "Surf / Deportes: técnica, caídas, constancia, ritmo y adrenalina.",
    "gym_entreno": "Gym / Entreno: disciplina, sudor, madrugada, constancia sin frases motivacionales baratas.",
    "amigos_social": "Amigos / Social: anécdota real, humor seco entre compas, planes improvisados.",
    "fiesta_noche": "Fiesta / Noche: energía nocturna, música, desmadre ligero e ironía.",
    "musica": "Música / Concierto: volumen, ambiente, rolas en vivo y vibra real.",
    "solo_reflexivo": "Solo / Reflexivo: pausa honesta, bajar revoluciones, pensamientos aterrizados sin poesía cursi.",
    "mar_playa": "Mar / Playa: sol, sal, agua fría y calma real.",
    "snorkel": "Snorkel / Submarino: inmersión, silencio abajo del agua, fauna marina.",
}

def build_tag_tone_guide(tags: list) -> str:
    hints = []
    for t in (tags or []):
        h = TAG_TONE_HINTS.get(t)
        if h and h not in hints:
            hints.append(h)
    if not hints:
        return "Tono natural, concreto y aterrizado a lo que se ve en las escenas reales (cero clichés de oficina/vacaciones)."
    return "\n".join(f"- {h}" for h in hints[:5])

# __CANCEL_ENGINE_V153_START__
import threading as _th_c
import http.client as _hc_c
import socket as _sock_c
import urllib.parse as _up_c

class ProjectCancelledError(Exception):
    pass

_CANCEL_LOCK = _th_c.Lock()
_CANCELLED_PIDS = {}
_RUNNING_PIDS = set()
_ACTIVE_PROCS = {}
_ACTIVE_HTTP = {}
_THREAD_CTX = _th_c.local()

def _current_pid():
    return getattr(_THREAD_CTX, "pid", None)

def begin_project_run(pid: str):
    with _CANCEL_LOCK:
        _CANCELLED_PIDS.pop(pid, None)
        _RUNNING_PIDS.add(pid)
        _ACTIVE_PROCS.setdefault(pid, set())
        _ACTIVE_HTTP.setdefault(pid, set())
    _THREAD_CTX.pid = pid

def end_project_run(pid: str):
    with _CANCEL_LOCK:
        _RUNNING_PIDS.discard(pid)
        _ACTIVE_PROCS.pop(pid, None)
        _ACTIVE_HTTP.pop(pid, None)
    if getattr(_THREAD_CTX, "pid", None) == pid:
        _THREAD_CTX.pid = None

def is_project_running(pid: str) -> bool:
    with _CANCEL_LOCK:
        return pid in _RUNNING_PIDS

def get_cancel_mode(pid: str = None):
    pid = pid or _current_pid()
    if not pid:
        return None
    with _CANCEL_LOCK:
        return _CANCELLED_PIDS.get(pid)

def is_project_cancelled(pid: str = None) -> bool:
    return get_cancel_mode(pid) is not None

def check_project_cancelled(pid: str = None):
    if is_project_cancelled(pid):
        raise ProjectCancelledError("Cancelado por el usuario.")

def request_cancel_project(pid: str, action: str = "return") -> dict:
    """Marca un proyecto para cancelación inmediata y mata subprocesos/conexiones activas."""
    action = "delete" if action == "delete" else "return"
    with _CANCEL_LOCK:
        _CANCELLED_PIDS[pid] = action
        procs = list(_ACTIVE_PROCS.get(pid, ()))
        conns = list(_ACTIVE_HTTP.get(pid, ()))
        running = pid in _RUNNING_PIDS
    for p in procs:
        try:
            p.terminate()
        except Exception:
            pass
    for c in conns:
        try:
            if getattr(c, "sock", None):
                try:
                    c.sock.shutdown(_sock_c.SHUT_RDWR)
                except Exception:
                    pass
            c.close()
        except Exception:
            pass
    for p in procs:
        try:
            if p.poll() is None:
                p.kill()
        except Exception:
            pass
    return {"running": running, "killed_procs": len(procs), "closed_conns": len(conns), "action": action}

def finalize_cancelled_project(pid: str, work: Path, meta: dict, action: str = None):
    """Limpia archivos parciales y regresa el proyecto a pendientes o lo elimina."""
    mode = action or get_cancel_mode(pid) or "return"
    with _CANCEL_LOCK:
        _CANCELLED_PIDS.pop(pid, None)
    if mode == "delete":
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(DATA_DIR / "pendientes" / pid, ignore_errors=True)
        return "deleted"
    for sub in ("outputs", "sources", "tmp_vision", "tmp_photos"):
        shutil.rmtree(work / sub, ignore_errors=True)
    if not isinstance(meta, dict):
        meta = {"id": pid}
    meta["status"] = "pendientes"
    meta["progress"] = 0
    meta["log"] = "Cancelado por el usuario. Listo para procesar o quitar."
    meta["outputs"] = []
    meta["grid_plan"] = None
    try:
        if work.exists():
            (work / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    except Exception:
        pass
    dst = DATA_DIR / "pendientes" / pid
    dst.parent.mkdir(parents=True, exist_ok=True)
    if work.exists() and work.resolve() != dst.resolve():
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.move(str(work), str(dst))
    return "returned"
# __CANCEL_ENGINE_V153_END__

def run_cmd(cmd):
    pid = _current_pid()
    check_project_cancelled(pid)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if pid:
        with _CANCEL_LOCK:
            _ACTIVE_PROCS.setdefault(pid, set()).add(proc)
    try:
        out, err = proc.communicate()
    finally:
        if pid:
            with _CANCEL_LOCK:
                s = _ACTIVE_PROCS.get(pid)
                if s is not None:
                    s.discard(proc)
    check_project_cancelled(pid)
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)

def get_video_info(path: Path) -> dict:
    r = run_cmd([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:format_tags=creation_time,com.apple.quicktime.creationdate:stream=width,height:stream_tags=rotate,creation_time:stream_side_data=rotation",
        "-of", "json", str(path)
    ])
    dur, ctime, w, h, rot = 0.0, "", 1920, 1080, 0
    try:
        data = json.loads(r.stdout or "{}")
        fmt = data.get("format", {})
        dur = float(fmt.get("duration") or 0.0)
        ftags = fmt.get("tags") or {}
        ctime = ftags.get("com.apple.quicktime.creationdate") or ftags.get("creation_time") or ""
        for s in data.get("streams", []):
            stags = s.get("tags") or {}
            if not ctime and stags.get("creation_time"):
                ctime = stags.get("creation_time")
            if s.get("width") and s.get("height"):
                w, h = int(s["width"]), int(s["height"])
                t_rot = stags.get("rotate")
                if t_rot is not None:
                    rot = int(float(t_rot)) % 360
                for sd in s.get("side_data_list", []):
                    if sd.get("rotation") is not None:
                        rot = int(float(sd["rotation"])) % 360
                break
    except Exception:
        pass
    if not ctime:
        try:
            ctime = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(path.stat().st_mtime))
        except Exception:
            ctime = "2026-01-01T00:00:00Z"
    # Dimensiones efectivas visibles tras metadata de rotacion
    eff_w, eff_h = (h, w) if rot in (90, 270) else (w, h)
    is_horizontal = eff_w >= eff_h
    return {
        "duration": round(dur, 2),
        "creation_time": str(ctime)[:19],
        "width": eff_w,
        "height": eff_h,
        "rot_meta": rot,
        "is_horizontal": is_horizontal,
    }

def get_dur(path: Path) -> float:
    return get_video_info(path)["duration"]

def detect_has_voice(path: Path, start: float, dur: float) -> bool:
    try:
        r = run_cmd([
            "ffmpeg", "-ss", str(start), "-t", str(min(dur, 6.0)), "-i", str(path),
            "-af", "highpass=f=220,lowpass=f=3200,volumedetect", "-f", "null", "-"
        ])
        m = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", r.stderr or "")
        if m:
            return float(m.group(1)) > -31.0
    except Exception:
        pass
    return False

def find_whisper():
    for n in ["whisper-cli", "whisper-cpp", "/opt/homebrew/bin/whisper-cli", "/opt/homebrew/bin/whisper-cpp"]:
        if shutil.which(n): return shutil.which(n)
    return None

def save_meta(work: Path, meta: dict, progress: int = None, log: str = None):
    pid = (meta.get("id") if isinstance(meta, dict) else None) or work.name
    if is_project_cancelled(pid):
        raise ProjectCancelledError("Cancelado por el usuario.")
    now = time.time()
    if progress is not None:
        meta["progress"] = max(0, min(100, int(progress)))
    if log is not None:
        meta["log"] = log
    meta["updated_at"] = now
    st = str(meta.get("status") or "")
    pct = int(meta.get("progress") or 0)
    if st == "en_proceso":
        if not meta.get("started_at"):
            meta["started_at"] = now
        elapsed = max(0.0, now - float(meta.get("started_at") or now))
        meta["elapsed_sec"] = int(round(elapsed))
        if pct >= 100:
            meta["eta_sec"] = 0
        elif pct >= 7 and elapsed >= 4:
            done_span = max(1.0, float(pct - 5))
            meta["eta_sec"] = max(5, int(round((elapsed / done_span) * (100.0 - float(pct)))))
        else:
            meta["eta_sec"] = None
    elif pct >= 100:
        meta["eta_sec"] = 0
    if work.exists():
        (work / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))

def call_ollama(model: str, messages: list, keep_alive="2m", timeout=300, temperature: float = 0.4) -> dict:
    pid = _current_pid()
    check_project_cancelled(pid)
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "format": "json",
        "stream": False,
        "keep_alive": keep_alive,
        "options": {"temperature": float(temperature), "top_p": 0.9}
    }).encode("utf-8")
    parsed = _up_c.urlparse(f"{get_ollama_base_url()}/api/chat")
    conn_cls = _hc_c.HTTPSConnection if parsed.scheme == "https" else _hc_c.HTTPConnection
    conn = conn_cls(
        parsed.hostname or "127.0.0.1",
        parsed.port or (443 if parsed.scheme == "https" else 11434),
        timeout=timeout,
    )
    if pid:
        with _CANCEL_LOCK:
            _ACTIVE_HTTP.setdefault(pid, set()).add(conn)
    try:
        path = parsed.path or "/api/chat"
        if parsed.query:
            path += f"?{parsed.query}"
        conn.request("POST", path, body=payload, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        if resp.status >= 400:
            raise RuntimeError(f"Ollama HTTP {resp.status}: {body[:200]}")
    except Exception:
        check_project_cancelled(pid)
        raise
    finally:
        if pid:
            with _CANCEL_LOCK:
                s = _ACTIVE_HTTP.get(pid)
                if s is not None:
                    s.discard(conn)
        try:
            conn.close()
        except Exception:
            pass
    check_project_cancelled(pid)
    data = json.loads(body)
    return json.loads(data["message"]["content"])

def frames_for_duration(dur: float) -> int:
    if dur <= 12.0: return 6
    if dur <= 30.0: return 14
    if dur <= 60.0: return 26
    if dur <= 120.0: return 45
    return min(80, int(45 + (dur - 120.0) / 5.0))

def tag_labels_text(tags: list) -> str:
    tmap = {t["id"]: t["label"] for t in AVAILABLE_TAGS}
    labels = [tmap.get(t, t) for t in (tags or [])]
    return ", ".join(labels) if labels else "Viaje / General"

def inspect_clip_smart(path: Path, info: dict, tmp_dir: Path, idx: int, tags: list, unload: bool = False) -> dict:
    from color_engine import tags_allow_underwater
    dur = info["duration"]
    n_frames = frames_for_duration(dur)
    start_pad = 1.1 if dur > 6.0 else 0.2
    end_pad = max(start_pad + 0.5, dur - (0.7 if dur > 6.0 else 0.2))
    allow_uw = any(t in WATER_TAGS for t in (tags or [])) or tags_allow_underwater(tags)

    sampled_frames, prev_gray = [], None
    for fi in range(n_frames):
        ts = round(start_pad + (end_pad - start_pad) * (fi / max(1, n_frames - 1)), 2)
        fp = tmp_dir / f"v_{idx}_{fi}.jpg"
        run_cmd(["ffmpeg", "-y", "-ss", str(ts), "-i", str(path), "-vframes", "1", "-vf", "scale=480:-2", "-q:v", "4", str(fp)])
        if not fp.exists() or fp.stat().st_size < 300: continue
        bgr = cv2.imread(str(fp))
        if bgr is None: continue
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        bright = float(np.mean(gray))
        motion = float(np.mean(cv2.absdiff(gray, prev_gray))) if (prev_gray is not None and prev_gray.shape == gray.shape) else 0.0
        prev_gray = gray
        valid = (24.0 < bright < 244.0 and sharp > 24.0 and motion < 44.0)
        rgb_f = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        sampled_frames.append({"ts": ts, "fp": fp, "sharp": sharp, "motion": motion, "valid": valid, "stats": analyze_rgb_stats(rgb_f)})

    default = {
        "desc": path.name, "entorno": "surface", "orientacion": "ok", "calidad": 5,
        "tipo": "paisaje", "es_social": False, "es_epico": False, "es_humor": False,
        "es_vlog_talking": False, "has_voice": False, "animales": "", "has_wildlife": False,
        "best_ts": round(min(max(0.5, dur * 0.3), max(0.5, dur - 1.0)), 2),
        "sharp_score": 0.0, "motion_score": 0.0,
        "color_stats": {"mean_r": 0.4, "mean_g": 0.4, "mean_b": 0.4, "p10": 0.1, "p50": 0.4, "p90": 0.8, "top_luma": 0.4, "bot_luma": 0.4},
        "good_windows": [0.5],
    }
    if not sampled_frames: return default

    pool = [f for f in sampled_frames if f["valid"]] or sampled_frames
    for f in pool:
        f["rank"] = min(f["sharp"], 500.0) * 0.58 + (min(f["motion"], 22.0) * 1.8 if f["motion"] < 38.0 else -35.0)
    ranked = sorted(pool, key=lambda x: x["rank"], reverse=True)
    good_windows = []
    for f in ranked:
        if all(abs(f["ts"] - wts) >= 3.0 for wts in good_windows): good_windows.append(f["ts"])
        if len(good_windows) >= 6: break
    if not good_windows: good_windows = [ranked[0]["ts"]]

    best_ts = good_windows[0]
    avg_sharp = float(np.mean([f["sharp"] for f in ranked[:5]]))
    avg_motion = float(np.mean([f["motion"] for f in ranked[:5]]))
    color_stats = {k: float(np.mean([f["stats"][k] for f in ranked[:8]])) for k in ["mean_r", "mean_g", "mean_b", "p10", "p50", "p90", "top_luma", "bot_luma"]}

    near_best = sorted(pool, key=lambda x: abs(x["ts"] - best_ts))[:3]
    extra_best = [x for x in ranked[:6] if x not in near_best][:3]
    vision_pick = sorted(near_best + extra_best, key=lambda x: x["ts"])
    b64s = [base64.b64encode(f["fp"].read_bytes()).decode("utf-8") for f in vision_pick]
    has_voice = detect_has_voice(path, best_ts, min(dur - best_ts, 5.0))

    try:
        tags_str = tag_labels_text(tags)
        ent_rule = (
            "- entorno: 'underwater' SOLO si la camara esta sumergida bajo el agua, 'sunset' si es atardecer, o 'surface' en todo lo demas.\n"
            if allow_uw else
            "- entorno: 'sunset' si es atardecer/hora dorada, o 'surface' (PROHIBIDO usar 'underwater', este viaje NO es de mar ni snorkel).\n"
        )
        prompt = (
            f"Contexto del viaje: {tags_str}. Audio detecto voz hablada: {has_voice}.\n"
            f"Analiza estos {len(b64s)} fotogramas y responde SOLO JSON con 10 claves:\n"
            "- desc: que pasa realmente (NO inventes mar si no hay mar). Max 20 palabras.\n"
            + ent_rule +
            "- cielo_hacia: gravedad real ('arriba' normal - NUNCA gires un 16:9 derecho, 'abajo', 'izquierda', 'derecha').\n"
            "- calidad: 1 a 10 (1-2 limpiando lente/dedo/piso/borroso; 7-10 fotaza/accion/momento real).\n"
            "- tipo: 'accion' (salto/surf/fogata/deporte/desmadre), 'paisaje', 'social', 'humor', o 'basura'.\n"
            "- es_social: true si hay personas en primer plano/selfie; false si es paisaje o silueta lejana.\n"
            "- es_vlog_talking: true SI alguien esta grabandose tipo vlog mirando/hablando a la camara o contando algo; false si es B-roll/paisaje/accion pura.\n"
            "- es_epico: true SOLO por hazana o rareza extrema (cliff jump/backflip, tiburon, muchas tortugas juntas).\n"
            "- es_humor: true si hay fail, caida, cara chistosa o contraste absurdo.\n"
            "- animales: nombre corto del animal visible en el cuadro (ej. 'tortuga', 'peces', 'mantarraya', 'delfin', 'caballo', 'perro') o '' si no hay animales."
        )
        res = call_ollama(VISION_MODEL, [{"role": "user", "content": prompt, "images": b64s}], keep_alive=0 if unload else "2m", timeout=180)
        from color_engine import tags_allow_underwater
        allow_uw_ph = any(t in WATER_TAGS for t in (tags or [])) or tags_allow_underwater(tags)
        ent = res.get("entorno", "surface")
        if ent not in {"underwater", "sunset", "surface"}: ent = "surface"
        if not allow_uw_ph and ent == "underwater": ent = "surface"
        if not allow_uw:
            if ent == "underwater": ent = "surface"
        else:
            if color_stats["top_luma"] < 0.72 and (
                (color_stats["mean_g"] > color_stats["mean_r"] * 1.24 and color_stats["mean_b"] > color_stats["mean_r"] * 1.12)
                or (color_stats["mean_b"] > color_stats["mean_r"] * 1.25 and color_stats["mean_g"] > color_stats["mean_r"] * 1.08)
            ):
                ent = "underwater"
        ori = {"arriba": "ok", "abajo": "upside_down", "izquierda": "rot90_cw", "derecha": "rot90_ccw"}.get(str(res.get("cielo_hacia", "arriba")).strip().lower(), "ok")
        cal = max(1, min(10, int(res.get("calidad", 6))))
        if avg_sharp < 34.0: cal = min(cal, 3)
        tp = str(res.get("tipo", "paisaje")).strip().lower()
        if tp not in {"accion", "paisaje", "social", "humor", "basura"}: tp = "paisaje"
        es_vt = bool(res.get("es_vlog_talking", False)) and (has_voice or dur >= 4.0)
        anim = str(res.get("animales", "") or "").strip().lower()
        if anim in {"ninguno", "ninguna", "no", "none", "n/a", "nada", "false"}: anim = ""
        return {
            "desc": str(res.get("desc", path.name)).strip()[:180], "entorno": ent, "orientacion": ori,
            "calidad": cal, "tipo": tp, "es_social": bool(res.get("es_social", tp == "social")),
            "es_vlog_talking": es_vt, "es_epico": bool(res.get("es_epico", False)),
            "es_humor": bool(res.get("es_humor", tp == "humor")), "has_voice": has_voice,
            "animales": anim[:40], "has_wildlife": bool(anim),
            "best_ts": best_ts, "sharp_score": round(avg_sharp, 1), "motion_score": round(avg_motion, 1),
            "color_stats": color_stats, "good_windows": good_windows,
        }
    except Exception:
        default.update({"best_ts": best_ts, "has_voice": has_voice, "sharp_score": round(avg_sharp, 1), "motion_score": round(avg_motion, 1), "color_stats": color_stats, "good_windows": good_windows})
        return default
    finally:
        for f in sampled_frames: f["fp"].unlink(missing_ok=True)




def build_video_vf(asp: str, orientacion: str, manual_rot: int, crop_x: float = 0.5, lut_path: Path = None, letterbox: bool = False) -> str:
    filters = []
    if manual_rot in (90, 180, 270):
        if manual_rot == 90: filters.append("transpose=1")
        elif manual_rot == 180: filters.append("hflip,vflip")
        elif manual_rot == 270: filters.append("transpose=2")
    else:
        if orientacion == "upside_down": filters.append("hflip,vflip")
        elif orientacion == "rot90_cw": filters.append("transpose=1")
        elif orientacion == "rot90_ccw": filters.append("transpose=2")

    cx = float(np.clip(crop_x, 0.0, 1.0))
    if asp == "9:16":
        if letterbox:
            filters.append("scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black")
        else:
            filters.append(f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920:(iw-1080)*{cx:.3f}:(ih-1920)/2")
    else:
        filters.append("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080:(iw-1920)/2:(ih-1080)/2")

    if lut_path and lut_path.exists():
        safe_lut = str(lut_path).replace("\\", "/").replace(":", "\\:")
        filters.append(f"lut3d=file='{safe_lut}':interp=trilinear")

    filters.append("unsharp=3:3:0.24:3:3:0.0")
    return ",".join(filters)



def collect_media(pdir: Path, meta: dict):
    """Recoleccion estricta sobre inputs y source_folders (soporta carpetas externas, USB y acentos NFC/NFD)."""
    vids, imgs = [], []
    blocked_roots = {Path("/").resolve(), Path.home().resolve()}
    try:
        blocked_roots.add(RAYCUE_DIR.resolve())
    except Exception:
        pass

    dirs = [pdir / "inputs"]
    for sf in meta.get("source_folders", []):
        if not sf:
            continue
        p = _resolve_dir_v152(sf)
        if not p or p in blocked_roots:
            continue
        if p not in dirs:
            dirs.append(p)

    seen = set()
    for d in dirs:
        if not d.exists():
            continue
        for root, subdirs, files in os.walk(str(d), followlinks=True):
            subdirs[:] = [s for s in sorted(subdirs) if not s.startswith(".") and s != "ContentApp_Data"]
            for fn in sorted(files):
                if fn.startswith(".") or fn.startswith("._"):
                    continue
                f = Path(root) / fn
                try:
                    rp = str(f.resolve())
                except OSError:
                    rp = str(f)
                if rp in seen:
                    continue
                seen.add(rp)
                suf = f.suffix.lower()
                if suf in _VIDEO_EXTS_V152:
                    vids.append(f)
                elif suf in _PHOTO_EXTS_V152:
                    imgs.append(f)
    return vids, imgs

def sanitize_hooks(ops: list, tags: list) -> list:
    allow_water = any(t in WATER_TAGS for t in (tags or [])) or not tags
    clean = []
    for ph in (ops or []):
        s = str(ph).strip().strip('"').strip("'")
        low = s.lower()
        if len(s) < 6 or len(s) > 85:
            continue
        if any(b in low for b in BANNED_CLICHES):
            continue
        if not allow_water and any(w in low for w in ["el mar", "bajo el agua", "olas", "profundidades", "snorkel"]):
            continue
        if s not in clean:
            clean.append(s)
    return clean[:3]

def is_bad_script(script: str, min_words: int = 22) -> bool:
    s = (script or "").strip()
    low = s.lower()
    if len(s.split()) < min_words:
        return True
    meta_leaks = ["palabras", "en espanol", "en español", "reflexivo corto", "narrativo", "guion_voiceover", "vacio", "vacío", "bienvenidos a"]
    return any(m in low for m in meta_leaks)

def write_real_voiceover(titulo: str, estilo: str, tags: list, clip_descs: list, target_words: int = 75) -> str:
    tags_str = tag_labels_text(tags)
    tone_guide = build_tag_tone_guide(tags)
    allow_water = any(t in WATER_TAGS for t in (tags or []))
    ban_water = "" if allow_water else "PROHIBIDO mencionar mar, agua, olas o snorkel porque este proyecto NO es de mar.\n"
    prompt = (
        f"Escribe un guion de voiceover de corrido (tipo teleprompter, SIN timestamps ni marcas) en espanol mexicano real "
        f"(persona autentica de 25 anos, cero cursileria, cero frases motivacionales).\n"
        f"TAGS REALES DEL PROYECTO: {tags_str}.\n"
        f"GUIA DE TONO Y VOCABULARIO SEGUN ESTOS TAGS:\n{tone_guide}\n"
        f"Estilo: {estilo} ({titulo}).\n"
        f"Escenas en orden cronologico:\n- " + "\n- ".join(clip_descs[:12]) + "\n\n"
        f"{ban_water}"
        f"REGLAS:\n"
        f"- Aprox {target_words} palabras de TEXTO HABLADO REAL listo para leer al microfono.\n"
        f"- PROHIBIDO saludar ('Hola', 'Bienvenidos'), PROHIBIDO frases cliché ('out of office', 'fuera de la ruta', 'desconectar para conectar').\n"
        f"- Devuelve SOLO JSON con clave 'guion' (string)."
    )
    try:
        res = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=120, temperature=0.78)
        txt = str(res.get("guion", "")).strip()
        if txt and not is_bad_script(txt, min_words=18):
            return txt
    except Exception:
        pass
    return ""

def render_edl_to_mp4(edl: list, asp: str, out_dir: Path, vid_id: str, pid: str) -> tuple:
    segs = []
    total_dur = 0.0
    updated_edl = []
    for si, cut in enumerate(edl):
        src_path = Path(cut["path"])
        if not src_path.exists():
            continue
        st = max(0.0, float(cut.get("start", 0.0)))
        du = max(0.5, float(cut.get("duration", 2.0)))
        ent = cut.get("entorno", "surface")
        ori = cut.get("orientacion", "ok")
        m_rot = int(cut.get("manual_rot", 0)) % 360
        cx = float(cut.get("crop_x", 0.5))
        cstats = cut.get("color_stats")

        lut_path = None
        if cstats:
            lut_path = out_dir / f"lut_{vid_id}_{si}.cube"
            generate_clip_cube_lut(cstats, ent, lut_path, size=17)

        vf = build_video_vf(asp, ori, m_rot, cx, lut_path, letterbox=bool(cut.get("letterbox", False)))
        seg = out_dir / f"tmp_{vid_id}_{si}.mp4"
        run_cmd([
            "ffmpeg", "-y", "-ss", str(st), "-t", str(du), "-i", str(src_path),
            "-vf", vf, "-r", "30", "-pix_fmt", "yuv420p",
            *VIDEO_ENC_ARGS,
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            "-metadata:s:v:0", "rotate=0", str(seg)
        ])
        if lut_path:
            lut_path.unlink(missing_ok=True)

        if seg.exists() and seg.stat().st_size > 1000:
            segs.append(seg)
            total_dur += du
            thumb_name = f"thumb_{vid_id}_{si}.jpg"
            thumb_p = out_dir / thumb_name
            run_cmd(["ffmpeg", "-y", "-ss", str(min(0.4, du * 0.4)), "-i", str(seg), "-vframes", "1", "-vf", "scale=240:-2", "-q:v", "5", str(thumb_p)])
            cut_copy = dict(cut)
            cut_copy["manual_rot"] = m_rot
            cut_copy["crop_x"] = round(cx, 2)
            cut_copy["thumb_url"] = f"/media/entregados/{pid}/outputs/{thumb_name}?t={int(time.time())}"
            updated_edl.append(cut_copy)

    final_mp4 = out_dir / f"{vid_id}.mp4"
    if segs:
        ctxt = out_dir / f"c_{vid_id}.txt"
        ctxt.write_text("\n".join([f"file '{s.resolve()}'" for s in segs]))
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ctxt), "-c", "copy", str(final_mp4)])
        for s in segs: s.unlink(missing_ok=True)
        ctxt.unlink(missing_ok=True)

    return final_mp4.exists(), round(total_dur, 1), updated_edl

def pick_best_clips(clips: list, cat: str, count: int, used_global: dict, chronological: bool = False, orient_lock: str = None) -> list:
    base = list(clips)
    if orient_lock == "horiz":
        hz = [c for c in base if c.get("is_horizontal")]
        if len(hz) >= 3: base = hz
    elif orient_lock == "vert":
        vt = [c for c in base if not c.get("is_horizontal")]
        if len(vt) >= 3: base = vt

    if cat == "cine":
        preferred = [c for c in base if (not c["es_social"] or c["tipo"] == "paisaje") and not c.get("es_vlog_talking") and c["calidad"] >= 6]
    elif cat == "accion":
        preferred = [c for c in base if (c["tipo"] == "accion" or c["motion_score"] >= 8.0) and not c.get("es_vlog_talking") and c["calidad"] >= 5]
    elif cat == "nostalgia":
        preferred = [c for c in base if not c.get("es_vlog_talking") and c["calidad"] >= 5]
    elif cat == "epico":
        preferred = [c for c in base if c.get("es_epico") and c["calidad"] >= 6]
    elif cat == "humor":
        preferred = [c for c in base if (c.get("es_humor") or c["tipo"] == "humor" or c["entorno"] == "sunset" or c["calidad"] >= 7)]
    elif cat in ("vlog", "youtube"):
        talking = [c for c in base if c.get("es_vlog_talking") and c["calidad"] >= 4]
        broll = [c for c in base if not c.get("es_vlog_talking") and c["calidad"] >= 5]
        preferred = talking + broll
    else:
        preferred = [c for c in base if c["calidad"] >= 5]

    pool = preferred if len(preferred) >= min(count, 2) else base
    chosen, used_local = [], set()
    if cat in ("vlog", "youtube"):
        ordered = sorted(pool, key=lambda c: (0 if c.get("es_vlog_talking") else 1, used_global.get(c["file"], 0), -c["calidad"]))
    else:
        ordered = sorted(pool, key=lambda c: (used_global.get(c["file"], 0), -c["calidad"], -c["sharp_score"]))

    for c in ordered:
        if c["file"] in used_local: continue
        if used_global.get(c["file"], 0) >= 3 and len(pool) >= count: continue
        chosen.append(c); used_local.add(c["file"])
        if len(chosen) >= count: break

    if len(chosen) < count:
        for c in sorted(base, key=lambda c: (used_global.get(c["file"], 0), -c["calidad"])):
            if c["file"] not in used_local:
                chosen.append(c); used_local.add(c["file"])
            if len(chosen) >= count: break

    for c in chosen: used_global[c["file"]] = used_global.get(c["file"], 0) + 1

    if chronological and len(chosen) >= 3:
        if cat == "youtube":
            hook = max(chosen, key=lambda c: (2 if c.get("es_vlog_talking") else 0, c["calidad"], c["sharp_score"]))
        else:
            hook = max(chosen, key=lambda c: (1 if c.get("es_epico") else 0, 1 if c.get("has_voice") else 0, c["calidad"], c["sharp_score"]))
        rest = sorted([c for c in chosen if c["file"] != hook["file"]], key=lambda c: (c["creation_time"], c["file"]))
        return [hook] + rest
    elif chosen:
        hook = max(chosen, key=lambda c: (c["calidad"], c["sharp_score"]))
        return [hook] + [c for c in chosen if c["file"] != hook["file"]]
    return chosen



def process_video_project(pid: str, mode: str):
    work = DATA_DIR / "en_proceso" / pid
    shutil.move(str(DATA_DIR / "pendientes" / pid), str(work))
    meta = json.loads((work / "meta.json").read_text())
    tags = meta.get("tags", [])
    intents = meta.get("intents", [])
    meta.update({"status": "en_proceso", "mode": mode, "started_at": time.time(), "eta_sec": None, "elapsed_sec": 0})
    save_meta(work, meta, 5, "Escaneando carpeta exacta en RAYCUE (cero leaks)...")
    begin_project_run(pid)
    try:
        vids, _ = collect_media(work, meta)
        # __FIX_SCAN_V152_START__
        if not vids:
            _f152 = []
            for _kn152, _kv152 in list(locals().items()):
                if _kn152.startswith('_') or _kn152 == 'vids': continue
                if isinstance(_kv152, dict):
                    for _dk152 in ('source_folders', 'folders', 'folder_paths', 'paths', 'folder'):
                        _dv152 = _kv152.get(_dk152)
                        if isinstance(_dv152, (list, tuple, set)): _f152.extend([str(x) for x in _dv152 if x])
                        elif isinstance(_dv152, (str, Path)) and str(_dv152): _f152.append(str(_dv152))
                elif _kn152 in ('source_folders', 'folders', 'folder', 'folder_paths', 'src_folders', 'dirs'):
                    if isinstance(_kv152, (list, tuple, set)): _f152.extend([str(x) for x in _kv152 if x])
                    elif isinstance(_kv152, (str, Path)) and str(_kv152): _f152.append(str(_kv152))
            _found152 = _scan_media_files_v152(_f152, want_kind='video', as_str=False)
            if _found152:
                if isinstance(vids, list): vids.extend(_found152)
                else: vids = _found152
        # __FIX_SCAN_V152_END__
        if not vids:
            raise RuntimeError("No se encontraron videos en la carpeta seleccionada.")

        max_scan = 28
        sampled = vids if len(vids) <= max_scan else [vids[int(i * (len(vids) / max_scan))] for i in range(max_scan)]

        tmp_dir = work / "tmp_vision"
        tmp_dir.mkdir(exist_ok=True)
        clips = []
        total_v = len(sampled)
        for i, v in enumerate(sampled):
            vinfo = get_video_info(v)
            dur = vinfo["duration"]
            nf = frames_for_duration(dur) if dur >= 1.2 else 0
            pct = 7 + int((i / max(1, total_v)) * 42)
            save_meta(work, meta, pct, f"Analizando nitidez, voz y gravedad {i+1}/{total_v} ({dur}s, {nf} cuadros)...")
            if dur < 1.2: continue
            vision_info = inspect_clip_smart(v, vinfo, tmp_dir, i, tags, unload=(i == total_v - 1))
            clips.append({"file": v.name, "path": str(v), **vinfo, **vision_info})
        shutil.rmtree(tmp_dir, ignore_errors=True)
        try:
            (work / "clips_cache.json").write_text(json.dumps(clips, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

        good = [c for c in clips if c["calidad"] >= 3 and c["tipo"] != "basura"]
        if len(good) >= 4: clips = good
        if not clips:
            raise RuntimeError("No se pudieron analizar clips validos.")

        # Orden cronologico real (creation_time + secuencia de archivo)
        clips.sort(key=lambda c: (c["creation_time"], c["file"]))

        # Detectar si Cinematografico debe ir 100% horizontal o 100% vertical (NUNCA mezclado)
        cine_cands = [c for c in clips if not c["es_social"] or c["tipo"] == "paisaje"]
        h_cnt = sum(1 for c in cine_cands if c.get("is_horizontal"))
        v_cnt = len(cine_cands) - h_cnt
        cine_asp = "16:9" if h_cnt >= v_cnt else "9:16"
        cine_lock = "horiz" if cine_asp == "16:9" else "vert"

        has_real_epic = any(c.get("es_epico") for c in clips)
        has_real_action = any(c["tipo"] == "accion" or c["motion_score"] >= 10.0 for c in clips)

        # Armar lista de moldes segun los tags de intencion elegidos (o modo por defecto)
        active_intents = set(intents) if intents else (
            {"accion", "nostalgia", "cine", "epico", "humor", "vlog", "youtube"} if mode == "completo"
            else ({"youtube"} if mode == "youtube" else {"accion", "nostalgia", "cine", "epico", "humor", "vlog"})
        )

        specs = []
        if "accion" in active_intents and (has_real_action or "accion" in intents):
            specs.append({"id": "reel_1_accion", "cat": "accion", "asp": "9:16", "lock": None, "estilo": "Acción Rápida + Ironía", "cuts": 11, "chrono": False, "vo_words": 0})
            specs.append({"id": "reel_2_accion", "cat": "accion", "asp": "9:16", "lock": None, "estilo": "Contraste Dinámico", "cuts": 10, "chrono": False, "vo_words": 0})
        if "nostalgia" in active_intents:
            specs.append({"id": "reel_3_nostalgia", "cat": "nostalgia", "asp": "9:16", "lock": None, "estilo": "Full Nostalgia (Corto)", "cuts": 9, "chrono": True, "vo_words": 0})
        if "cine" in active_intents:
            specs.append({"id": "reel_4_cine", "cat": "cine", "asp": cine_asp, "lock": cine_lock, "estilo": f"Cinematográfico Puro ({cine_asp})", "cuts": 5, "chrono": False, "vo_words": 55})
        if "epico" in active_intents and (has_real_epic or "epico" in intents):
            specs.append({"id": "reel_5_epico", "cat": "epico", "asp": "9:16", "lock": None, "estilo": "Momento Épico Crudo", "cuts": 2, "chrono": False, "vo_words": 0})
        if "humor" in active_intents:
            specs.append({"id": "reel_6_humor", "cat": "humor", "asp": "9:16", "lock": None, "estilo": "Humor Crudo Sin Filtro", "cuts": 2, "chrono": False, "vo_words": 0})
        if "vlog" in active_intents:
            specs.append({"id": "reel_7_vlog", "cat": "vlog", "asp": "9:16", "lock": None, "estilo": "Mini Vlog Narrado (~1 min)", "cuts": 13, "chrono": True, "vo_words": 130})
            specs.append({"id": "reel_8_vlog", "cat": "vlog", "asp": "9:16", "lock": None, "estilo": "Widescreen Mini Vlog (Loop)", "cuts": 13, "chrono": True, "vo_words": 0, "letterbox": True})
        if "youtube" in active_intents:
            specs.append({"id": "yt_1_doc", "cat": "youtube", "asp": "16:9", "lock": "horiz", "estilo": "YouTube Documental Indie 1", "cuts": 16, "chrono": True, "vo_words": 180})
            specs.append({"id": "yt_2_doc", "cat": "youtube", "asp": "16:9", "lock": "horiz", "estilo": "YouTube Documental Indie 2", "cuts": 16, "chrono": True, "vo_words": 180})

        if not specs:
            specs.append({"id": "reel_4_cine", "cat": "cine", "asp": cine_asp, "lock": cine_lock, "estilo": f"Cinematográfico ({cine_asp})", "cuts": 5, "chrono": False, "vo_words": 55})
            specs.append({"id": "reel_7_vlog", "cat": "vlog", "asp": "9:16", "lock": None, "estilo": "Mini Vlog Narrado", "cuts": 12, "chrono": True, "vo_words": 120})

        save_meta(work, meta, 52, f"IA armando {len(specs)} historias coherentes ({tag_labels_text(tags)})...")
        used_global = {}
        window_idx = {}
        planned_packs = []
        for sp in specs:
            chosen = pick_best_clips(clips, sp["cat"], min(sp["cuts"], len(clips)), used_global, chronological=sp["chrono"], orient_lock=sp["lock"])
            planned_packs.append((sp, chosen))

        tags_str = tag_labels_text(tags)
        allow_water = any(t in WATER_TAGS for t in (tags or []))
        water_rule = "" if allow_water else "- PROHIBIDO mencionar mar, agua, olas, snorkel o profundidades.\n"

        brief = [{
            "id": sp["id"],
            "estilo": sp["estilo"],
            "requiere_voiceover_palabras": sp["vo_words"],
            "escenas_en_orden": [c["desc"] for c in chosen[:10]],
        } for sp, chosen in planned_packs]

        tone_guide = build_tag_tone_guide(tags)
        prompt = (
            f"Eres guionista de contenido en espanol mexicano natural (humor seco/real, CERO cursileria ni frases de influencer).\n"
            f"TAGS REALES DEL PROYECTO: {tags_str}.\n"
            f"TONO Y VOCABULARIO OBLIGATORIO SEGUN LOS TAGS:\n{tone_guide}\n"
            f"REGLAS ESTRICTAS:\n"
            f"{water_rule}"
            f"- Adapta el tono, vocabulario y enfoque al contexto REAL de los tags (ej. un 'Día en la vida / Vlog' suena cotidiano y real, NUNCA a vacaciones ni aventura extrema; 'Montaña / Camping / Roadtrip' usa lenguaje de cerro, frío, fogata o carretera).\n"
            f"- El 'titulo' y cada frase en 'opciones_frases' deben describir lo que REALMENTE pasa en 'escenas_en_orden' y ser DISTINTOS entre cada video del lote (cero repetir la misma idea).\n"
            f"- Para 'Humor Crudo Sin Filtro', contrasta humor acido/real de la vida cotidiana encima de una toma buena.\n"
            f"- Para 'Mini Vlog Narrado', escribe texto hablado de corrido (sin tiempos) adaptado al plan real.\n"
            f"- ESTRICTAMENTE PROHIBIDO frases gastadas o genéricas: 'out of office', 'fuera de ruta', 'fuera de la ruta', 'modo vacaciones', 'desconectar para conectar', 'el agua no miente', 'cada reto', 'instante eterno', 'bienvenidos a nuestro viaje'.\n"
            f"- En 'guion_voiceover': si requiere_voiceover_palabras == 0 pon \"\". Si > 0, entrega el TEXTO REAL HABLADO.\n\n"
            f"VIDEOS:\n{json.dumps(brief, ensure_ascii=False)}\n\n"
            f"Responde SOLO JSON con clave 'textos' (lista de objetos: id, titulo, opciones_frases, audio_sugerido, guion_voiceover)."
        )

        text_map = {}
        try:
            plan_res = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=240, temperature=0.8)
            for item in (plan_res.get("textos") or []):
                if isinstance(item, dict) and item.get("id"):
                    text_map[item["id"]] = item
        except Exception:
            pass

        out_dir = work / "outputs"
        out_dir.mkdir(exist_ok=True)
        results = []
        total_out = max(1, len(planned_packs))

        for idx, (sp, chosen) in enumerate(planned_packs):
            vid_id, cat, asp = sp["id"], sp["cat"], sp["asp"]
            min_d, max_d = DUR_LIMITS.get(cat, (2.5, 4.8))
            tinfo = text_map.get(vid_id, {})
            titulo = tinfo.get("titulo") or sp["estilo"]

            pct = 56 + int((idx / total_out) * 41)
            save_meta(work, meta, pct, f"Renderizando color editorial 3D ({idx+1}/{total_out}): {titulo}...")

            edl = []
            for ci, c in enumerate(chosen):
                cdur = c["duration"]
                # Flash-forward Hook #1 en Vlogs: golpe rapido de 2.2s (0.5-1s prep + accion)
                if sp["chrono"] and ci == 0 and cat == "vlog":
                    du = round(min(2.4, max(1.0, cdur - 0.3)), 2)
                else:
                    du = round(min(max(min_d, (min_d + max_d) * 0.55), max_d, max(0.7, cdur - 0.3)), 2)
                wins = c.get("good_windows") or [c["best_ts"]]
                wi = window_idx.get(c["file"], 0)
                st = float(wins[wi % len(wins)])
                window_idx[c["file"]] = wi + 1
                if st + du > cdur - 0.15:
                    st = max(0.0, round(cdur - du - 0.15, 2))

                edl.append({
                    "file": c["file"],
                    "path": c["path"],
                    "start": round(st, 2),
                    "duration": du,
                    "entorno": c["entorno"],
                    "orientacion": c["orientacion"],
                    "manual_rot": 0,
                    "crop_x": 0.5,
                    "letterbox": bool(sp.get("letterbox", False)) and bool(c.get("is_horizontal", False)),
                    "has_voice": c.get("has_voice", False),
                    "es_vlog_talking": c.get("es_vlog_talking", False),
                    "desc": c["desc"],
                    "color_stats": c["color_stats"],
                })

            ok, total_dur, final_edl = render_edl_to_mp4(edl, asp, out_dir, vid_id, pid)

            ops = sanitize_hooks(tinfo.get("opciones_frases") or [], tags)
            vo = str(tinfo.get("guion_voiceover") or "").strip()
            if sp["vo_words"] > 0 and is_bad_script(vo, min_words=20):
                vo = write_real_voiceover(titulo, sp["estilo"], tags, [c["desc"] for c in chosen], target_words=sp["vo_words"])
            elif sp["vo_words"] == 0:
                vo = ""

            results.append({
                "id": vid_id,
                "titulo": titulo,
                "aspect": asp,
                "estilo": sp["estilo"],
                "opciones_frases": ops,
                "audio_sugerido": tinfo.get("audio_sugerido", "Indie / ambiente natural"),
                "guion_voiceover": vo,
                "duracion": f"{int(round(total_dur))}s",
                "url": f"/media/entregados/{pid}/outputs/{vid_id}.mp4?t={int(time.time())}" if ok else "",
                "edl": final_edl,
            })

        meta.update({"outputs": results, "status": "entregados"})
        save_meta(work, meta, 100, f"Listo: {len(results)} videos con color editorial y cronologia real.")
        shutil.move(str(work), str(DATA_DIR / "entregados" / pid))
    except ProjectCancelledError:
        finalize_cancelled_project(pid, work, meta)
    except Exception as e:
        if is_project_cancelled(pid):
            finalize_cancelled_project(pid, work, meta)
        else:
            try:
                save_meta(work, meta, meta.get("progress", 0), f"Error: {e}")
            except ProjectCancelledError:
                finalize_cancelled_project(pid, work, meta)
    finally:
        end_project_run(pid)

def rerender_video_from_edl(pid: str, vid_id: str, new_edl: list) -> dict:
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists():
        raise FileNotFoundError("Proyecto no encontrado en entregados.")
    meta = json.loads((pdir / "meta.json").read_text())
    target = next((o for o in meta.get("outputs", []) if o.get("id") == vid_id), None)
    if not target:
        raise FileNotFoundError("Video no encontrado.")

    out_dir = pdir / "outputs"
    ok, total_dur, updated_edl = render_edl_to_mp4(new_edl, target.get("aspect", "9:16"), out_dir, vid_id, pid)
    if not ok:
        raise RuntimeError("No se pudo renderizar el video editado.")

    target["edl"] = updated_edl
    target["duracion"] = f"{int(round(total_dur))}s"
    target["url"] = f"/media/entregados/{pid}/outputs/{vid_id}.mp4?t={int(time.time())}"
    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return target

def edit_photo_output(pid: str, photo_name: str, rot_deg: int = None, crop_x: float = None, preset: str = None, intensity: float = None) -> dict:
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists():
        raise FileNotFoundError("Proyecto no encontrado.")
    meta = json.loads((pdir / "meta.json").read_text())
    target = next((o for o in meta.get("outputs", []) if o.get("name") == photo_name), None)
    if not target:
        raise FileNotFoundError("Foto no encontrada.")

    if rot_deg is not None:
        target["rot_deg"] = int(rot_deg) % 360
    if crop_x is not None:
        target["crop_x"] = round(float(np.clip(crop_x, 0.0, 1.0)), 3)
    if preset is not None:
        target["preset"] = preset
    if intensity is not None:
        target["intensity"] = round(float(np.clip(intensity, 0.0, 1.0)), 2)
    elif "intensity" not in target:
        target["intensity"] = 0.85

    src_p = Path(target.get("src_path", ""))
    dst_p = pdir / "outputs" / photo_name
    if not src_p.exists():
        img = ImageOps.exif_transpose(Image.open(dst_p)).convert("RGB")
        if rot_deg is not None:
            img = img.transpose(Image.Transpose.ROTATE_270)
        img.save(dst_p, "JPEG", quality=94, optimize=True)
    else:
        used_p = render_photo_variant(
            src_p, dst_p,
            preset=target.get("preset", "kodak_35mm"),
            rot_deg=target.get("rot_deg", 0),
            crop_x=target.get("crop_x", 0.5),
            intensity=target.get("intensity", 0.85),
            is_frozen=(target.get("type") == "frozen_frame"),
            force_4x5=(meta.get("mode", "grid") != "sueltas"),
        )
        target["preset"] = used_p

    new_url = f"/media/entregados/{pid}/outputs/{photo_name}?t={int(time.time() * 1000)}"
    target["url"] = new_url

    gp = meta.get("grid_plan")
    sync_fields = {
        "url": new_url,
        "rot_deg": target.get("rot_deg", 0),
        "crop_x": target.get("crop_x", 0.5),
        "preset": target.get("preset"),
        "intensity": target.get("intensity", 0.85),
    }
    if isinstance(gp, dict):
        for slot in ["izquierda", "derecha"]:
            if isinstance(gp.get(slot), dict) and gp[slot].get("name") == photo_name:
                gp[slot].update(sync_fields)
        for d in gp.get("dump", []):
            if d.get("name") == photo_name:
                d.update(sync_fields)

    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return {"url": new_url, "photo": target, "outputs": meta["outputs"], "grid_plan": gp}

def apply_preset_to_grid(pid: str, preset: str, intensity: float = 0.85) -> dict:
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists():
        raise FileNotFoundError("Proyecto no encontrado.")
    meta = json.loads((pdir / "meta.json").read_text())
    gp = meta.get("grid_plan")
    names = set()
    if isinstance(gp, dict):
        if isinstance(gp.get("izquierda"), dict): names.add(gp["izquierda"]["name"])
        if isinstance(gp.get("derecha"), dict): names.add(gp["derecha"]["name"])
        for d in gp.get("dump", []):
            if d.get("name"): names.add(d["name"])
    else:
        names = {o["name"] for o in meta.get("outputs", []) if o.get("name")}

    last_res = None
    for nm in names:
        last_res = edit_photo_output(pid, nm, preset=preset, intensity=intensity)
    meta = json.loads((pdir / "meta.json").read_text())
    return {"outputs": meta["outputs"], "grid_plan": meta.get("grid_plan")}

def score_photo_with_vision(img_path: Path, tags: list, unload: bool = False) -> dict:
    try:
        pil_img = ImageOps.exif_transpose(Image.open(img_path)).convert("RGB")
        pil_img.thumbnail((512, 512))
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(np.asarray(pil_img), cv2.COLOR_RGB2BGR), [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok: raise RuntimeError("encode fail")
        b64 = base64.b64encode(buf.tobytes()).decode("utf-8")
        tags_str = tag_labels_text(tags)
        prompt = (
            f"Evalua esta foto para un Photo Dump 10/10 y Grid simetrico de Instagram (viaje: {tags_str}). Responde SOLO JSON con 8 claves:\n"
            "- calidad: 1 a 10 (1-3 si es foto random fea, mesa sucia, interior oscuro sin composicion o borrosa; 7-10 fotaza estetica).\n"
            "- cielo_hacia: gravedad real ('arriba', 'abajo', 'izquierda', 'derecha').\n"
            "- es_fiesta_o_selfie: true si es fiesta/bar/grupo posando o selfie cerrado; false si es concepto/paisaje limpio.\n"
            "- rol: 'lateral' SOLO para CONCEPTO estetico limpio para Izquierda/Derecha (arquitectura en sunset, playa, acuario, senaletica, surf, paisaje - PROHIBIDO fiesta/selfie); 'dump' para historia personal; 'descartar' si es fea/borrosa/random sin estetica.\n"
            "- concepto: 1 palabra del concepto visual (acuario, arquitectura, playa, surf, montana, calle, agua, atardecer, fiesta, retrato).\n"
            "- dump_slot: clasifica EXACTAMENTE en uno de estos 6: "
            "'portada_yo' (tu natural/fit pic donde sales bien y se ve tu cara/estilo para #1), "
            "'lugar_estetico' (paisaje/vista/arquitectura/comida MUY estetica para #2), "
            "'tu_gente' (foto divertida con amigos/familia para #3), "
            "'fit_detalle' (outfit, accesorio, tabla, close-up con onda para #4), "
            "'random_onda' (objeto curioso, comida rica o momento cool para #5), "
            "'selfie_buena' (selfie nitida con buena luz para #6).\n"
            "- entorno: 'underwater', 'sunset' o 'surface'.\n"
            "- desc: descripcion breve max 12 palabras."
        )
        res = call_ollama(VISION_MODEL, [{"role": "user", "content": prompt, "images": [b64]}], keep_alive=0 if unload else "2m", timeout=90)
        cal = max(1, min(10, int(res.get("calidad", 5))))
        auto_rot = {"arriba": 0, "abajo": 180, "izquierda": 90, "derecha": 270}.get(str(res.get("cielo_hacia", "arriba")).strip().lower(), 0)
        es_social = bool(res.get("es_fiesta_o_selfie", False))
        rol = res.get("rol", "dump")
        if rol not in {"lateral", "dump", "descartar"}: rol = "dump"
        if es_social and rol == "lateral": rol = "dump"
        slot = str(res.get("dump_slot", "random_onda")).strip().lower()
        if slot not in {"portada_yo", "lugar_estetico", "tu_gente", "fit_detalle", "random_onda", "selfie_buena"}: slot = "random_onda"
        ent = res.get("entorno", "surface")
        if ent not in {"underwater", "sunset", "surface"}: ent = "surface"
        return {"calidad": cal, "rot_deg": auto_rot, "rol": rol, "es_fiesta_o_selfie": es_social, "concepto": str(res.get("concepto", "general")).strip().lower(), "dump_slot": slot, "entorno": ent, "desc": str(res.get("desc", "")).strip()[:100]}
    except Exception:
        return {"calidad": 5, "rot_deg": 0, "rol": "dump", "es_fiesta_o_selfie": False, "concepto": "general", "dump_slot": "random_onda", "entorno": "auto", "desc": img_path.name}



def order_trending_dump(candidates: list, target_n: int = 8) -> list:
    """Formula exacta Dump 10/10: #1 Portada tu -> #2 Lugar estetico -> #3 Tu gente -> #4 Fit/Detalle -> #5 Random con onda -> #6 Selfie buena -> cierre estetico."""
    pool = sorted(candidates, key=lambda x: x["calidad"], reverse=True)
    selected, used = [], set()
    arc = ["portada_yo", "lugar_estetico", "tu_gente", "fit_detalle", "random_onda", "selfie_buena", "tu_gente", "lugar_estetico"]
    for want in arc:
        if len(selected) >= target_n: break
        min_q = 7 if want == "selfie_buena" else 4
        match = next((p for p in pool if p["name"] not in used and p.get("dump_slot") == want and p["calidad"] >= min_q), None)
        if match:
            selected.append(match); used.add(match["name"])
    for p in pool:
        if len(selected) >= target_n: break
        if p["name"] not in used:
            selected.append(p); used.add(p["name"])
    rank_map = {"portada_yo": 0, "lugar_estetico": 1, "tu_gente": 2, "fit_detalle": 3, "random_onda": 4, "selfie_buena": 5}
    selected.sort(key=lambda x: (rank_map.get(x.get("dump_slot", "random_onda"), 4), -x["calidad"]))
    return selected



def process_photo_project(pid: str, mode: str):
    work = DATA_DIR / "en_proceso" / pid
    shutil.move(str(DATA_DIR / "pendientes" / pid), str(work))
    meta = json.loads((work / "meta.json").read_text())
    tags = meta.get("tags", [])
    meta.update({"status": "en_proceso", "mode": mode, "started_at": time.time(), "eta_sec": None, "elapsed_sec": 0})
    save_meta(work, meta, 6, "Escaneando fotos y frozen frames nitidos en RAYCUE...")
    begin_project_run(pid)
    try:
        vids, imgs = collect_media(work, meta)
        out_dir = work / "outputs"
        src_dir = work / "sources"
        tmp_dir = work / "tmp_photos"
        out_dir.mkdir(exist_ok=True)
        src_dir.mkdir(exist_ok=True)
        tmp_dir.mkdir(exist_ok=True)

        max_imgs = 240
        scan_imgs = imgs if len(imgs) <= max_imgs else [imgs[int(i * (len(imgs) / max_imgs))] for i in range(max_imgs)]
        raw_pool = [{"kind": "foto", "src": p, "sharp": compute_sharpness(p)} for p in scan_imgs]

        max_vids = 20
        scan_vids = vids if len(vids) <= max_vids else [vids[int(i * (len(vids) / max_vids))] for i in range(max_vids)]
        for vi, v in enumerate(scan_vids):
            dur = get_dur(v)
            if dur < 1.5: continue
            best_fp, best_sh = None, 0.0
            for rt in [0.22, 0.38, 0.54, 0.70, 0.84]:
                ts = round(dur * rt, 2)
                cand_fp = tmp_dir / f"fr_{vi}_{int(rt*100)}.jpg"
                run_cmd(["ffmpeg", "-y", "-ss", str(ts), "-i", str(v), "-vframes", "1", "-q:v", "2", str(cand_fp)])
                if cand_fp.exists():
                    sh = compute_sharpness(cand_fp)
                    if sh > best_sh:
                        if best_fp: best_fp.unlink(missing_ok=True)
                        best_fp, best_sh = cand_fp, sh
                    else:
                        cand_fp.unlink(missing_ok=True)
            # Solo acepta frozen frames realmente nitidos
            if best_fp and best_sh >= 75.0:
                raw_pool.append({"kind": "frozen_frame", "src": best_fp, "sharp": best_sh})
            elif best_fp:
                best_fp.unlink(missing_ok=True)

        # __FIX_SCAN_V152_START__
        if not raw_pool:
            _f152 = []
            for _kn152, _kv152 in list(locals().items()):
                if _kn152.startswith('_') or _kn152 == 'raw_pool': continue
                if isinstance(_kv152, dict):
                    for _dk152 in ('source_folders', 'folders', 'folder_paths', 'paths', 'folder'):
                        _dv152 = _kv152.get(_dk152)
                        if isinstance(_dv152, (list, tuple, set)): _f152.extend([str(x) for x in _dv152 if x])
                        elif isinstance(_dv152, (str, Path)) and str(_dv152): _f152.append(str(_dv152))
                elif _kn152 in ('source_folders', 'folders', 'folder', 'folder_paths', 'src_folders', 'dirs'):
                    if isinstance(_kv152, (list, tuple, set)): _f152.extend([str(x) for x in _kv152 if x])
                    elif isinstance(_kv152, (str, Path)) and str(_kv152): _f152.append(str(_kv152))
            _found152 = _scan_media_files_v152(_f152, want_kind='photo', as_str=False)
            if _found152:
                _scan152 = _found152 if len(_found152) <= max_imgs else [_found152[int(i * (len(_found152) / max_imgs))] for i in range(max_imgs)]
                raw_pool = [{'kind': 'foto', 'src': _p152, 'sharp': compute_sharpness(_p152)} for _p152 in _scan152]
        raw_pool = [c if isinstance(c, dict) else {'kind': 'foto', 'src': Path(c), 'sharp': compute_sharpness(Path(c))} for c in raw_pool]
        # __FIX_SCAN_V152_END__
        if not raw_pool:
            raise RuntimeError("No se encontraron fotos ni frames utiles en la carpeta.")

        sharp_ok = [c for c in raw_pool if c["sharp"] >= 50.0]
        if len(sharp_ok) >= 6: raw_pool = sharp_ok
        raw_pool.sort(key=lambda c: c["sharp"], reverse=True)

        save_meta(work, meta, 20, f"Deduplicando rafagas de {len(raw_pool)} tomas...")
        unique_items = []
        for c in raw_pool:
            sig = image_signature(c["src"])
            if any(are_photos_too_similar(sig, u["sig"]) for u in unique_items):
                continue
            c["sig"] = sig
            unique_items.append(c)
            if len(unique_items) >= 34:
                break

        tot_u = max(1, len(unique_items))
        for i, item in enumerate(unique_items):
            pct = 24 + int(((i + 1) / tot_u) * 36)
            save_meta(work, meta, pct, f"Curando simetria, horizonte y arco ({i+1}/{tot_u})...")
            vmeta = score_photo_with_vision(item["src"], tags, unload=(i == tot_u - 1))
            item.update(vmeta)

        kept = [u for u in unique_items if u["rol"] != "descartar" and u["calidad"] >= 4]
        if len(kept) < 5:
            kept = sorted(unique_items, key=lambda x: (x["calidad"], x["sharp"]), reverse=True)[:16]

        force_4x5 = (mode != "sueltas")
        proc = []
        tot_k = max(1, len(kept))
        for i, item in enumerate(kept):
            n = f"{'frozen' if item['kind'] == 'frozen_frame' else 'foto'}_{i+1}.jpg"
            dst = out_dir / n
            # Guardar referencia persistente al original (copia solo si es frozen frame temporal)
            if item["kind"] == "frozen_frame":
                persisted_src = src_dir / f"src_{n}"
                shutil.copy2(str(item["src"]), str(persisted_src))
                final_src_path = str(DATA_DIR / "entregados" / pid / "sources" / f"src_{n}")
            else:
                persisted_src = item["src"]
                final_src_path = str(item["src"])

            pct = 62 + int(((i + 1) / tot_k) * 34)
            save_meta(work, meta, pct, f"Revelando editorial 4:5 ({i+1}/{tot_k})...")
            used_preset = render_photo_variant(
                persisted_src, dst,
                preset="auto",
                env=item.get("entorno", "auto"),
                rot_deg=item.get("rot_deg", 0),
                crop_x=0.5,
                is_frozen=(item["kind"] == "frozen_frame"),
                force_4x5=force_4x5,
            )
            proc.append({
                "name": n,
                "type": item["kind"],
                "src_path": final_src_path,
                "calidad": item["calidad"],
                "rol": item["rol"],
                "es_fiesta_o_selfie": item.get("es_fiesta_o_selfie", False),
                "concepto": item.get("concepto", "general"),
                "dump_slot": item.get("dump_slot", "social"),
                "rot_deg": item.get("rot_deg", 0),
                "crop_x": 0.5,
                "preset": used_preset,
                "intensity": 0.85,
                "desc": item.get("desc", ""),
                "url": f"/media/entregados/{pid}/outputs/{n}?t={int(time.time())}",
                "_sig": item["sig"],
            })

        shutil.rmtree(tmp_dir, ignore_errors=True)

        # Armado de Grid: Pareja conceptual simetrica (Izquierda + Derecha) + Dump Trending (7-8 fotos)
        grid = None
        if mode == "grid" and len(proc) >= 3:
            strict_concept = [p for p in proc if p["rol"] == "lateral" and not p.get("es_fiesta_o_selfie") and p["concepto"] not in {"fiesta", "retrato"}]
            if len(strict_concept) >= 2:
                lat_cands = sorted(strict_concept, key=lambda x: x["calidad"], reverse=True)
            else:
                non_party = [p for p in proc if not p.get("es_fiesta_o_selfie") and p["concepto"] != "fiesta"]
                lat_cands = sorted(non_party if len(non_party) >= 2 else proc, key=lambda x: x["calidad"], reverse=True)

            best_pair = (lat_cands[0], lat_cands[1])
            best_score = -999.0
            top_lat = lat_cands[:12]
            for a_i in range(len(top_lat)):
                for b_i in range(a_i + 1, len(top_lat)):
                    pa, pb = top_lat[a_i], top_lat[b_i]
                    same_concept = 5.5 if (pa["concepto"] == pb["concepto"] and pa["concepto"] != "general") else 0.0
                    sc = (pa["calidad"] + pb["calidad"]) * 0.6 + palette_similarity(pa["_sig"], pb["_sig"]) * 8.5 + same_concept
                    if sc > best_score:
                        best_score = sc
                        best_pair = (pa, pb)

            izq, der = best_pair
            used_names = {izq["name"], der["name"]}
            dump_cands = [p for p in proc if p["name"] not in used_names]
            dump = order_trending_dump(dump_cands, target_n=8)

            def strip_sig(d): return {k: v for k, v in d.items() if k != "_sig"}
            grid = {
                "izquierda": strip_sig(izq),
                "dump": [strip_sig(x) for x in dump],
                "derecha": strip_sig(der),
            }

        clean_proc = [{k: v for k, v in p.items() if k != "_sig"} for p in proc]
        meta.update({"outputs": clean_proc, "grid_plan": grid, "status": "entregados"})
        save_meta(work, meta, 100, f"Listo: {len(clean_proc)} fotos curadas en 4:5 (de {len(imgs)} encontradas).")
        shutil.move(str(work), str(DATA_DIR / "entregados" / pid))
    except ProjectCancelledError:
        finalize_cancelled_project(pid, work, meta)
    except Exception as e:
        if is_project_cancelled(pid):
            finalize_cancelled_project(pid, work, meta)
        else:
            try:
                save_meta(work, meta, meta.get("progress", 0), f"Error: {e}")
            except ProjectCancelledError:
                finalize_cancelled_project(pid, work, meta)
    finally:
        end_project_run(pid)

def clean_voiceover_audio(audio_path: Path, out_dir: Path) -> dict:
    cleaned = out_dir / f"clean_{int(time.time())}.mp3"
    run_cmd([
        "ffmpeg", "-y", "-i", str(audio_path),
        "-af", "highpass=f=85,lowpass=f=12000,afftdn=nf=-22,silenceremove=stop_periods=-1:stop_duration=0.45:stop_threshold=-38dB,loudnorm=I=-14:TP=-1.5:LRA=9",
        "-c:a", "libmp3lame", "-b:a", "192k", str(cleaned)
    ])
    transcript = ""
    wbin = find_whisper()
    if wbin and MODEL_PATH.exists() and cleaned.exists():
        wav = out_dir / f"tmp_{int(time.time())}.wav"
        run_cmd(["ffmpeg", "-y", "-i", str(cleaned), "-ar", "16000", "-ac", "1", str(wav)])
        if wav.exists():
            r = run_cmd([wbin, "-m", str(MODEL_PATH), "-l", "es", "-f", str(wav), "--no-timestamps"])
            transcript = (r.stdout or "").strip()
            wav.unlink(missing_ok=True)
    return {"cleaned_file": cleaned.name if cleaned.exists() else "", "transcript": transcript}


# __MORE_REELS_V1__
# __STEP35_RENDER_SMART_V1__
def _call_render_edl_smart(edl, out_mp4, asp, work_dir, allow_uw=False, letterbox=False):
    import inspect as _insp, os as _os
    for _xp in ("/opt/homebrew/bin", "/usr/local/bin"):
        if _os.path.isdir(_xp) and _xp not in _os.environ.get("PATH", ""):
            _os.environ["PATH"] = _xp + ":" + _os.environ.get("PATH", "")

    out_mp4 = Path(out_mp4)
    work_dir = Path(work_dir)
    tmp_extra = work_dir / f"tmp_extra_{out_mp4.stem}"
    tmp_extra.mkdir(parents=True, exist_ok=True)

    try:
        sig = _insp.signature(render_edl_to_mp4)
        kwargs = {}
        param_map = {
            "edl": edl, "cuts": edl, "clips": edl,
            "out_path": out_mp4, "out_mp4": out_mp4, "output_path": out_mp4, "dest": out_mp4, "out": out_mp4,
            "asp": asp, "aspect": asp,
            "work": work_dir, "work_dir": work_dir, "tmp_dir": tmp_extra,
            "allow_underwater": allow_uw, "allow_water": allow_uw, "letterbox": letterbox,
        }
        for pname, param in sig.parameters.items():
            if pname in param_map:
                kwargs[pname] = param_map[pname]
            elif param.default is _insp.Parameter.empty:
                low = pname.lower()
                if "edl" in low or "cut" in low: kwargs[pname] = edl
                elif "out" in low or "dest" in low or "mp4" in low: kwargs[pname] = out_mp4
                elif "asp" in low: kwargs[pname] = asp
                elif "tmp" in low or "work" in low or "dir" in low: kwargs[pname] = tmp_extra
                elif "water" in low or "uw" in low: kwargs[pname] = allow_uw
                elif "letter" in low: kwargs[pname] = letterbox
                elif "tag" in low: kwargs[pname] = []
                else: kwargs[pname] = None
        render_edl_to_mp4(**kwargs)
        if out_mp4.exists() and out_mp4.stat().st_size > 2500:
            shutil.rmtree(tmp_extra, ignore_errors=True)
            return out_mp4
    except Exception:
        pass

    segs = []
    enc = list(VIDEO_ENC_ARGS) if "VIDEO_ENC_ARGS" in globals() else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]
    for idx, cut in enumerate(edl):
        src_p = Path(cut.get("path", ""))
        if not src_p.exists():
            continue
        st = max(0.0, float(cut.get("start", 0.0) or 0.0))
        du = max(0.4, float(cut.get("duration", 2.0) or 2.0))
        ori = cut.get("orientacion", "ok")
        m_rot = int(cut.get("manual_rot", 0) or 0) % 360
        cx = float(cut.get("crop_x", 0.5) if cut.get("crop_x") is not None else 0.5)
        lbox = bool(cut.get("letterbox", letterbox))
        vf = build_video_vf(asp, ori, m_rot, cx, None, letterbox=lbox)
        seg_p = tmp_extra / f"s_{idx:03d}.mp4"
        cmd = [
            "ffmpeg", "-y", "-ss", f"{st:.2f}", "-t", f"{du:.2f}", "-i", str(src_p),
            "-vf", vf, "-r", "30", "-pix_fmt", "yuv420p", *enc,
            "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_p)
        ]
        run_cmd(cmd)
        if not (seg_p.exists() and seg_p.stat().st_size > 1500):
            cmd_na = [
                "ffmpeg", "-y", "-ss", f"{st:.2f}", "-t", f"{du:.2f}", "-i", str(src_p),
                "-f", "lavfi", "-t", f"{du:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                "-map", "0:v:0", "-map", "1:a:0", "-shortest",
                "-vf", vf, "-r", "30", "-pix_fmt", "yuv420p", *enc,
                "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_p)
            ]
            run_cmd(cmd_na)
        if seg_p.exists() and seg_p.stat().st_size > 1500:
            segs.append(seg_p)

    if segs:
        if len(segs) == 1:
            shutil.copy2(segs[0], out_mp4)
        else:
            lst = tmp_extra / "concat.txt"
            lst.write_text("\n".join(f"file '{str(p)}'" for p in segs) + "\n", encoding="utf-8")
            run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_mp4)])
            if not (out_mp4.exists() and out_mp4.stat().st_size > 2500):
                run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), *enc, "-c:a", "aac", "-ar", "44100", "-ac", "2", str(out_mp4)])
    shutil.rmtree(tmp_extra, ignore_errors=True)
    return out_mp4


# __STEP36_MORE_REELS_BULLETPROOF_V1__
def generate_more_reels(pid: str, count: int = 3, job_id: str = ""):
    import os as _os, traceback as _tb
    for _xp in ("/opt/homebrew/bin", "/usr/local/bin"):
        if _os.path.isdir(_xp) and _xp not in _os.environ.get("PATH", ""):
            _os.environ["PATH"] = _xp + ":" + _os.environ.get("PATH", "")

    count = max(1, min(8, int(count or 1)))
    parent_dir = DATA_DIR / "entregados" / pid
    if not parent_dir.exists():
        raise RuntimeError("Proyecto no encontrado en entregados.")
    if not job_id:
        job_id = f"{pid}__extra_{int(time.time()) % 100000}"
    work = DATA_DIR / "en_proceso" / job_id
    work.mkdir(parents=True, exist_ok=True)

    parent_meta_path = parent_dir / "meta.json"
    parent_meta = json.loads(parent_meta_path.read_text(encoding="utf-8"))
    existing_outputs = list(parent_meta.get("outputs") or [])
    tags = parent_meta.get("tags", [])

    job_meta_path = work / "meta.json"
    if job_meta_path.exists():
        job_meta = json.loads(job_meta_path.read_text(encoding="utf-8"))
    else:
        job_meta = dict(parent_meta)
        job_meta["id"] = job_id
        job_meta["parent_pid"] = pid
        job_meta["name"] = f"{parent_meta.get('name') or pid} (+{count} reels extra)"
    job_meta.update({
        "status": "en_proceso",
        "started_at": job_meta.get("started_at") or time.time(),
        "eta_sec": None,
        "elapsed_sec": 0,
    })
    save_meta(work, job_meta, 5, f"Generando {count} reels extra (tus {len(existing_outputs)} entregados siguen visibles)...")
    begin_project_run(job_id)

    added = 0
    try:
        vids, _ = collect_media(parent_dir, parent_meta)
        if not vids:
            _f = []
            for _dk in ("source_folders", "folders", "folder_paths", "paths", "folder"):
                _dv = parent_meta.get(_dk)
                if isinstance(_dv, (list, tuple, set)):
                    _f.extend([str(x) for x in _dv if x])
                elif isinstance(_dv, (str, Path)) and str(_dv):
                    _f.append(str(_dv))
            _found = _scan_media_files_v152(_f, want_kind="video", as_str=False)
            if _found:
                vids = _found

        cache_file = parent_dir / "clips_cache.json"
        cached_by_path = {}
        if cache_file.exists():
            try:
                for c in json.loads(cache_file.read_text(encoding="utf-8")):
                    if isinstance(c, dict) and c.get("path"):
                        cached_by_path[str(c["path"])] = c
            except Exception:
                pass

        for out_item in existing_outputs:
            for cut in (out_item.get("edl") or []):
                fp = str(cut.get("path") or "")
                if fp and fp not in cached_by_path and Path(fp).exists():
                    vinfo = get_video_info(Path(fp))
                    if vinfo.get("duration", 0) >= 1.0:
                        cached_by_path[fp] = {
                            "file": cut.get("file") or Path(fp).name,
                            "path": fp,
                            **vinfo,
                            "calidad": 7,
                            "tipo": cut.get("tipo") or "general",
                            "entorno": cut.get("entorno") or "surface",
                            "orientacion": cut.get("orientacion") or "ok",
                            "color_stats": cut.get("color_stats"),
                            "desc": cut.get("desc") or Path(fp).stem,
                            "es_social": False,
                            "es_epico": False,
                            "es_vlog_talking": False,
                            "has_voice": bool(cut.get("has_voice", False)),
                            "motion_score": 8.0,
                            "sharpness": 100.0,
                            "is_horizontal": bool(vinfo.get("is_horizontal", False)),
                            "creation_time": str(vinfo.get("creation_time") or ""),
                        }

        clips = []
        if vids:
            max_scan = 24
            sampled = vids if len(vids) <= max_scan else [vids[int(i * (len(vids) / max_scan))] for i in range(max_scan)]
            total_v = len(sampled)
            for i, v in enumerate(sampled):
                check_project_cancelled(job_id)
                sp_str = str(v)
                if sp_str in cached_by_path and Path(sp_str).exists():
                    clips.append(cached_by_path[sp_str])
                    continue
                pct = 10 + int((i / max(1, total_v)) * 28)
                save_meta(work, job_meta, pct, f"Indexando clip rápido {i+1}/{total_v}...")
                vinfo = get_video_info(v)
                if vinfo.get("duration", 0) < 1.0:
                    continue
                rec = {
                    "file": v.name,
                    "path": sp_str,
                    **vinfo,
                    "calidad": 6,
                    "tipo": "general",
                    "entorno": "underwater" if any(t in WATER_TAGS for t in (tags or [])) else "surface",
                    "orientacion": "ok",
                    "color_stats": None,
                    "desc": v.stem,
                    "es_social": False,
                    "es_epico": False,
                    "es_vlog_talking": False,
                    "has_voice": False,
                    "motion_score": 7.0,
                    "sharpness": 100.0,
                    "is_horizontal": bool(vinfo.get("is_horizontal", False)),
                    "creation_time": str(vinfo.get("creation_time") or ""),
                }
                clips.append(rec)
                cached_by_path[sp_str] = rec
        else:
            clips = [c for c in cached_by_path.values() if Path(c.get("path", "")).exists()]

        if not clips:
            raise RuntimeError("No se encontraron clips originales accesibles (verifica que el disco RAYCUE siga conectado).")

        try:
            cache_file.write_text(json.dumps(list(cached_by_path.values()), ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

        clips.sort(key=lambda c: (str(c.get("creation_time") or ""), str(c.get("file") or "")))

        used_global = {}
        for out_item in existing_outputs:
            for cut in (out_item.get("edl") or []):
                fp = cut.get("path") or cut.get("file") or ""
                if fp:
                    used_global[fp] = used_global.get(fp, 0) + 1

        h_cnt = sum(1 for c in clips if c.get("is_horizontal"))
        cine_asp = "16:9" if h_cnt >= (len(clips) - h_cnt) else "9:16"
        cine_lock = "horiz" if cine_asp == "16:9" else "vert"

        templates = [
            {"cat": "accion", "asp": "9:16", "lock": None, "estilo": "Acción Rápida (Extra)", "cuts": 8, "chrono": False, "vo_words": 0},
            {"cat": "nostalgia", "asp": "9:16", "lock": None, "estilo": "Full Nostalgia (Extra)", "cuts": 7, "chrono": True, "vo_words": 0},
            {"cat": "accion", "asp": "9:16", "lock": None, "estilo": "Contraste Dinámico (Extra)", "cuts": 8, "chrono": False, "vo_words": 0},
            {"cat": "cine", "asp": cine_asp, "lock": cine_lock, "estilo": f"Cinematográfico ({cine_asp} Extra)", "cuts": 5, "chrono": False, "vo_words": 45},
            {"cat": "vlog", "asp": "9:16", "lock": None, "estilo": "Widescreen Loop (Extra)", "cuts": 9, "chrono": True, "vo_words": 0, "letterbox": True},
            {"cat": "epico", "asp": "9:16", "lock": None, "estilo": "Momento Épico (Extra)", "cuts": 3, "chrono": False, "vo_words": 0},
            {"cat": "humor", "asp": "9:16", "lock": None, "estilo": "Humor Crudo (Extra)", "cuts": 3, "chrono": False, "vo_words": 0},
            {"cat": "vlog", "asp": "9:16", "lock": None, "estilo": "Mini Vlog Express (Extra)", "cuts": 9, "chrono": True, "vo_words": 90},
        ]

        ts_tag = int(time.time()) % 100000
        base_idx = len(existing_outputs) + 1
        specs = []
        for k in range(count):
            tpl = dict(templates[(len(existing_outputs) + k) % len(templates)])
            tpl["id"] = f"reel_extra_{base_idx + k}_{ts_tag}"
            tpl["estilo"] = f"{tpl['estilo']} #{base_idx + k}"
            specs.append(tpl)

        save_meta(work, job_meta, 45, f"Armando {count} historias nuevas...")
        planned_packs = []
        for si_sp, sp in enumerate(specs):
            want_n = min(sp["cuts"], len(clips))
            chosen = []
            try:
                chosen = pick_best_clips(clips, sp["cat"], want_n, used_global, chronological=sp["chrono"], orient_lock=sp["lock"])
            except Exception:
                chosen = []
            if not chosen:
                ordered = sorted(clips, key=lambda c: (used_global.get(c["path"], 0), (hash(c["path"]) + si_sp) % 97))
                chosen = ordered[:want_n]
                for c in chosen:
                    used_global[c["path"]] = used_global.get(c["path"], 0) + 1
            planned_packs.append((sp, chosen))

        ai_by_id = {}
        try:
            tags_str = tag_labels_text(tags)
            allow_water = any(t in WATER_TAGS for t in (tags or []))
            water_rule = "" if allow_water else "- PROHIBIDO mencionar mar, agua, olas, snorkel o profundidades.\n"
            brief = [{
                "id": sp["id"],
                "estilo": sp["estilo"],
                "requiere_voiceover_palabras": sp["vo_words"],
                "escenas_en_orden": [c.get("desc", "") for c in chosen[:8]],
            } for sp, chosen in planned_packs]
            prompt = (
                f"Eres guionista en espanol mexicano natural (humor seco/real, CERO cursileria).\n"
                f"Contexto: {tags_str}. {build_tag_tone_guide(tags)}\n{water_rule}"
                f"Crea 3 hooks cortos y 1 caption natural para cada reel en JSON: {json.dumps(brief, ensure_ascii=False)}\n"
                f"Responde SOLO JSON: {{\"reels\": [{{\"id\": \"...\", \"hooks\": [\"...\"], \"caption\": \"...\", \"voiceover\": \"...\"}}]}}"
            )
            res_ai = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=25)
            for r in (res_ai.get("reels") or []):
                if isinstance(r, dict) and r.get("id"):
                    ai_by_id[r["id"]] = r
        except Exception:
            pass

        work_out_dir = work / "outputs"
        work_out_dir.mkdir(exist_ok=True)
        parent_out_dir = parent_dir / "outputs"
        parent_out_dir.mkdir(exist_ok=True)
        allow_uw_proj = any(t in WATER_TAGS for t in (tags or []))

        for idx, (sp, chosen) in enumerate(planned_packs):
            check_project_cancelled(job_id)
            pct = 55 + int((idx / max(1, len(planned_packs))) * 40)
            save_meta(work, job_meta, pct, f"Renderizando reel extra {idx+1}/{len(planned_packs)}: {sp['estilo']}...")

            edl = []
            target_cut_dur = 1.6 if sp["cat"] == "accion" else (2.4 if sp["cat"] in ("nostalgia", "vlog") else 3.0)
            for ci, c in enumerate(chosen):
                cdur = float(c.get("duration", 4.0) or 4.0)
                seg_d = min(max(0.8, target_cut_dur), max(0.8, cdur - 0.15))
                max_st = max(0.0, cdur - seg_d - 0.05)
                st = round(min(max_st, (((idx + 1) * 0.29 + ci * 0.37) % 1.0) * max_st), 2) if max_st > 0.3 else 0.0
                edl.append({
                    "file": c.get("file", Path(c["path"]).name),
                    "path": c["path"],
                    "start": st,
                    "duration": round(seg_d, 2),
                    "entorno": c.get("entorno", "surface"),
                    "orientacion": c.get("orientacion", "ok"),
                    "manual_rot": 0,
                    "crop_x": 0.5,
                    "letterbox": bool(sp.get("letterbox", False)),
                    "color_stats": c.get("color_stats"),
                    "desc": c.get("desc", ""),
                    "tipo": c.get("tipo", "general"),
                })

            tmp_mp4 = work_out_dir / f"{sp['id']}.mp4"
            _call_render_edl_smart(edl, tmp_mp4, sp["asp"], work, allow_uw=allow_uw_proj, letterbox=bool(sp.get("letterbox", False)))
            if not (tmp_mp4.exists() and tmp_mp4.stat().st_size > 2500):
                raise RuntimeError(f"FFmpeg no generó {tmp_mp4.name}")

            final_mp4 = parent_out_dir / tmp_mp4.name
            shutil.move(str(tmp_mp4), str(final_mp4))

            ai_it = ai_by_id.get(sp["id"]) or {}
            raw_hooks = ai_it.get("hooks") or [sp["estilo"]]
            try:
                hooks = sanitize_hooks(raw_hooks, tags)
            except TypeError:
                hooks = sanitize_hooks(raw_hooks)
            except Exception:
                hooks = [str(h) for h in raw_hooks if h] or [sp["estilo"]]
            vo = (ai_it.get("voiceover") or "").strip() if sp.get("vo_words", 0) > 0 else ""
            if vo and is_bad_script(vo):
                vo = ""

            fresh_meta = json.loads(parent_meta_path.read_text(encoding="utf-8"))
            fresh_outs = list(fresh_meta.get("outputs") or [])
            new_rec = {
                "id": sp["id"],
                "file": final_mp4.name,
                "url": f"/media/entregados/{pid}/outputs/{final_mp4.name}",
                "estilo": sp["estilo"],
                "title": sp["estilo"],
                "cat": sp["cat"],
                "asp": sp["asp"],
                "aspect": sp["asp"],
                "duration": round(get_dur(final_mp4), 1),
                "hooks": hooks,
                "caption": (ai_it.get("caption") or "").strip(),
                "voiceover": vo,
                "edl": edl,
            }
            fresh_outs.append(new_rec)
            fresh_meta["outputs"] = fresh_outs
            fresh_meta["log"] = f"Listo: +{added + 1} reels extra agregados (total {len(fresh_outs)})."
            parent_meta_path.write_text(json.dumps(fresh_meta, indent=2, ensure_ascii=False), encoding="utf-8")
            added += 1

        save_meta(work, job_meta, 100, f"Listo: +{added} reels extra agregados a Entregados.")
    except Exception as e:
        try:
            (Path.home() / "ContentApp" / "more_reels_debug.log").write_text(_tb.format_exc(), encoding="utf-8")
            fresh_meta = json.loads(parent_meta_path.read_text(encoding="utf-8"))
            fresh_meta["log"] = f"Reels extra detenidos ({added} agregados): {e}"
            parent_meta_path.write_text(json.dumps(fresh_meta, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    finally:
        end_project_run(job_id)
        shutil.rmtree(work, ignore_errors=True)
