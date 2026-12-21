# -*- coding: utf-8 -*-
"""
ContentApp v1.6 — Motor de Templates (Bloque 3: Apple Vision + Cola múltiple)
- Detección de cortes y recorte automático de outro TikTok/CapCut ("tururún")
- Reconocimiento automático de canción con Shazam (o clip de audio ligero)
- Escaneo completo de textos con Apple Vision (~2 fps) + filtro inteligente rápido (texto puro)
- Cola FIFO para subir múltiples videos a la vez y bandeja "Listos para etiquetar y guardar"
- Renderizado de reels con textos animados y envío directo a Mesa de Edición
"""
import array
import asyncio
import difflib
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import cv2
except Exception:
    cv2 = None

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception:
    Image = ImageDraw = ImageFont = None

BASE_DIR = Path.home() / "ContentApp"

def _resolve_data_dir() -> Path:
    try:
        import mesa_engine
        if hasattr(mesa_engine, "DATA_DIR") and mesa_engine.DATA_DIR:
            return Path(mesa_engine.DATA_DIR)
    except Exception:
        pass
    for cand in (Path("/Volumes/RAYCUE/ContentApp_Data"), BASE_DIR / "data"):
        if cand.exists():
            return cand
    d = BASE_DIR / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d

DATA_DIR = _resolve_data_dir()
MESA_DIR = DATA_DIR / "mesa_edicion"
TPL_ROOT = DATA_DIR / "templates_db"
TPL_AUDIO_DIR = TPL_ROOT / "audio_clips"
TPL_GEN_DIR = TPL_ROOT / "generated"
TPL_DRAFT_DIR = TPL_ROOT / "drafts"
TPL_QUEUE_DIR = TPL_ROOT / "upload_queue"
CATALOG_FILE = TPL_ROOT / "catalog.json"
GEN_FILE = TPL_ROOT / "generated.json"
CLOUD_REPO_URL = "https://github.com/acunamusiccontact-bot/contentapp.git"
CLOUD_BRANCH = "templates-cloud"
CLOUD_RAW_BASE = "https://raw.githubusercontent.com/acunamusiccontact-bot/contentapp/templates-cloud"
CLOUD_CATALOG_FILE = TPL_ROOT / "cloud_catalog.json"
CLOUD_AUDIO_DIR = TPL_ROOT / "cloud_audio_clips"
CLOUD_META_FILE = TPL_ROOT / "cloud_sync_meta.json"
CLOUD_STAGE_DIR = BASE_DIR / ".github_templates_repo"
CLOUD_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
_CLOUD_SYNC_LOCK = threading.Lock()
_CLOUD_BG_RUNNING = False

for _d in (TPL_ROOT, TPL_AUDIO_DIR, TPL_GEN_DIR, TPL_DRAFT_DIR, TPL_QUEUE_DIR, MESA_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}
_GEN_CANCEL_EVENTS: Dict[str, threading.Event] = {}

_Q_LOCK = threading.Lock()
_Q_ITEMS: List[Dict[str, Any]] = []
_Q_PATHS: Dict[str, Tuple[Path, str]] = {}
_Q_WORKER_ALIVE = False

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".avi"}

DEFAULT_TAGS = [
    # Tipo de video / formato
    "humor", "accion", "momento-de", "pov", "storytelling", "recap",
    "mini-vlog", "day-in-the-life", "antes-y-despues", "transicion",
    "aesthetic", "cinematografico", "motivacional", "lifestyle",
    "hybrid-lifestyle", "tutorial", "trend", "meme", "hablado",
    # Ritmo / vibra
    "rapido", "medio", "lento", "al-ritmo", "epico", "nostalgico",
    "chill", "relax", "dramatico", "serio", "divertido", "inspirador",
    # Temas / escenarios
    "viaje", "playa", "mar", "snorkel", "buceo", "naturaleza",
    "montana", "urbano", "noche", "atardecer", "fiesta", "amigos",
    "pareja", "familia", "comida", "cafe", "deporte", "gym",
    "correr", "roadtrip", "trabajo", "musica", "vlog"
]

def _collect_project_tags() -> List[Dict[str, str]]:
    seen = set()
    out: List[Dict[str, str]] = []

    def _add(tag_id: str, label: str = ""):
        tid = re.sub(r"\s+", "-", str(tag_id or "").strip().lower())
        if not tid or tid in seen:
            return
        seen.add(tid)
        out.append({"id": tid, "label": str(label or tid).strip()})

    for mod_name in ("engine", "app"):
        try:
            mod = __import__(mod_name)
            for attr in ("TAGS", "PROJECT_TAGS", "AVAILABLE_TAGS", "VIDEO_TAGS", "TAG_OPTIONS"):
                val = getattr(mod, attr, None)
                if isinstance(val, dict):
                    for k, v in val.items():
                        lbl = v.get("label", k) if isinstance(v, dict) else str(v)
                        _add(k, lbl)
                elif isinstance(val, (list, tuple)):
                    for item in val:
                        if isinstance(item, dict):
                            _add(item.get("id") or item.get("value") or item.get("key") or item.get("name"), item.get("label") or item.get("name") or "")
                        elif isinstance(item, (list, tuple)) and len(item) >= 2:
                            _add(item[0], item[1])
                        elif isinstance(item, str):
                            _add(item, item)
        except Exception:
            pass

    for bucket in ("entregados", "en_proceso", "pendientes"):
        bdir = DATA_DIR / bucket
        if not bdir.exists():
            continue
        for pdir in bdir.iterdir():
            mp = pdir / "meta.json"
            if pdir.is_dir() and mp.exists():
                m = _load_json(mp, {})
                for t in (m.get("tags") or []):
                    _add(t, t)
    return out

def _ffmpeg_bin() -> str:
    for c in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "ffmpeg"):
        if shutil.which(c):
            return c
    return "ffmpeg"

def _ffprobe_bin() -> str:
    for c in ("/opt/homebrew/bin/ffprobe", "/usr/local/bin/ffprobe", "ffprobe"):
        if shutil.which(c):
            return c
    return "ffprobe"

def _get_apple_vision_bin() -> Optional[Path]:
    for cand in (
        Path(__file__).resolve().parent / "bin" / "ca_vision_ocr",
        BASE_DIR / "bin" / "ca_vision_ocr",
    ):
        if cand.exists() and os.access(str(cand), os.X_OK):
            return cand
    return None

def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default

def _save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)

def can_publish_cloud() -> bool:
    """Solo True en la Mac de taller con publicar_update.sh y staging GitHub configurado."""
    return (BASE_DIR / "publicar_update.sh").exists() and (BASE_DIR / ".github_publish_repo" / ".git").exists()

def list_cloud_templates() -> List[Dict[str, Any]]:
    data = _load_json(CLOUD_CATALOG_FILE, [])
    if not isinstance(data, list):
        return []
    out = []
    seen = set()
    for x in data:
        if not isinstance(x, dict) or not x.get("id"):
            continue
        tid = str(x["id"])
        if tid in seen:
            continue
        seen.add(tid)
        item = dict(x)
        item["source"] = "cloud"
        if item.get("has_audio"):
            item["audio_url"] = f"/api/templates/audio/{tid}"
        out.append(item)
    return out

def list_local_templates() -> List[Dict[str, Any]]:
    cloud_ids = {str(x.get("id")) for x in list_cloud_templates() if x.get("id")}
    data = _load_json(CATALOG_FILE, [])
    if not isinstance(data, list):
        return []
    out = []
    seen = set()
    for x in data:
        if not isinstance(x, dict) or not x.get("id"):
            continue
        tid = str(x["id"])
        if tid in seen or tid in cloud_ids:
            continue
        seen.add(tid)
        item = dict(x)
        item["source"] = "local"
        if item.get("has_audio"):
            item["audio_url"] = f"/api/templates/audio/{tid}"
        out.append(item)
    return out

def list_templates() -> List[Dict[str, Any]]:
    """Devuelve catálogo combinado (nube + locales) sin duplicados."""
    return list_cloud_templates() + list_local_templates()

def list_ready_drafts() -> List[Dict[str, Any]]:
    """Lista los borradores ya analizados en disco (orden FIFO: el primero listo aparece primero)."""
    out: List[Dict[str, Any]] = []
    if not TPL_DRAFT_DIR.exists():
        return out
    for jf in TPL_DRAFT_DIR.glob("*.json"):
        if jf.name.endswith(".tmp"):
            continue
        d = _load_json(jf, None)
        if isinstance(d, dict) and d.get("id"):
            tid = d["id"]
            mp3 = TPL_DRAFT_DIR / f"{tid}.mp3"
            d["has_audio"] = mp3.exists() and mp3.stat().st_size > 500
            d["audio_url"] = f"/api/templates/audio/{tid}?draft=1" if d["has_audio"] else ""
            out.append(d)
    out.sort(key=lambda x: float(x.get("created_at") or 0.0))
    return out

def list_generated() -> List[Dict[str, Any]]:
    data = _load_json(GEN_FILE, [])
    if not isinstance(data, list):
        return []
    return [g for g in data if Path(g.get("video_path", "")).exists()]

def _probe_video(path: Path) -> Dict[str, Any]:
    cmd = [
        _ffprobe_bin(), "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,duration:format=duration",
        "-of", "json", str(path)
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    info = {"width": 1080, "height": 1920, "duration": 10.0, "fps": 30.0}
    if r.returncode == 0 and r.stdout.strip():
        try:
            d = json.loads(r.stdout)
            st = (d.get("streams") or [{}])[0]
            fmt = d.get("format") or {}
            w = int(st.get("width") or 1080)
            h = int(st.get("height") or 1920)
            dur = float(fmt.get("duration") or st.get("duration") or 10.0)
            fps_s = str(st.get("r_frame_rate") or "30/1")
            if "/" in fps_s:
                a, b = fps_s.split("/", 1)
                fps = float(a) / max(1.0, float(b))
            else:
                fps = float(fps_s)
            info = {"width": w, "height": h, "duration": round(max(1.0, dur), 2), "fps": round(fps, 2)}
        except Exception:
            pass
    info["orientation"] = "horizontal" if info["width"] > info["height"] else "vertical"
    info["aspect"] = "16:9" if info["orientation"] == "horizontal" else "9:16"
    return info

# ============================================================================
# 1. DETECCIÓN DE SHAZAM
# ============================================================================
def _get_shazam_python() -> Optional[Path]:
    for cand in (
        TPL_ROOT / "shazam_python.txt",
        BASE_DIR / "data" / "templates_db" / "shazam_python.txt",
    ):
        if cand.exists():
            p = Path(cand.read_text(encoding="utf-8").strip())
            if p.exists():
                return p
    hp = BASE_DIR / ".shazam_venv" / "bin" / "python"
    if hp.exists():
        return hp
    return None

def _run_shazam_once(audio_file: Path) -> Dict[str, Any]:
    res = {"detected": False, "title": "", "artist": "", "start_sec": 0.0, "engine": "none"}
    try:
        from shazamio import Shazam
        async def _go():
            sh = Shazam()
            return await sh.recognize(str(audio_file))
        loop = asyncio.new_event_loop()
        try:
            out = loop.run_until_complete(asyncio.wait_for(_go(), timeout=20.0))
        finally:
            loop.close()
        if isinstance(out, dict) and out.get("track"):
            tr = out["track"]
            title = str(tr.get("title") or "").strip()
            artist = str(tr.get("subtitle") or "").strip()
            offset = 0.0
            matches = out.get("matches") or []
            if matches and isinstance(matches[0], dict):
                try:
                    offset = max(0.0, round(float(matches[0].get("offset") or 0.0), 1))
                except Exception:
                    offset = 0.0
            if title:
                return {"detected": True, "title": title, "artist": artist, "start_sec": offset, "engine": "shazamio"}
        return res
    except ImportError:
        pass
    except Exception:
        return res

    sh_py = _get_shazam_python()
    if not sh_py:
        return res
    helper_lines = [
        "import asyncio, json, sys",
        "from shazamio import Shazam",
        "async def main():",
        "    sh = Shazam()",
        "    out = await sh.recognize(sys.argv[1])",
        "    tr = (out or {}).get('track') or {}",
        "    matches = (out or {}).get('matches') or []",
        "    off = 0.0",
        "    if matches and isinstance(matches[0], dict):",
        "        try: off = float(matches[0].get('offset') or 0.0)",
        "        except Exception: off = 0.0",
        "    print(json.dumps({'title': tr.get('title',''), 'artist': tr.get('subtitle',''), 'offset': off}))",
        "asyncio.run(main())",
    ]
    helper = "\n".join(helper_lines)
    try:
        r = subprocess.run([str(sh_py), "-c", helper, str(audio_file)], capture_output=True, text=True, timeout=25)
        if r.returncode == 0 and (r.stdout or "").strip():
            last_line = r.stdout.strip().splitlines()[-1]
            d = json.loads(last_line)
            title = str(d.get("title") or "").strip()
            artist = str(d.get("artist") or "").strip()
            offset = max(0.0, round(float(d.get("offset") or 0.0), 1))
            if title:
                return {"detected": True, "title": title, "artist": artist, "start_sec": offset, "engine": "shazamio_sub"}
    except Exception:
        pass
    return res

def _recognize_song_shazam(audio_path: Path) -> Dict[str, Any]:
    r0 = _run_shazam_once(audio_path)
    if r0.get("detected"):
        return r0

    tmp_snip = Path(tempfile.gettempdir()) / f"shz_snip_{int(time.time())}_{os.getpid()}.mp3"
    try:
        ff = _ffmpeg_bin()
        rc = subprocess.run([
            ff, "-y", "-hide_banner", "-loglevel", "error",
            "-ss", "2", "-t", "10", "-i", str(audio_path),
            "-ac", "2", "-ar", "44100", "-b:a", "128k", str(tmp_snip)
        ], capture_output=True, text=True, timeout=25)
        if rc.returncode == 0 and tmp_snip.exists() and tmp_snip.stat().st_size > 2000:
            r1 = _run_shazam_once(tmp_snip)
            if r1.get("detected"):
                r1["start_sec"] = max(0.0, round(float(r1.get("start_sec") or 0.0) - 2.0, 1))
                return r1
    except Exception:
        pass
    finally:
        try:
            if tmp_snip.exists():
                tmp_snip.unlink()
        except Exception:
            pass
    return r0

# ============================================================================
# 2. RECORTE AUTOMÁTICO DE OUTRO TIKTOK / CAPCUT ("TURURÚN")
# ============================================================================
def _audio_rms_windows(media_path: Path, win_sec: float = 0.05) -> Tuple[List[float], float]:
    sr = 8000
    cmd = [
        _ffmpeg_bin(), "-hide_banner", "-loglevel", "error",
        "-i", str(media_path), "-vn", "-ac", "1", "-ar", str(sr),
        "-f", "s16le", "-"
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=30)
        if r.returncode != 0 or not r.stdout:
            return [], 0.0
        samples = array.array("h")
        samples.frombytes(r.stdout[: len(r.stdout) - (len(r.stdout) % 2)])
        step = max(1, int(sr * win_sec))
        rms_list: List[float] = []
        for i in range(0, len(samples), step):
            chunk = samples[i : i + step]
            if not chunk:
                continue
            s2 = 0.0
            for v in chunk:
                s2 += v * v
            rms_list.append(math.sqrt(s2 / len(chunk)))
        return rms_list, len(samples) / float(sr)
    except Exception:
        return [], 0.0

def _detect_tiktok_outro(video_path: Path, duration: float, raw_cuts: List[float]) -> Tuple[float, bool, str]:
    if duration < 4.5:
        return duration, False, ""

    t_vis: Optional[float] = None
    vis_reason = ""
    if cv2 is not None:
        try:
            cap = cv2.VideoCapture(str(video_path))
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or duration * fps)
            body_lumas = []
            for frac in (0.18, 0.28, 0.38, 0.48, 0.58, 0.68):
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(total_frames * frac))
                ok, fr = cap.read()
                if ok and fr is not None:
                    gray = cv2.cvtColor(cv2.resize(fr, (160, 90)), cv2.COLOR_BGR2GRAY)
                    body_lumas.append(float(gray.mean()))
            body_luma = sorted(body_lumas)[len(body_lumas) // 2] if body_lumas else 90.0

            tail_start = max(2.0, duration - min(5.8, duration * 0.45))
            cap.set(cv2.CAP_PROP_POS_MSEC, tail_start * 1000.0)
            step_frames = max(1, int(round(fps * 0.16)))
            tail_stats = []
            idx = 0
            while True:
                ok, fr = cap.read()
                if not ok or fr is None:
                    break
                if idx % step_frames == 0:
                    t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                    small = cv2.resize(fr, (160, 90))
                    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                    mean_l = float(gray.mean())
                    dark_ratio = float((gray < 42).sum()) / float(gray.size)
                    is_dark_card = (
                        (mean_l < 38.0 and dark_ratio >= 0.72 and (body_luma - mean_l >= 16.0 or mean_l < 24.0))
                        or (mean_l < 14.0 and dark_ratio >= 0.88)
                    )
                    tail_stats.append((t, is_dark_card, mean_l, dark_ratio))
                idx += 1
            cap.release()

            if tail_stats and tail_stats[-1][1]:
                cand_i = None
                for i in range(len(tail_stats)):
                    rem = tail_stats[i:]
                    if not tail_stats[i][1]:
                        continue
                    dark_frac = sum(1 for x in rem if x[1]) / float(len(rem))
                    span = duration - tail_stats[i][0]
                    if dark_frac >= 0.72 and 0.45 <= span <= 5.5:
                        cand_i = i
                        break
                if cand_i is not None:
                    t_vis = round(tail_stats[cand_i][0], 2)
                    vis_reason = "Pantalla final TikTok/CapCut detectada"
        except Exception:
            pass

    t_aud: Optional[float] = None
    win = 0.05
    rms_list, _ = _audio_rms_windows(video_path, win_sec=win)
    if len(rms_list) >= 40:
        b_start = int(len(rms_list) * 0.15)
        b_end = max(b_start + 5, int(len(rms_list) * 0.70))
        body_sorted = sorted(rms_list[b_start:b_end])
        body_rms = body_sorted[len(body_sorted) // 2] if body_sorted else 1000.0
        dip_thresh = max(140.0, body_rms * 0.14)

        search_from = max(b_start, int((duration - 5.2) / win))
        search_to = min(len(rms_list) - 8, int((duration - 0.45) / win))
        run_start = None
        for idx in range(search_from, search_to):
            if rms_list[idx] < dip_thresh:
                if run_start is None:
                    run_start = idx
            else:
                if run_start is not None and (idx - run_start) >= 2:
                    t_dip = run_start * win
                    tail_after = rms_list[idx:]
                    if tail_after and max(tail_after) > max(300.0, body_rms * 0.25):
                        span = duration - t_dip
                        if 0.45 <= span <= 3.9:
                            t_aud = round(t_dip, 2)
                run_start = None

    min_allowed = max(2.0, duration * 0.45)
    trim_end = duration
    reason = ""

    if t_vis is not None:
        if t_aud is not None and abs(t_aud - t_vis) <= 0.9:
            trim_end = min(t_vis, t_aud) - 0.04
        else:
            trim_end = t_vis - 0.06
        reason = vis_reason
    elif t_aud is not None:
        has_near_cut = any(abs(c - t_aud) <= 0.75 for c in raw_cuts)
        if has_near_cut:
            trim_end = t_aud - 0.04
            reason = "Corte de audio + cambio de escena final (outro eliminado)"
        elif duration >= 8.0 and (duration - t_aud) >= 1.2:
            tail_snip = Path(tempfile.gettempdir()) / f"tpl_tail_{int(time.time())}_{os.getpid()}.mp3"
            body_snip = Path(tempfile.gettempdir()) / f"tpl_body_{int(time.time())}_{os.getpid()}.mp3"
            try:
                ff = _ffmpeg_bin()
                subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{max(0.5, t_aud - 8.0):.2f}", "-t", "6.5", "-i", str(video_path), "-vn", "-ac", "2", "-ar", "44100", "-b:a", "96k", str(body_snip)], capture_output=True, timeout=20)
                subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t_aud:.2f}", "-i", str(video_path), "-vn", "-ac", "2", "-ar", "44100", "-b:a", "96k", str(tail_snip)], capture_output=True, timeout=20)
                if body_snip.exists() and tail_snip.exists() and tail_snip.stat().st_size > 1500:
                    rb = _run_shazam_once(body_snip)
                    rt = _run_shazam_once(tail_snip)
                    if rb.get("detected") and not rt.get("detected"):
                        trim_end = t_aud - 0.04
                        reason = "Canción terminó antes del audio final (outro recortado)"
            except Exception:
                pass
            finally:
                for p in (tail_snip, body_snip):
                    try:
                        if p.exists(): p.unlink()
                    except Exception:
                        pass

    trim_end = round(max(min_allowed, min(duration, trim_end)), 2)
    if (duration - trim_end) < 0.35:
        return duration, False, ""
    return trim_end, True, reason

def _detect_scene_cuts_raw(video_path: Path, duration: float) -> List[float]:
    timestamps: List[float] = []
    try:
        cmd = [
            _ffmpeg_bin(), "-hide_banner", "-i", str(video_path),
            "-vf", "select='gt(scene,0.27)',showinfo",
            "-f", "null", "-"
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        for m in re.finditer(r"pts_time:(\d+(?:\.\d+)?)", r.stderr or ""):
            t = float(m.group(1))
            if 0.35 < t < duration - 0.35:
                if not timestamps or (t - timestamps[-1]) >= 0.35:
                    timestamps.append(round(t, 2))
    except Exception:
        pass

    if len(timestamps) < 2 and cv2 is not None:
        try:
            cap = cv2.VideoCapture(str(video_path))
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            step = max(1, int(round(fps / 6.0)))
            prev_hist = None
            idx = 0
            cv_ts = []
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                if idx % step == 0:
                    small = cv2.resize(frame, (160, 90))
                    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
                    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
                    cv2.normalize(hist, hist)
                    if prev_hist is not None:
                        corr = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL)
                        t = idx / fps
                        if corr < 0.72 and 0.35 < t < duration - 0.35:
                            if not cv_ts or (t - cv_ts[-1]) >= 0.4:
                                cv_ts.append(round(t, 2))
                    prev_hist = hist
                idx += 1
            cap.release()
            if len(cv_ts) > len(timestamps):
                timestamps = cv_ts
        except Exception:
            pass
    return timestamps

def _build_cuts_from_timestamps(timestamps: List[float], effective_dur: float) -> List[Dict[str, Any]]:
    clean = [t for t in timestamps if 0.35 < t < effective_dur - 0.35]
    if not clean:
        seg = 1.8 if effective_dur >= 6.0 else max(1.0, effective_dur / 3.0)
        t = seg
        while t < effective_dur - 0.4:
            clean.append(round(t, 2))
            t += seg
    if len(clean) > 23:
        clean = clean[:23]
    points = [0.0] + clean + [round(effective_dur, 2)]
    cuts = []
    for i in range(len(points) - 1):
        st = round(points[i], 2)
        en = round(points[i + 1], 2)
        du = round(max(0.35, en - st), 2)
        cuts.append({"index": i + 1, "start": st, "end": en, "duration": du})
    return cuts

def _extract_audio_mp3(video_path: Path, out_mp3: Path, max_dur: Optional[float] = None) -> bool:
    cmd = [_ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", "-i", str(video_path)]
    if max_dur and max_dur > 0.5:
        fade_st = max(0.0, max_dur - 0.06)
        cmd += ["-t", f"{max_dur:.2f}", "-af", f"afade=t=out:st={fade_st:.2f}:d=0.06"]
    cmd += ["-vn", "-ac", "2", "-ar", "44100", "-b:a", "96k", str(out_mp3)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return r.returncode == 0 and out_mp3.exists() and out_mp3.stat().st_size > 1000

# ============================================================================
# 3. ESCANEO COMPLETO CON APPLE VISION + FILTRO INTELIGENTE DE TEXTO PURO
# ============================================================================
def _get_ollama_text_config() -> Tuple[Optional[str], Optional[str], str]:
    urls = []
    try:
        from system_env import get_ollama_base_url
        u = get_ollama_base_url()
        if u:
            urls.append(u.rstrip("/"))
    except Exception:
        pass
    if "http://127.0.0.1:11434" not in urls:
        urls.append("http://127.0.0.1:11434")

    preferred = os.environ.get("CONTENTAPP_PLAN_MODEL") or "qwen2.5:7b"
    try:
        import engine
        if getattr(engine, "PLAN_MODEL", None):
            preferred = str(engine.PLAN_MODEL)
    except Exception:
        pass

    for url in urls:
        try:
            req = urllib.request.Request(f"{url}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    names = [str(m.get("name") or "") for m in (data.get("models") or []) if m.get("name")]
                    if preferred in names:
                        return url, preferred, "ok"
                    # Preferir modelo rápido de texto puro (no VL)
                    for nm in names:
                        low = nm.lower()
                        if not any(k in low for k in ("vl", "llava", "vision", "minicpm-v")) and any(k in low for k in ("qwen", "llama", "mistral", "gemma", "phi")):
                            return url, nm, "ok"
                    if names:
                        return url, names[0], "ok"
                    return url, None, "no_model"
        except Exception:
            continue
    return None, None, "ollama_offline"

def _norm_text_cmp(s: str) -> str:
    return re.sub(r"[^a-z0-9áéíóúñü]+", " ", str(s or "").lower()).strip()

def _is_watermark_text(s: str, x: float = 0.5, y: float = 0.5, w: float = 0.2, h: float = 0.04) -> bool:
    raw = str(s or "").strip()
    low = raw.lower()
    if not low or len(low) <= 1:
        return True
    # Quitar ruido puro sin letras ni números
    if not re.search(r"[a-zA-Z0-9áéíóúÁÉÍÓÚñÑ]", raw):
        return True
    bad_phrases = (
        "tiktok", "tik tok", "capcut", "cap cut", "instagram",
        "sonido original", "original sound", "made with capcut",
        "hecho con capcut", "reel elaborado con", "search ·", "buscar ·"
    )
    if any(p in low for p in bad_phrases):
        return True
    bad_exact = {
        "reels", "shorts", "spotify", "fyp", "para ti", "foryou",
        "follow", "seguir", "live", "shop", "tienda", "share", "compartir",
        "like", "comment", "save", "guardar", "reply", "responder"
    }
    if low in bad_exact:
        return True
    if raw.startswith("@") or re.fullmatch(r"@[a-z0-9_.\-]{2,}", low):
        return True
    # Handles pegados a esquinas típicas de marca de agua TikTok/Reels
    in_corner = (x < 0.30 and y < 0.15) or (x > 0.70 and y > 0.76) or (x < 0.30 and y > 0.83)
    if in_corner and " " not in raw and re.fullmatch(r"[a-z0-9_.\-]{3,30}", low):
        return True
    # Logos de esquina diminutos
    if in_corner and h < 0.028 and w < 0.22 and len(raw.split()) <= 2:
        if any(c in raw for c in ("_", ".", "@")):
            return True
    return False

def _merge_multiline_detections(dets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Une líneas apiladas verticalmente en el mismo cuadro (ej. 'Hybrid' + 'lifestyle')."""
    if len(dets) <= 1:
        return dets
    ordered = sorted(dets, key=lambda d: (d["y"], d["x"]))
    groups: List[List[Dict[str, Any]]] = []
    for d in ordered:
        merged = False
        for g in reversed(groups):
            last = g[-1]
            dx = abs(d["x"] - last["x"])
            d_top = d["top"]
            l_bot = last["top"] + last["h"]
            gap = d_top - l_bot
            max_h = max(d["h"], last["h"], 0.01)
            min_h = max(0.005, min(d["h"], last["h"]))
            h_ratio = max_h / min_h
            # Cerca en vertical, alineadas horizontalmente y tamaño parecido
            if -0.02 <= gap <= max_h * 1.15 and dx <= 0.18 and h_ratio <= 1.85:
                g.append(d)
                merged = True
                break
        if not merged:
            groups.append([d])

    out: List[Dict[str, Any]] = []
    for g in groups:
        if len(g) == 1:
            out.append(g[0])
            continue
        left = min(x["left"] for x in g)
        top = min(x["top"] for x in g)
        right = max(x["left"] + x["w"] for x in g)
        bot = max(x["top"] + x["h"] for x in g)
        w = max(0.01, right - left)
        h = max(0.01, bot - top)
        avg_line_h = sum(x["h"] for x in g) / float(len(g))
        avg_conf = sum(x["conf"] for x in g) / float(len(g))
        text = " ".join(x["text"] for x in g)
        text = re.sub(r"\s+", " ", text).strip()
        out.append({
            "text": text,
            "x": round(left + w / 2.0, 4),
            "y": round(top + h / 2.0, 4),
            "w": round(w, 4),
            "h": round(avg_line_h, 4),
            "box_h": round(h, 4),
            "left": round(left, 4),
            "top": round(top, 4),
            "conf": round(avg_conf, 4),
        })
    return out

def _sample_text_color_and_box(frame_path: Path, det: Dict[str, Any]) -> Tuple[str, bool]:
    """Muestrea color real del texto y si trae cajita de fondo usando PIL."""
    if Image is None or not frame_path.exists():
        return "#FFFFFF", False
    try:
        img = Image.open(frame_path).convert("RGB")
        W, H = img.size
        left = int(max(0, det["left"] * W))
        top = int(max(0, det["top"] * H))
        right = int(min(W, (det["left"] + det["w"]) * W))
        bh = float(det.get("box_h") or det["h"])
        bottom = int(min(H, (det["top"] + bh) * H))
        if right - left < 6 or bottom - top < 6:
            return "#FFFFFF", False

        crop = img.crop((left, top, right, bottom)).resize((min(72, right - left), min(28, bottom - top)))
        cw, ch = crop.size
        pixels = list(crop.getdata())
        lumas = [0.299 * r + 0.587 * g + 0.114 * b for (r, g, b) in pixels]

        # Estimar color de fondo usando el borde interior del cuadro
        border = []
        for y in range(ch):
            for x in range(cw):
                if x <= 1 or x >= cw - 2 or y <= 1 or y >= ch - 2:
                    border.append(pixels[y * cw + x])
        if not border:
            return "#FFFFFF", False

        b_lumas = sorted(0.299 * r + 0.587 * g + 0.114 * b for (r, g, b) in border)
        bg_med = b_lumas[len(b_lumas) // 2]
        b_mean = sum(b_lumas) / float(len(b_lumas))
        b_var = sum((v - b_mean) ** 2 for v in b_lumas) / float(len(b_lumas))
        b_std = math.sqrt(b_var)

        # Hay cajita si el borde inmediato es muy uniforme (baja desviación) y contrasta con el exterior cercano
        has_box = False
        pad = 12
        if b_std < 18.0 and (left > pad or right < W - pad) and (top > pad or bottom < H - pad):
            o_l = max(0, left - pad)
            o_t = max(0, top - pad)
            o_r = min(W, right + pad)
            o_b = min(H, bottom + pad)
            outer_samples = []
            for ox in range(o_l, o_r, max(1, (o_r - o_l) // 12)):
                if top >= pad: outer_samples.append(img.getpixel((ox, max(0, top - 6))))
                if bottom + pad <= H: outer_samples.append(img.getpixel((ox, min(H - 1, bottom + 6))))
            if outer_samples:
                o_lumas = sorted(0.299 * r + 0.587 * g + 0.114 * b for (r, g, b) in outer_samples)
                o_med = o_lumas[len(o_lumas) // 2]
                if abs(bg_med - o_med) > 48.0:
                    has_box = True

        # Foreground = 18% de píxeles que más se separan de la luminancia del fondo
        ranked = sorted(zip(pixels, lumas), key=lambda z: abs(z[1] - bg_med), reverse=True)
        top_n = max(6, len(ranked) // 6)
        fg_px = [p for (p, _) in ranked[:top_n]]
        rr = int(round(sum(p[0] for p in fg_px) / float(len(fg_px))))
        gg = int(round(sum(p[1] for p in fg_px) / float(len(fg_px))))
        bb = int(round(sum(p[2] for p in fg_px) / float(len(fg_px))))
        # Normalizar blanco/negro casi puros para que luzca nítido
        fg_l = 0.299 * rr + 0.587 * gg + 0.114 * bb
        if fg_l > 218 and max(rr, gg, bb) - min(rr, gg, bb) < 28:
            return "#FFFFFF", has_box
        if fg_l < 38 and max(rr, gg, bb) - min(rr, gg, bb) < 28:
            return "#111111", has_box
        return f"#{rr:02X}{gg:02X}{bb:02X}", has_box
    except Exception:
        return "#FFFFFF", False

def _classify_texts_with_ollama(candidates: List[Dict[str, Any]]) -> Tuple[List[int], Dict[int, str], int, str]:
    """
    Filtra texto de fondo (letreros físicos, cafeterías, anuncios), fusiona fragmentos rotos
    y corrige errores obvios de OCR en español e inglés (bilingüe).
    """
    if not candidates:
        return [], {}, 0, "none"
    url, model, st = _get_ollama_text_config()
    if st != "ok" or not url or not model:
        return [c["cid"] for c in candidates], {}, 0, "apple_vision_only"

    summary = [
        {
            "id": c["cid"],
            "text": c["text"],
            "start": c["start"],
            "end": c["end"],
            "y_pos": "arriba" if c["y"] < 0.30 else ("abajo" if c["y"] > 0.72 else "centro"),
            "size_pct": round(c["avg_h"] * 100.0, 1),
            "frames": c["frames_seen"],
            "moved": c["moved"],
        }
        for c in candidates
    ]

    prompt = (
        "Eres un editor bilingüe (español e inglés) revisando textos leídos por OCR en un Reel/TikTok.\n"
        "Haz 3 cosas:\n"
        "1) KEEP: textos puestos por el creador encima del video (títulos, frases, hooks, POV, subtítulos en español o inglés).\n"
        "2) DROP: letreros físicos del fondo (cafeterías, billboards, tiendas, ropa, placas), marcas de agua (TikTok, CapCut, @usuario), "
        "o fragmentos parciales/rotos de otra frase que ya aparece completa en otro id en los mismos segundos (ej. si id 2 es solo un pedazo cortado de id 1, pon id 2 en drop).\n"
        "3) FIX: si un texto en KEEP tiene errores obvios de lectura OCR en español o inglés (letras pegadas como 'nadieva a' -> 'nadie va a', "
        "acentos faltantes o basura al inicio/final por una fuente rara), devuélvelo corregido en 'fix' respetando su idioma original (NO traduzcas). Si ya está bien, no lo pongas en 'fix'.\n"
        "Responde SOLO JSON válido con este formato exacto:\n"
        '{"keep":[1],"drop":[2],"fix":{"1":"Texto limpio"}}\n\n'
        f"Textos:\n{json.dumps(summary, ensure_ascii=False)}"
    )

    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "keep_alive": "5m",
        "options": {"temperature": 0.05, "num_predict": 320},
    }).encode("utf-8")

    try:
        req = urllib.request.Request(
            f"{url}/api/chat",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=24) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
            txt = str(((raw.get("message") or {}).get("content")) or "").strip()
        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt.strip(), flags=re.I)
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return [c["cid"] for c in candidates], {}, 0, f"apple_vision+{model}"
        obj = json.loads(m.group(0))
        valid_ids = {c["cid"] for c in candidates}
        keep_ids = [int(i) for i in (obj.get("keep") or []) if str(i).isdigit() and int(i) in valid_ids]
        drop_ids = [int(i) for i in (obj.get("drop") or []) if str(i).isdigit() and int(i) in valid_ids]
        fixes: Dict[int, str] = {}
        raw_fix = obj.get("fix") or {}
        if isinstance(raw_fix, dict):
            for k, v in raw_fix.items():
                if str(k).isdigit() and int(k) in valid_ids and isinstance(v, str) and v.strip():
                    fixes[int(k)] = re.sub(r"\s+", " ", v).strip()
        seen = set(keep_ids) | set(drop_ids)
        for c in candidates:
            if c["cid"] not in seen:
                keep_ids.append(c["cid"])
        return keep_ids, fixes, len(set(drop_ids)), f"apple_vision+{model}"
    except Exception:
        return [c["cid"] for c in candidates], {}, 0, "apple_vision_only"


def _extract_editorial_texts(
    video_path: Path,
    effective_dur: float,
    cuts: List[Dict[str, Any]],
    progress_cb=None
) -> Tuple[List[Dict[str, Any]], str, Dict[str, int]]:
    vision_bin = _get_apple_vision_bin()
    stats = {"frames_scanned": 0, "dropped_watermarks": 0, "dropped_background": 0}
    if not vision_bin:
        return [], "apple_vision_missing", stats

    # Escanear TODO el video a ~2 fps (máximo ~56 fotogramas para videos largos)
    if effective_dur <= 22.0:
        fps = 2.0
    else:
        fps = max(0.85, min(2.0, 56.0 / max(1.0, effective_dur)))

    tmp_dir = Path(tempfile.mkdtemp(prefix="tpl_av_"))
    try:
        if progress_cb:
            progress_cb(56, "👁️ Escaneando todo el video cuadro por cuadro...")
        ff = _ffmpeg_bin()
        rc = subprocess.run([
            ff, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(video_path), "-t", f"{effective_dur:.2f}",
            "-vf", f"fps={fps:.3f},scale='min(960,iw)':-2", "-q:v", "3",
            str(tmp_dir / "f_%04d.jpg")
        ], capture_output=True, text=True, timeout=60)
        if rc.returncode != 0:
            return [], "ffmpeg_frames_error", stats

        frame_files = sorted(tmp_dir.glob("f_*.jpg"))
        stats["frames_scanned"] = len(frame_files)
        if not frame_files:
            return [], "apple_vision_empty", stats

        if progress_cb:
            progress_cb(68, f"👁️ Leyendo textos con Apple Vision ({len(frame_files)} cuadros)...")
        rv = subprocess.run([str(vision_bin), str(tmp_dir)], capture_output=True, text=True, timeout=60)
        if rv.returncode != 0 or not (rv.stdout or "").strip():
            return [], "apple_vision_error", stats

        raw_frames = json.loads(rv.stdout.strip().splitlines()[-1])
        frame_map = {p.name: p for p in frame_files}
        all_dets: List[Dict[str, Any]] = []

        for fi, fobj in enumerate(raw_frames):
            t_sec = round(min(effective_dur, fi / fps), 2)
            fname = str(fobj.get("file") or "")
            raw_list = fobj.get("texts") or []

            clean_frame_dets = []
            for d in raw_list:
                txt = str(d.get("text") or "").strip()
                x = float(d.get("x", 0.5))
                y = float(d.get("y", 0.5))
                w = float(d.get("w", 0.2))
                h = float(d.get("h", 0.04))
                if _is_watermark_text(txt, x=x, y=y, w=w, h=h):
                    stats["dropped_watermarks"] += 1
                    continue
                if h < 0.015:
                    stats["dropped_background"] += 1
                    continue
                clean_frame_dets.append({
                    "text": txt,
                    "x": x, "y": y, "w": w, "h": h,
                    "left": float(d.get("left", max(0.0, x - w / 2.0))),
                    "top": float(d.get("top", max(0.0, y - h / 2.0))),
                    "conf": float(d.get("conf", 0.9)),
                })

            merged_frame = _merge_multiline_detections(clean_frame_dets)
            for md in merged_frame:
                md["t"] = t_sec
                md["norm"] = _norm_text_cmp(md["text"])
                md["frame_file"] = fname
                all_dets.append(md)

        # Agrupar temporalmente los mismos textos across frames
        max_gap = max(1.05, 2.3 / fps)
        groups: List[Dict[str, Any]] = []
        for d in sorted(all_dets, key=lambda z: (z["t"], z["y"])):
            if not d["norm"]:
                continue
            matched = None
            for g in reversed(groups):
                if (d["t"] - g["last_t"]) > max_gap:
                    continue
                sim = difflib.SequenceMatcher(None, g["norm"], d["norm"]).ratio()
                if sim >= 0.74:
                    matched = g
                    break
            if matched:
                matched["last_t"] = d["t"]
                matched["samples"].append(d)
                # Quedarse con la lectura más limpia / alta confianza
                if (d["conf"], len(d["text"])) > (matched["best"]["conf"], len(matched["best"]["text"])):
                    matched["best"] = d
                    matched["text"] = d["text"]
                    matched["norm"] = d["norm"]
            else:
                groups.append({
                    "text": d["text"],
                    "norm": d["norm"],
                    "first_t": d["t"],
                    "last_t": d["t"],
                    "best": d,
                    "samples": [d],
                })

        # Construir candidatos con color, caja, tiempos y movimiento
        candidates: List[Dict[str, Any]] = []
        cid = 1
        for g in groups:
            s_list = g["samples"]
            frames_seen = len(set(s["t"] for s in s_list))
            avg_conf = sum(s["conf"] for s in s_list) / float(len(s_list))
            # Evitar basura de 1 solo frame de baja confianza
            if frames_seen == 1 and (avg_conf < 0.72 or len(g["norm"]) < 3):
                stats["dropped_background"] += 1
                continue
            # Evitar duplicados exactos en tiempos solapados
            s0, s1 = s_list[0], s_list[-1]
            best = g["best"]
            avg_h = sum(s["h"] for s in s_list) / float(len(s_list))
            dx = s1["x"] - s0["x"]
            dy = s1["y"] - s0["y"]
            moved = math.hypot(dx, dy) >= 0.06

            start_s = 0.0 if g["first_t"] <= 0.45 else round(max(0.0, g["first_t"] - 0.25 / fps), 2)
            end_s = round(effective_dur, 2) if g["last_t"] >= effective_dur - 0.55 else round(min(effective_dur, g["last_t"] + 0.65 / fps), 2)
            if end_s - start_s < 0.5:
                end_s = round(min(effective_dur, start_s + 0.8), 2)

            fp = frame_map.get(best.get("frame_file", ""))
            color, has_box = _sample_text_color_and_box(fp, best) if fp else ("#FFFFFF", False)

            if moved:
                if abs(dy) >= abs(dx):
                    fx = "slide_up" if dy < 0 else "slide_down"
                else:
                    fx = "slide_left" if dx < 0 else "slide_right"
            else:
                fx = "pop" if (end_s - start_s) <= 1.3 else "fade"

            mesa_size = int(max(55, min(145, round((avg_h / 0.048) * 96))))
            is_upper = best["text"].isupper() and len(best["text"]) >= 3
            font_family = "Helvetica Neue"
            style = "clean"
            if is_upper and avg_h >= 0.055:
                style = "impact"
                font_family = "Impact"

            candidates.append({
                "cid": cid,
                "id": f"tpl_txt_{cid}",
                "text": g["text"],
                "style": style,
                "font_hint": "condensed" if style == "impact" else "sans_clean",
                "font_family": font_family,
                "color": color,
                "box": has_box,
                "x": round(s0["x"], 3),
                "y": round(s0["y"], 3),
                "x_end": round(s1["x"], 3) if moved else round(s0["x"], 3),
                "y_end": round(s1["y"], 3) if moved else round(s0["y"], 3),
                "moved": moved,
                "size": mesa_size,
                "start": start_s,
                "end": end_s,
                "fx": fx,
                "avg_h": avg_h,
                "frames_seen": frames_seen,
                "avg_conf": round(avg_conf, 3),
            })
            cid += 1

        # Deduplicar fragmentos residuales y extender duración del texto completo cuando aparece animado
        deduped: List[Dict[str, Any]] = []
        for c in sorted(candidates, key=lambda z: (-len(z["text"]), z["start"])):
            merged_into = None
            cn = _norm_text_cmp(c["text"])
            c_words = set(cn.split())
            for k in deduped:
                kn = _norm_text_cmp(k["text"])
                k_words = set(kn.split())
                overlap = min(c["end"], k["end"]) - max(c["start"], k["start"])
                near_time = overlap > -0.45
                near_pos = abs(c["y"] - k["y"]) <= 0.14
                word_overlap = (len(c_words & k_words) / float(max(1, len(c_words)))) if c_words else 0.0
                if near_time and near_pos and cn and kn and (
                    cn in kn
                    or difflib.SequenceMatcher(None, cn, kn).ratio() >= 0.72
                    or (word_overlap >= 0.65 and len(cn) <= len(kn))
                ):
                    merged_into = k
                    break
            if merged_into is not None:
                merged_into["start"] = round(min(merged_into["start"], c["start"]), 2)
                merged_into["end"] = round(max(merged_into["end"], c["end"]), 2)
            else:
                deduped.append(c)

        deduped.sort(key=lambda z: (z["start"], z["y"], z["x"]))
        for i, c in enumerate(deduped):
            c["cid"] = i + 1

        if progress_cb:
            progress_cb(86, f"🧠 Limpiando textos ES/EN y filtrando fondo ({len(deduped)} detectados)...")

        keep_ids, fixes, dropped_bg, engine_name = _classify_texts_with_ollama(deduped)
        stats["dropped_background"] += dropped_bg
        keep_set = set(keep_ids)

        final_overlays: List[Dict[str, Any]] = []
        for c in deduped:
            if c["cid"] not in keep_set:
                continue
            ov = {k: v for k, v in c.items() if k not in ("cid", "avg_h", "frames_seen", "avg_conf")}
            if c["cid"] in fixes:
                ov["text"] = fixes[c["cid"]]
            ov["id"] = f"tpl_txt_{len(final_overlays) + 1}"
            final_overlays.append(ov)

        return final_overlays, engine_name, stats
    except Exception:
        return [], "apple_vision_error", stats
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

# ============================================================================
# 4. ANÁLISIS COMPLETO + COLA MÚLTIPLE FIFO + BANDEJA DE BORRADORES
# ============================================================================

def _detect_video_color_profile(video_path: Path, effective_dur: float) -> Dict[str, Any]:
    """Analiza paleta, brillo, contraste y temperatura del video de referencia y elige preset de Mesa."""
    default = {"color_preset": "none", "color_strength": 50, "color_label": "Natural (sin filtro fuerte)"}
    if cv2 is None:
        return default
    try:
        cap = cv2.VideoCapture(str(video_path))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        lumas, contrasts, sats, warms, blues = [], [], [], [], []
        for frac in (0.15, 0.30, 0.50, 0.70, 0.85):
            t_ms = max(100.0, effective_dur * frac * 1000.0)
            cap.set(cv2.CAP_PROP_POS_MSEC, t_ms)
            ok, fr = cap.read()
            if not ok or fr is None:
                continue
            sm = cv2.resize(fr, (160, 90))
            b_ch, g_ch, r_ch = cv2.split(sm)
            r_m, g_m, b_m = float(r_ch.mean()), float(g_ch.mean()), float(b_ch.mean())
            gray = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)
            lumas.append(float(gray.mean()))
            contrasts.append(float(gray.std()))
            sats.append(float(hsv[:, :, 1].mean()))
            warms.append(r_m - b_m)
            blues.append(b_m - (r_m + g_m) * 0.5)
        cap.release()
        if not lumas:
            return default

        luma = sum(lumas) / len(lumas)
        contrast = sum(contrasts) / len(contrasts)
        sat = sum(sats) / len(sats)
        warm = sum(warms) / len(warms)
        blue = sum(blues) / len(blues)

        if luma < 86 and (contrast > 44 or sat < 92):
            return {"color_preset": "moody_dark", "color_strength": 55, "color_label": "🖤 Moody Cine (oscuro / serio)"}
        if warm > 18 and luma >= 85:
            return {"color_preset": "golden_mood", "color_strength": 50, "color_label": "🌅 Golden Ámbar (cálido)"}
        if blue > 18 and sat > 75:
            return {"color_preset": "ocean_blue_nat", "color_strength": 50, "color_label": "🐬 Ocean Blue (tonos fríos / agua)"}
        if contrast > 56 or (warm > 7 and sat < 105):
            return {"color_preset": "kodak_35mm", "color_strength": 48, "color_label": "🎞️ Kodak 35mm (fílmico)"}
        return default
    except Exception:
        return default

def _ffmpeg_color_filter_for_preset(preset: str) -> str:
    p = str(preset or "").strip().lower()
    if p == "moody_dark":
        return "eq=contrast=1.12:brightness=-0.05:saturation=0.84"
    if p == "golden_mood":
        return "eq=contrast=1.06:saturation=1.10,colorbalance=rs=0.06:gs=0.02:bs=-0.06"
    if p == "kodak_35mm":
        return "eq=contrast=1.10:saturation=0.95,colorbalance=rs=0.03:gs=0.01:bs=-0.03"
    if p in ("ocean_blue_nat", "deep_reef", "underwater_auto"):
        return "eq=contrast=1.07:saturation=1.08,colorbalance=rs=-0.03:gs=0.01:bs=0.05"
    return ""

def analyze_reference_video(tmp_video_path: Path, original_filename: str = "", progress_cb=None) -> Dict[str, Any]:
    draft_id = f"tpl_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    draft_audio = TPL_DRAFT_DIR / f"{draft_id}.mp3"
    try:
        if progress_cb: progress_cb(10, "✂️ Detectando cortes y ritmo del video...")
        meta = _probe_video(tmp_video_path)
        orig_dur = meta["duration"]

        raw_cuts = _detect_scene_cuts_raw(tmp_video_path, orig_dur)
        if progress_cb: progress_cb(24, "✂️ Revisando si trae final de TikTok/CapCut...")
        effective_dur, outro_trimmed, outro_reason = _detect_tiktok_outro(tmp_video_path, orig_dur, raw_cuts)

        cuts = _build_cuts_from_timestamps(raw_cuts, effective_dur)
        if progress_cb: progress_cb(40, "🎵 Extrayendo audio e identificando canción...")
        has_audio = _extract_audio_mp3(tmp_video_path, draft_audio, max_dur=effective_dur if outro_trimmed else None)
        song = _recognize_song_shazam(draft_audio) if has_audio else {"detected": False, "title": "", "artist": "", "start_sec": 0.0, "engine": "none"}

        text_overlays, text_engine, text_stats = _extract_editorial_texts(tmp_video_path, effective_dur, cuts, progress_cb=progress_cb)

        avg_cut = round(sum(c["duration"] for c in cuts) / max(1, len(cuts)), 2)
        if avg_cut <= 1.2:
            pace = "rapido"
        elif avg_cut <= 2.6:
            pace = "medio"
        else:
            pace = "lento"

        auto_tags = [meta["orientation"], pace]
        if not song["detected"]:
            auto_tags.append("audio-original")

        stem = Path(original_filename or "Template").stem
        clean_name = re.sub(r"[_\-]+", " ", stem).strip()[:50] or "Nuevo Template"
        if song["detected"] and song["title"]:
            clean_name = f"{song['title']} ({len(cuts)} cortes)"[:60]

        draft = {
            "id": draft_id,
            "filename": str(original_filename or "Template.mp4"),
            "name": clean_name,
            "orientation": meta["orientation"],
            "aspect": meta["aspect"],
            "width": meta["width"],
            "height": meta["height"],
            "duration": round(effective_dur, 2),
            "orig_duration": round(orig_dur, 2),
            "outro_trimmed": outro_trimmed,
            "outro_trimmed_sec": round(max(0.0, orig_dur - effective_dur), 2),
            "outro_reason": outro_reason,
            "cuts": cuts,
            "clips_count": len(cuts),
            "avg_cut_sec": avg_cut,
            "pace": pace,
            "has_audio": has_audio,
            "audio_type": "song" if song["detected"] else "clip",
            "song_title": song["title"],
            "song_artist": song["artist"],
            "song_start_sec": song["start_sec"],
            "shazam_detected": song["detected"],
            "text_overlays": text_overlays,
            "text_engine": text_engine,
            "text_stats": text_stats,
            "tags": auto_tags,
            "audio_url": f"/api/templates/audio/{draft_id}?draft=1" if has_audio else "",
            "created_at": time.time(),
        }
        _save_json(TPL_DRAFT_DIR / f"{draft_id}.json", draft)
        if progress_cb: progress_cb(100, "✅ Listo para etiquetar y guardar.")
        return draft
    finally:
        try:
            if tmp_video_path.exists():
                tmp_video_path.unlink()
        except Exception:
            pass

def _queue_worker_loop() -> None:
    global _Q_WORKER_ALIVE
    while True:
        job_id = None
        job_path = None
        job_name = ""
        with _Q_LOCK:
            for item in _Q_ITEMS:
                if item.get("status") == "pending":
                    job_id = item["id"]
                    item["status"] = "running"
                    item["progress"] = 6
                    item["message"] = "Iniciando análisis..."
                    job_path, job_name = _Q_PATHS.get(job_id, (None, item.get("filename", "Template.mp4")))
                    break
            if job_id is None:
                _Q_WORKER_ALIVE = False
                return

        def _cb(pct: int, msg: str, _jid=job_id):
            with _Q_LOCK:
                for it in _Q_ITEMS:
                    if it["id"] == _jid:
                        it["progress"] = max(5, min(100, int(pct)))
                        it["message"] = msg
                        break

        try:
            if not job_path or not job_path.exists():
                raise FileNotFoundError("Archivo temporal de video no encontrado.")
            draft = analyze_reference_video(job_path, original_filename=job_name, progress_cb=_cb)
            with _Q_LOCK:
                _Q_PATHS.pop(job_id, None)
                # Mover automáticamente a la bandeja de listos (quitar de pendientes/en proceso)
                _Q_ITEMS[:] = [it for it in _Q_ITEMS if it["id"] != job_id]
        except Exception as e:
            with _Q_LOCK:
                _Q_PATHS.pop(job_id, None)
                for it in _Q_ITEMS:
                    if it["id"] == job_id:
                        it["status"] = "error"
                        it["error"] = str(e)
                        it["message"] = f"Error: {e}"
                        break

def start_analyze_job(tmp_video_path: Path, original_filename: str = "") -> Dict[str, Any]:
    global _Q_WORKER_ALIVE
    job_id = f"an_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    safe_suffix = Path(original_filename or "ref.mp4").suffix or ".mp4"
    queued_path = TPL_QUEUE_DIR / f"{job_id}{safe_suffix}"
    shutil.move(str(tmp_video_path), str(queued_path))

    job = {
        "id": job_id,
        "filename": str(original_filename or "Template.mp4"),
        "status": "pending",
        "progress": 0,
        "message": "En cola esperando turno...",
        "error": "",
        "created_at": time.time(),
    }
    with _Q_LOCK:
        _Q_ITEMS.append(job)
        _Q_PATHS[job_id] = (queued_path, job["filename"])
        if not _Q_WORKER_ALIVE:
            _Q_WORKER_ALIVE = True
            threading.Thread(target=_queue_worker_loop, daemon=True).start()
    return dict(job)

def get_analyze_job(job_id: str) -> Optional[Dict[str, Any]]:
    with _Q_LOCK:
        for it in _Q_ITEMS:
            if it["id"] == job_id:
                return dict(it)
    return None

def list_queue_jobs() -> List[Dict[str, Any]]:
    with _Q_LOCK:
        return [dict(it) for it in _Q_ITEMS]

def dismiss_queue_job(job_id: str) -> bool:
    with _Q_LOCK:
        before = len(_Q_ITEMS)
        _Q_ITEMS[:] = [it for it in _Q_ITEMS if not (it["id"] == job_id and it.get("status") == "error")]
        return len(_Q_ITEMS) < before

def discard_draft(tid: str) -> bool:
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", tid or "")
    if not safe_id:
        return False
    removed = False
    for p in (TPL_DRAFT_DIR / f"{safe_id}.json", TPL_DRAFT_DIR / f"{safe_id}.mp3"):
        if p.exists():
            try:
                p.unlink()
                removed = True
            except Exception:
                pass
    return removed

def save_template_from_draft(payload: Dict[str, Any]) -> Dict[str, Any]:
    tid = str(payload.get("id") or "").strip()
    if not tid:
        raise ValueError("Falta el ID del borrador de template.")
    draft_json = TPL_DRAFT_DIR / f"{tid}.json"
    if not draft_json.exists():
        raise FileNotFoundError("El borrador ya no existe; vuelve a subir el video de referencia.")
    draft = _load_json(draft_json, {})

    name = str(payload.get("name") or draft.get("name") or "Template").strip()[:80]
    tags_raw = payload.get("tags") or draft.get("tags") or []
    tags = []
    for t in tags_raw:
        s = re.sub(r"\s+", "-", str(t).strip().lower())
        if s and s not in tags:
            tags.append(s)

    song_title = str(payload.get("song_title") if payload.get("song_title") is not None else draft.get("song_title", "")).strip()
    song_artist = str(payload.get("song_artist") if payload.get("song_artist") is not None else draft.get("song_artist", "")).strip()
    try:
        song_start = max(0.0, round(float(payload.get("song_start_sec", draft.get("song_start_sec", 0.0))), 1))
    except Exception:
        song_start = 0.0

    ov_in = payload.get("text_overlays")
    final_overlays = ov_in if isinstance(ov_in, list) else (draft.get("text_overlays") or [])

    draft_mp3 = TPL_DRAFT_DIR / f"{tid}.mp3"
    final_mp3 = TPL_AUDIO_DIR / f"{tid}.mp3"
    has_audio = False
    if draft_mp3.exists():
        shutil.move(str(draft_mp3), str(final_mp3))
        has_audio = True
    elif final_mp3.exists():
        has_audio = True

    try:
        draft_json.unlink()
    except Exception:
        pass

    tpl = dict(draft)
    tpl.update({
        "name": name,
        "tags": tags,
        "song_title": song_title,
        "song_artist": song_artist,
        "song_start_sec": song_start,
        "audio_type": "song" if song_title else "clip",
        "text_overlays": final_overlays,
        "has_audio": has_audio,
        "audio_url": f"/api/templates/audio/{tid}" if has_audio else "",
        "saved_at": time.time(),
    })

    tpl["source"] = "local"
    with _LOCK:
        cat = _load_json(CATALOG_FILE, [])
        if not isinstance(cat, list):
            cat = []
        cat = [x for x in cat if isinstance(x, dict) and x.get("id") != tid]
        cat.insert(0, tpl)
        _save_json(CATALOG_FILE, cat)
    return tpl

def trim_template_tail(tid: str, seconds: float = 1.0) -> Dict[str, Any]:
    sec = max(0.3, min(6.0, float(seconds or 1.0)))
    with _LOCK:
        cat = list_templates()
        tpl = next((x for x in cat if x.get("id") == tid), None)
        if not tpl:
            raise FileNotFoundError("Template no encontrado.")
        cur_dur = float(tpl.get("duration") or 5.0)
        new_dur = round(max(2.0, cur_dur - sec), 2)
        mp3 = TPL_AUDIO_DIR / f"{tid}.mp3"
        if mp3.exists():
            tmp_mp3 = mp3.with_suffix(".trim.mp3")
            fade_st = max(0.0, new_dur - 0.06)
            rc = subprocess.run([
                _ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(mp3), "-t", f"{new_dur:.2f}",
                "-af", f"afade=t=out:st={fade_st:.2f}:d=0.06",
                "-c:a", "libmp3lame", "-b:a", "96k", str(tmp_mp3)
            ], capture_output=True, text=True, timeout=30)
            if rc.returncode == 0 and tmp_mp3.exists():
                tmp_mp3.replace(mp3)

        cuts = tpl.get("cuts") or []
        kept_ts = [float(c["end"]) for c in cuts[:-1] if float(c["end"]) < new_dur - 0.35]
        new_cuts = _build_cuts_from_timestamps(kept_ts, new_dur)
        tpl["duration"] = new_dur
        tpl["cuts"] = new_cuts
        tpl["clips_count"] = len(new_cuts)
        tpl["outro_trimmed"] = True
        tpl["outro_trimmed_sec"] = round(float(tpl.get("outro_trimmed_sec") or 0.0) + (cur_dur - new_dur), 2)
        for ov in (tpl.get("text_overlays") or []):
            if float(ov.get("end", new_dur)) > new_dur:
                ov["end"] = new_dur
        tpl["text_overlays"] = [ov for ov in (tpl.get("text_overlays") or []) if float(ov.get("start", 0)) < new_dur - 0.2]
        _save_json(CATALOG_FILE, cat)
        return tpl

def delete_template(tid: str) -> bool:
    with _LOCK:
        cat = _load_json(CATALOG_FILE, [])
        if not isinstance(cat, list):
            cat = []
        new_cat = [x for x in cat if isinstance(x, dict) and x.get("id") != tid]
        _save_json(CATALOG_FILE, new_cat)
    for p in (TPL_AUDIO_DIR / f"{tid}.mp3", TPL_DRAFT_DIR / f"{tid}.mp3", TPL_DRAFT_DIR / f"{tid}.json"):
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass
    return len(new_cat) < len(cat)

def get_audio_path(tid: str, is_draft: bool = False) -> Optional[Path]:
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", tid or "")
    if not safe_id:
        return None
    if is_draft:
        p = TPL_DRAFT_DIR / f"{safe_id}.mp3"
        if p.exists():
            return p
    for cand in (TPL_AUDIO_DIR / f"{safe_id}.mp3", CLOUD_AUDIO_DIR / f"{safe_id}.mp3"):
        if cand.exists() and cand.stat().st_size > 500:
            return cand
    p2 = TPL_DRAFT_DIR / f"{safe_id}.mp3"
    if p2.exists() and p2.stat().st_size > 500:
        return p2

    # Descarga al vuelo si es un template publicado en la nube
    cloud_tpl = next((c for c in list_cloud_templates() if c.get("id") == safe_id), None)
    if cloud_tpl and cloud_tpl.get("has_audio"):
        dst = CLOUD_AUDIO_DIR / f"{safe_id}.mp3"
        tmp = dst.with_suffix(".dl.mp3")
        url = f"{CLOUD_RAW_BASE}/audio_clips/{safe_id}.mp3"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ContentApp/1.6"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status == 200:
                    data = resp.read()
                    if len(data) > 500:
                        tmp.write_bytes(data)
                        tmp.replace(dst)
                        return dst
        except Exception:
            try:
                if tmp.exists(): tmp.unlink()
            except Exception:
                pass
    return None

def collect_delivered_clips() -> Tuple[int, List[Dict[str, Any]]]:
    ent_dir = DATA_DIR / "entregados"
    if not ent_dir.exists():
        return 0, []

    delivered_projects = 0
    clips: List[Dict[str, Any]] = []
    by_path: Dict[str, Dict[str, Any]] = {}

    def _upsert_clip(rec: Dict[str, Any]):
        p_str = str(rec.get("path") or "")
        if not p_str:
            return
        cp = Path(p_str)
        if not (cp.exists() and cp.is_file() and cp.suffix.lower() in VIDEO_EXTS):
            return
        cur = by_path.get(p_str)
        if cur is None:
            item = {
                "path": p_str,
                "project_id": rec.get("project_id") or "",
                "project_name": rec.get("project_name") or "",
                "duration": float(rec.get("duration") or rec.get("duration_total") or 0.0),
                "entorno": str(rec.get("entorno") or "surface").strip().lower(),
                "orientacion": str(rec.get("orientacion") or "ok").strip(),
                "color_stats": rec.get("color_stats"),
                "best_ts": rec.get("best_ts"),
                "allow_underwater": bool(rec.get("allow_underwater", False)),
            }
            by_path[p_str] = item
            clips.append(item)
        else:
            # Enriquecer si faltaban datos de color/entorno
            if cur.get("entorno") != "underwater" and str(rec.get("entorno") or "").lower() == "underwater":
                cur["entorno"] = "underwater"
            if (not cur.get("orientacion") or cur.get("orientacion") == "ok") and rec.get("orientacion"):
                cur["orientacion"] = str(rec.get("orientacion"))
            if not cur.get("color_stats") and rec.get("color_stats"):
                cur["color_stats"] = rec.get("color_stats")
            if cur.get("best_ts") is None and rec.get("best_ts") is not None:
                cur["best_ts"] = rec.get("best_ts")
            if rec.get("allow_underwater"):
                cur["allow_underwater"] = True
            if float(cur.get("duration") or 0.0) <= 0.1 and float(rec.get("duration") or rec.get("duration_total") or 0.0) > 0.1:
                cur["duration"] = float(rec.get("duration") or rec.get("duration_total") or 0.0)

    # A) Usar el catálogo real de clips de mesa_engine (ya trae entorno, orientacion, best_ts y allow_underwater)
    try:
        import mesa_engine
        if hasattr(mesa_engine, "list_delivered_video_projects"):
            projs = mesa_engine.list_delivered_video_projects() or []
            delivered_projects = len(projs)
            get_clips_fn = getattr(mesa_engine, "get_delivered_project_clips", None) or getattr(mesa_engine, "list_delivered_clips", None)
            if get_clips_fn:
                for pr in projs:
                    pid = pr.get("id")
                    if not pid:
                        continue
                    try:
                        res = get_clips_fn(pid)
                    except Exception:
                        continue
                    if isinstance(res, dict):
                        cl_list = res.get("clips") or []
                        allow_uw = bool(res.get("allow_underwater", False))
                    elif isinstance(res, list):
                        cl_list = res
                        allow_uw = False
                    else:
                        cl_list = []
                        allow_uw = False
                    for cl in cl_list:
                        if not isinstance(cl, dict):
                            continue
                        _upsert_clip({
                            "path": cl.get("path"),
                            "project_id": pid,
                            "project_name": pr.get("name") or pid,
                            "duration": cl.get("duration_total") or cl.get("duration") or 0.0,
                            "entorno": cl.get("entorno") or "surface",
                            "orientacion": cl.get("orientacion") or "ok",
                            "color_stats": cl.get("color_stats"),
                            "best_ts": cl.get("best_ts"),
                            "allow_underwater": allow_uw or (str(cl.get("entorno") or "").lower() == "underwater"),
                        })
    except Exception:
        pass

    # B) Enriquecer desde los outputs[*].edl de meta.json y escanear carpetas fuente de respaldo
    water_kw = {"mar", "playa", "snorkel", "buceo", "oceano", "océano", "agua", "underwater", "arrecife", "cenote", "alberca"}
    real_proj_count = 0
    for pdir in sorted(ent_dir.iterdir()):
        if not pdir.is_dir():
            continue
        mp = pdir / "meta.json"
        if not mp.exists():
            continue
        meta = _load_json(mp, {})
        if meta.get("kind") != "video":
            continue
        real_proj_count += 1
        proj_tags = {str(t).strip().lower() for t in (meta.get("tags") or [])}
        proj_allow_uw = bool(proj_tags & water_kw)

        # Extraer clips ya analizados en los reels entregados del proyecto
        for out_item in (meta.get("outputs") or []):
            for cut in (out_item.get("edl") or []):
                if not isinstance(cut, dict) or not cut.get("path"):
                    continue
                _upsert_clip({
                    "path": cut.get("path"),
                    "project_id": pdir.name,
                    "project_name": meta.get("name") or pdir.name,
                    "duration": cut.get("duration_total") or 0.0,
                    "entorno": cut.get("entorno") or "surface",
                    "orientacion": cut.get("orientacion") or "ok",
                    "color_stats": cut.get("color_stats"),
                    "allow_underwater": proj_allow_uw or (str(cut.get("entorno") or "").lower() == "underwater"),
                })

        cand_dirs = []
        if (pdir / "sources").exists():
            cand_dirs.append(pdir / "sources")
        for sf in (meta.get("source_folders") or []):
            sp = Path(str(sf))
            if sp.exists() and sp.is_dir():
                cand_dirs.append(sp)
        for cd in cand_dirs:
            for f in cd.rglob("*"):
                if f.is_file() and f.suffix.lower() in VIDEO_EXTS and not f.name.startswith("."):
                    _upsert_clip({
                        "path": str(f),
                        "project_id": pdir.name,
                        "project_name": meta.get("name") or pdir.name,
                        "duration": 0.0,
                        "entorno": "surface",
                        "orientacion": "ok",
                        "allow_underwater": proj_allow_uw,
                    })

    return max(delivered_projects, real_proj_count), clips

# ============================================================================
# 5. RENDERIZADO DE TEXTOS ANIMADOS Y REELS
# ============================================================================
def _hex_to_rgb(hx: str) -> Tuple[int, int, int]:
    h = str(hx or "#FFFFFF").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return 255, 255, 255

def _find_font_path(family_hint: str) -> Optional[str]:
    try:
        import mesa_engine
        if hasattr(mesa_engine, "resolve_system_font_path"):
            fp = mesa_engine.resolve_system_font_path(family_hint)
            if fp and Path(fp).exists():
                return str(fp)
    except Exception:
        pass
    low = str(family_hint or "").lower()
    if "georgia" in low or "serif" in low:
        cands = ["/System/Library/Fonts/Supplemental/Georgia Bold.ttf", "/System/Library/Fonts/Supplemental/Georgia.ttf", "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf"]
    elif "snell" in low or "hand" in low or "script" in low:
        cands = ["/System/Library/Fonts/Supplemental/SnellRoundhand.ttc", "/System/Library/Fonts/Supplemental/Brush Script.ttf"]
    elif "courier" in low or "typewriter" in low or "mono" in low:
        cands = ["/System/Library/Fonts/Supplemental/Courier New Bold.ttf", "/System/Library/Fonts/Menlo.ttc"]
    elif "impact" in low or "condensed" in low:
        cands = ["/System/Library/Fonts/Supplemental/Impact.ttf", "/System/Library/Fonts/HelveticaNeue.ttc"]
    else:
        cands = ["/System/Library/Fonts/HelveticaNeue.ttc", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/SFNS.ttf"]
    for c in cands:
        if Path(c).exists():
            return c
    return None

def _render_text_sprite_png(ov: Dict[str, Any], W: int, H: int, out_png: Path) -> Tuple[int, int]:
    if Image is None:
        return 0, 0
    text = str(ov.get("text") or "").strip()
    if not text:
        return 0, 0

    size_val = int(ov.get("size") or 96)
    base_px = int(max(28, min(140, round((size_val / 96.0) * (W * 0.068)))))
    fp = _find_font_path(ov.get("font_family") or ov.get("font_hint") or "Helvetica Neue")
    try:
        font = ImageFont.truetype(fp, base_px) if fp else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    max_w = int(W * 0.84)
    dummy = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dummy)
    lines: List[str] = []
    for raw_ln in text.split("\n"):
        words = raw_ln.split()
        cur = ""
        for w in words:
            cand = f"{cur} {w}".strip()
            bb = dd.textbbox((0, 0), cand, font=font)
            if bb[2] - bb[0] <= max_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    if not lines:
        return 0, 0

    line_h = int(base_px * 1.24)
    line_ws = []
    for ln in lines:
        bb = dd.textbbox((0, 0), ln, font=font)
        line_ws.append(bb[2] - bb[0])
    tw = max(line_ws) if line_ws else 100
    th = line_h * len(lines)
    pad_x = int(base_px * 0.45)
    pad_y = int(base_px * 0.30)
    sw, sh = tw + pad_x * 2, th + pad_y * 2

    img = Image.new("RGBA", (sw, sh), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    r, g, b = _hex_to_rgb(ov.get("color") or "#FFFFFF")
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    if ov.get("box"):
        bg_col = (15, 15, 18, 190) if luma > 120 else (255, 255, 255, 215)
        dr.rounded_rectangle([(0, 0), (sw - 1, sh - 1)], radius=max(12, int(base_px * 0.28)), fill=bg_col)

    stroke_col = (0, 0, 0, 210) if luma > 90 else (255, 255, 255, 210)
    y_cur = pad_y
    for i, ln in enumerate(lines):
        x_cur = (sw - line_ws[i]) // 2
        if not ov.get("box"):
            dr.text((x_cur + 2, y_cur + 3), ln, font=font, fill=(0, 0, 0, 145))
        dr.text(
            (x_cur, y_cur), ln, font=font, fill=(r, g, b, 255),
            stroke_width=0 if ov.get("box") else max(1, int(base_px * 0.03)),
            stroke_fill=stroke_col
        )
        y_cur += line_h
    img.save(str(out_png), "PNG")
    return sw, sh

def _burn_template_texts(video_in: Path, overlays: List[Dict[str, Any]], W: int, H: int, total_dur: float, video_out: Path) -> bool:
    if not overlays or Image is None:
        return False
    ff = _ffmpeg_bin()
    tmp_dir = Path(tempfile.mkdtemp(prefix="tpl_txt_"))
    try:
        valid = []
        for idx, ov in enumerate(overlays[:12]):
            png = tmp_dir / f"ov_{idx}.png"
            sw, sh = _render_text_sprite_png(ov, W, H, png)
            if sw > 0 and sh > 0 and png.exists():
                valid.append((ov, png, sw, sh))
        if not valid:
            return False

        inputs = ["-i", str(video_in)]
        fc_parts = []
        last_lbl = "[0:v]"
        for i, (ov, png, sw, sh) in enumerate(valid):
            inputs += ["-loop", "1", "-t", f"{total_dur + 0.5:.2f}", "-i", str(png)]
            s = max(0.0, float(ov.get("start", 0.0)))
            e = min(total_dur, float(ov.get("end", total_dur)))
            if e <= s + 0.15:
                e = min(total_dur, s + 1.0)
            dur_ov = max(0.2, e - s)
            fd = min(0.22, dur_ov * 0.3)

            x0 = float(ov.get("x", 0.5)) * W - sw / 2.0
            y0 = float(ov.get("y", 0.45)) * H - sh / 2.0
            x1 = float(ov.get("x_end", ov.get("x", 0.5))) * W - sw / 2.0
            y1 = float(ov.get("y_end", ov.get("y", 0.45))) * H - sh / 2.0
            fx = str(ov.get("fx") or "fade").lower()

            if ov.get("moved") and (abs(x1 - x0) > 8 or abs(y1 - y0) > 8):
                x_expr = f"{x0:.1f}+({x1-x0:.1f})*min(1\\,max(0\\,(t-{s:.2f})/{dur_ov:.2f}))"
                y_expr = f"{y0:.1f}+({y1-y0:.1f})*min(1\\,max(0\\,(t-{s:.2f})/{dur_ov:.2f}))"
            elif fx == "slide_up":
                x_expr = f"{x0:.1f}"
                y_expr = f"{y0:.1f}+48*(1-min(1\\,max(0\\,(t-{s:.2f})/0.32)))"
            elif fx == "slide_down":
                x_expr = f"{x0:.1f}"
                y_expr = f"{y0:.1f}-48*(1-min(1\\,max(0\\,(t-{s:.2f})/0.32)))"
            elif fx == "slide_left":
                x_expr = f"{x0:.1f}+75*(1-min(1\\,max(0\\,(t-{s:.2f})/0.32)))"
                y_expr = f"{y0:.1f}"
            elif fx == "slide_right":
                x_expr = f"{x0:.1f}-75*(1-min(1\\,max(0\\,(t-{s:.2f})/0.32)))"
                y_expr = f"{y0:.1f}"
            elif fx == "pop":
                x_expr = f"{x0:.1f}"
                y_expr = f"{y0:.1f}+18*(1-min(1\\,max(0\\,(t-{s:.2f})/0.20)))"
            else:
                x_expr = f"{x0:.1f}"
                y_expr = f"{y0:.1f}"

            in_lbl = f"[{i+1}:v]"
            t_lbl = f"[t{i}]"
            out_lbl = f"[v{i}]"
            if fx == "none":
                fc_parts.append(f"{in_lbl}format=rgba{t_lbl}")
            else:
                st_out = max(s, e - fd)
                fc_parts.append(f"{in_lbl}format=rgba,fade=t=in:st={s:.2f}:d={fd:.2f}:alpha=1,fade=t=out:st={st_out:.2f}:d={fd:.2f}:alpha=1{t_lbl}")
            fc_parts.append(f"{last_lbl}{t_lbl}overlay=x='{x_expr}':y='{y_expr}':enable='between(t\\,{s:.2f}\\,{e:.2f})':format=auto{out_lbl}")
            last_lbl = out_lbl

        cmd = [
            ff, "-y", "-hide_banner", "-loglevel", "error",
            *inputs,
            "-filter_complex", ";".join(fc_parts),
            "-map", last_lbl, "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-t", f"{total_dur:.2f}", "-movflags", "+faststart",
            str(video_out)
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        return r.returncode == 0 and video_out.exists() and video_out.stat().st_size > 2000
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _build_real_clip_lut(src_p: Path, st: float, du: float, cut: Dict[str, Any], lut_out: Path) -> Tuple[Optional[Path], Optional[Dict[str, Any]]]:
    """Genera el LUT 3D exacto usando color_engine + _apply_lut_strength de mesa_engine (1:1 con Mesa de Edición)."""
    c_preset = str(cut.get("color_preset") or "").strip().lower()
    if c_preset == "none":
        return None, cut.get("color_stats")
    try:
        import mesa_engine
        from color_engine import generate_clip_cube_lut
    except Exception:
        return None, cut.get("color_stats")

    cstats = cut.get("color_stats")
    if not cstats and hasattr(mesa_engine, "_compute_clip_stats_quick"):
        try:
            cstats = mesa_engine._compute_clip_stats_quick(src_p, st + du * 0.5)
        except Exception:
            cstats = None
    if not cstats:
        return None, None

    ent = str(cut.get("entorno") or "surface").strip().lower()
    allow_uw = bool(cut.get("allow_underwater", False)) or (ent == "underwater") or (c_preset in ("underwater_auto", "ocean_blue_nat", "deep_reef"))
    strength = int(cut.get("color_strength", 50) if cut.get("color_strength") is not None else 50)
    try:
        lut_p = generate_clip_cube_lut(
            cstats, ent, lut_out, size=9,
            allow_underwater=allow_uw,
            preset_override=(c_preset or None)
        )
        if lut_p and hasattr(mesa_engine, "_apply_lut_strength"):
            lut_p = mesa_engine._apply_lut_strength(lut_p, strength)
        if lut_p and Path(lut_p).exists():
            return Path(lut_p), cstats
    except Exception:
        pass
    return None, cstats

def _build_edl_for_template(tpl: Dict[str, Any], clip_pool: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    cuts = tpl.get("cuts") or [{"index": 1, "start": 0.0, "end": 3.0, "duration": 3.0}]
    pool = list(clip_pool)
    random.shuffle(pool)

    tpl_preset = str(tpl.get("color_preset") or "").strip().lower()
    tpl_strength = int(tpl.get("color_strength") if tpl.get("color_strength") is not None else 50)

    edl = []
    for idx, cut in enumerate(cuts):
        cl = pool[idx % len(pool)]
        src = Path(cl["path"])
        dur = max(0.35, min(12.0, float(cut.get("duration") or 1.5)))
        cl_dur = float(cl.get("duration") or 0.0)
        if cl_dur <= 0.1:
            cl_dur = _probe_video(src).get("duration", 5.0)
        max_start = max(0.0, cl_dur - dur - 0.15)
        best_ts = cl.get("best_ts")
        if best_ts is not None and max_start > 0.2:
            start_at = round(max(0.0, min(max_start, float(best_ts))), 2)
        else:
            start_at = round(random.uniform(0.0, max_start), 2) if max_start > 0.4 else 0.0

        ent = str(cl.get("entorno") or "surface").strip().lower()
        ori = str(cl.get("orientacion") or "ok").strip()
        allow_uw = bool(cl.get("allow_underwater", False)) or (ent == "underwater")
        cstats = cl.get("color_stats")

        # Si el clip es bajo el agua, siempre priorizar corrección submarina real (como en Entregados/Mesa)
        if ent == "underwater":
            clip_preset = "underwater_auto"
            clip_strength = 50
        elif tpl_preset and tpl_preset != "none":
            clip_preset = tpl_preset
            clip_strength = max(15, min(85, tpl_strength))
        else:
            # Auto Natural del motor de color (igual que Entregados) para que nunca salga crudo
            clip_preset = ""
            clip_strength = 45

        edl.append({
            "path": str(src),
            "name": src.name,
            "start": start_at,
            "duration": round(dur, 2),
            "entorno": ent,
            "orientacion": ori,
            "allow_underwater": allow_uw,
            "color_stats": cstats,
            "manual_rot": 0,
            "crop_x": 0.5,
            "letterbox": False,
            "slowmo": 0,
            "stab": 0,
            "freeze_enabled": False,
            "freeze_at": round(max(0.3, dur * 0.65), 2),
            "freeze_dur": 1.2,
            "freeze_sfx": "none",
            "color_preset": clip_preset,
            "color_strength": clip_strength,
        })
    return edl


def _render_from_edl(tpl: Dict[str, Any], edl: List[Dict[str, Any]], out_mp4: Path, burn_texts: bool = True, clean_out_mp4: Optional[Path] = None, cancel_event: Optional[threading.Event] = None) -> float:
    orientation = tpl.get("orientation") or "vertical"
    W, H = (1920, 1080) if orientation == "horizontal" else (1080, 1920)
    ff = _ffmpeg_bin()
    tmp_dir = Path(tempfile.mkdtemp(prefix="tpl_render_"))
    try:
        seg_files = []
        total_dur = 0.0
        for idx, cut in enumerate(edl):
            if cancel_event is not None and cancel_event.is_set():
                raise InterruptedError("Generación cancelada por el usuario.")
            src = Path(cut["path"])
            if not src.exists():
                continue
            dur = max(0.35, min(12.0, float(cut.get("duration") or 1.5)))
            st = max(0.0, float(cut.get("start") or 0.0))
            seg_out = tmp_dir / f"seg_{idx:03d}.mp4"

            vf_parts = []
            ori = str(cut.get("orientacion") or "ok")
            if ori == "upside_down":
                vf_parts.append("hflip,vflip")
            elif ori == "rot90_cw":
                vf_parts.append("transpose=1")
            elif ori == "rot90_ccw":
                vf_parts.append("transpose=2")

            vf_parts.append(f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}")

            lut_cand = tmp_dir / f"lut_{idx:03d}.cube"
            lut_p, computed_stats = _build_real_clip_lut(src, st, dur, cut, lut_cand)
            if computed_stats and not cut.get("color_stats"):
                cut["color_stats"] = computed_stats

            if lut_p and lut_p.exists():
                safe_lut = str(lut_p).replace("\\", "/").replace(":", "\\:")
                vf_parts.append(f"lut3d=file='{safe_lut}':interp=trilinear")
            else:
                cf = _ffmpeg_color_filter_for_preset(cut.get("color_preset") or "")
                if cf:
                    vf_parts.append(cf)

            vf_parts.extend(["fps=30", "format=yuv420p"])
            vf = ",".join(vf_parts)

            r = subprocess.run([
                ff, "-y", "-hide_banner", "-loglevel", "error",
                "-ss", str(st), "-t", str(dur), "-i", str(src),
                "-vf", vf, "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                str(seg_out)
            ], capture_output=True, text=True, timeout=90)
            if r.returncode == 0 and seg_out.exists():
                seg_files.append(seg_out)
                total_dur += dur

        if not seg_files:
            raise RuntimeError("No se pudieron renderizar los clips para este template.")

        concat_txt = tmp_dir / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files), encoding="utf-8")

        video_only = tmp_dir / "video_only.mp4"
        r_cat = subprocess.run([
            ff, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(video_only)
        ], capture_output=True, text=True, timeout=120)
        if r_cat.returncode != 0 or not video_only.exists():
            raise RuntimeError(f"Error uniendo cortes: {(r_cat.stderr or '')[:200]}")

        audio_p = get_audio_path(tpl.get("id", ""), is_draft=False)
        muxed = tmp_dir / "muxed.mp4"
        if audio_p and audio_p.exists():
            r_mux = subprocess.run([
                ff, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(video_only), "-i", str(audio_p),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-shortest", "-movflags", "+faststart",
                str(muxed)
            ], capture_output=True, text=True, timeout=90)
            if r_mux.returncode != 0 or not muxed.exists():
                shutil.copy2(video_only, muxed)
        else:
            shutil.copy2(video_only, muxed)

        if clean_out_mp4 is not None:
            try:
                shutil.copy2(muxed, clean_out_mp4)
            except Exception:
                pass
        overlays = tpl.get("text_overlays") or []
        if burn_texts and overlays:
            burned = tmp_dir / "burned.mp4"
            if _burn_template_texts(muxed, overlays, W, H, max(1.0, total_dur), burned):
                shutil.copy2(burned, out_mp4)
            else:
                shutil.copy2(muxed, out_mp4)
        else:
            shutil.copy2(muxed, out_mp4)
        return round(total_dur, 2)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

def _render_single_template_reel(tpl: Dict[str, Any], clip_pool: List[Dict[str, Any]], out_mp4: Path, cancel_event: Optional[threading.Event] = None) -> Dict[str, Any]:
    edl = _build_edl_for_template(tpl, clip_pool)
    clean_mp4 = out_mp4.parent / f"{out_mp4.stem}_clean.mp4"
    total_dur = _render_from_edl(tpl, edl, out_mp4, burn_texts=True, clean_out_mp4=clean_mp4, cancel_event=cancel_event)
    return {
        "id": out_mp4.stem,
        "template_id": tpl.get("id"),
        "template_name": tpl.get("name"),
        "song_title": tpl.get("song_title") or "",
        "song_artist": tpl.get("song_artist") or "",
        "orientation": tpl.get("orientation") or "vertical",
        "cuts_count": len(edl),
        "duration": total_dur or tpl.get("duration") or 0,
        "texts_count": len(tpl.get("text_overlays") or []),
        "tags": tpl.get("tags") or [],
        "edl": edl,
        "video_path": str(out_mp4),
        "clean_video_path": str(clean_mp4),
        "color_label": tpl.get("color_label") or "",
        "video_url": f"/api/templates/video/{out_mp4.stem}",
        "created_at": time.time(),
    }

def send_template_to_mesa(template_id: str = "", generated_id: str = "") -> Dict[str, Any]:
    gen_item = None
    if generated_id:
        gen_item = next((g for g in list_generated() if g.get("id") == generated_id), None)
        if not gen_item:
            raise FileNotFoundError("Reel generado no encontrado.")
        template_id = template_id or str(gen_item.get("template_id") or "")

    tpl = next((t for t in list_templates() if t.get("id") == template_id), None)
    if not tpl:
        raise FileNotFoundError("Template no encontrado en tu catálogo.")

    edl = (gen_item.get("edl") if gen_item and gen_item.get("edl") else None)
    if not edl:
        proj_cnt, clips = collect_delivered_clips()
        if proj_cnt == 0 or not clips:
            raise ValueError("Primero sube al menos un proyecto a Entregados para usar este template en Mesa.")
        edl = _build_edl_for_template(tpl, clips)

    mid = f"mesa_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    mdir = MESA_DIR / mid
    (mdir / "clips").mkdir(parents=True, exist_ok=True)
    (mdir / "thumbs").mkdir(parents=True, exist_ok=True)

    dst_mp4 = mdir / "render.mp4"
    fast_src = None
    if gen_item:
        cand_clean = Path(str(gen_item.get("clean_video_path") or ""))
        cand_main = Path(str(gen_item.get("video_path") or ""))
        if cand_clean.exists() and cand_clean.stat().st_size > 2000:
            fast_src = cand_clean
        elif cand_main.exists() and cand_main.stat().st_size > 2000 and not (tpl.get("text_overlays") or []):
            fast_src = cand_main

    if fast_src is not None:
        shutil.copy2(fast_src, dst_mp4)
        total_dur = round(sum(float(c.get("duration") or 1.5) for c in edl), 2)
    else:
        total_dur = _render_from_edl(tpl, edl, dst_mp4, burn_texts=False)

    ff = _ffmpeg_bin()
    ts_now = int(time.time())
    from concurrent.futures import ThreadPoolExecutor

    def _mk_thumb(args):
        i, c = args
        cc = dict(c)
        if "color_preset" not in cc:
            cc["color_preset"] = "underwater_auto" if cc.get("entorno") == "underwater" else str(tpl.get("color_preset") or "")
        if "color_strength" not in cc or cc.get("color_strength") is None:
            cc["color_strength"] = 50 if cc.get("entorno") == "underwater" else int(tpl.get("color_strength") or 45)
        src_p = Path(str(cc.get("path") or ""))
        th_p = mdir / "thumbs" / f"thumb_{i}.jpg"
        if src_p.exists():
            try:
                subprocess.run([
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", str(max(0.0, float(cc.get("start") or 0.0))),
                    "-i", str(src_p), "-frames:v", "1", "-vf", "scale=240:-2", "-q:v", "5",
                    str(th_p)
                ], capture_output=True, timeout=12)
                if th_p.exists():
                    cc["thumb_url"] = f"/media/mesa_edicion/{mid}/thumbs/thumb_{i}.jpg?t={ts_now}"
            except Exception:
                pass
        return i, cc

    with ThreadPoolExecutor(max_workers=4) as _ex:
        res_edl = list(_ex.map(_mk_thumb, list(enumerate(edl))))
    new_edl = [cc for _, cc in sorted(res_edl, key=lambda x: x[0])]

    audio_src = get_audio_path(tpl.get("id", ""), is_draft=False)
    music_url = ""
    if audio_src and audio_src.exists():
        audio_dst = mdir / "template_audio.mp3"
        shutil.copy2(audio_src, audio_dst)
        music_url = f"/media/mesa_edicion/{mid}/template_audio.mp3?t={ts_now}"

    mesa_overlays = []
    for i, ov in enumerate(tpl.get("text_overlays") or []):
        mesa_overlays.append({
            "id": str(ov.get("id") or f"txt_{i+1}"),
            "text": str(ov.get("text") or ""),
            "style": str(ov.get("style") or "clean"),
            "font_family": str(ov.get("font_family") or ""),
            "color": str(ov.get("color") or "#FFFFFF"),
            "x": float(ov.get("x", 0.5)),
            "y": float(ov.get("y", 0.45)),
            "size": int(ov.get("size", 96)),
            "start": float(ov.get("start", 0.0)),
            "end": float(ov.get("end", min(total_dur, 3.0))),
            "fx": str(ov.get("fx") or "fade"),
        })

    song_title = str(tpl.get("song_title") or tpl.get("name") or "Audio de template")
    item = {
        "id": mid,
        "source_project": f"Template: {tpl.get('name', 'Template')}",
        "titulo": str(tpl.get("name") or "Reel con Template"),
        "estilo": ", ".join(tpl.get("tags") or [])[:40] or "template",
        "aspect": tpl.get("aspect") or ("16:9" if tpl.get("orientation") == "horizontal" else "9:16"),
        "duracion": f"{int(round(total_dur))}s",
        "created_at": time.time(),
        "ready": False,
        "exported_paths": [],
        "url": f"/media/mesa_edicion/{mid}/render.mp4?t={ts_now}" if dst_mp4.exists() else "",
        "guion_voiceover": "",
        "opciones_frases": [],
        "audio_sugerido": song_title,
        "voiceover_url": "",
        "voiceover_file": "",
        "voiceover_transcript": "",
        "music": {
            "id": f"tpl_{tpl.get('id', '')}",
            "title": song_title,
            "artist": str(tpl.get("song_artist") or "Template"),
            "cover": "",
            "preview_url": music_url,
            "duration_sec": float(total_dur or 30.0),
            "start_sec": 0.0,
            "bpm": 0.0,
            "enabled": bool(music_url),
        },
        "audio_mix": {"orig_vol": 0, "vo_vol": 100, "music_vol": 95, "smooth_transitions": False},
        "text_overlays": mesa_overlays,
        "edl": new_edl,
    }
    _save_json(mdir / "mesa.json", item)
    return item

def _filter_templates_for_generation(templates: List[Dict[str, Any]], tag: str = "", query: str = "") -> List[Dict[str, Any]]:
    t_norm = re.sub(r"\s+", "-", str(tag or "").strip().lower()).lstrip("#")
    q_norm = str(query or "").strip().lower().lstrip("#")
    out = []
    for tpl in templates:
        tags_l = [str(x).strip().lower().lstrip("#") for x in (tpl.get("tags") or [])]
        if t_norm and t_norm not in tags_l:
            continue
        if q_norm:
            hay = " ".join([
                str(tpl.get("name") or ""),
                str(tpl.get("song_title") or ""),
                str(tpl.get("song_artist") or ""),
                " ".join(tags_l),
            ]).lower()
            if q_norm not in hay:
                continue
        out.append(tpl)
    return out

def start_random_generation(count: int, tag: str = "", query: str = "") -> Dict[str, Any]:
    cnt = max(1, min(8, int(count or 1)))
    templates = list_templates()
    if len(templates) < 5:
        raise ValueError(f"Necesitas al menos 5 templates guardados para generar (tienes {len(templates)}).")

    pool_tpls = _filter_templates_for_generation(templates, tag=tag, query=query)
    if not pool_tpls:
        filt_txt = ", ".join(x for x in (f"#{tag}" if tag else "", f'"{query}"' if query else "") if x)
        raise ValueError(f"No hay templates que coincidan con {filt_txt}. Prueba otro filtro o deja 'Todos (al azar)'.")

    proj_cnt, clips = collect_delivered_clips()
    if proj_cnt == 0 or not clips:
        raise ValueError("No se encontraron clips en tus proyectos Entregados.")

    job_id = f"gen_{int(time.time())}_{uuid.uuid4().hex[:5]}"
    cancel_ev = threading.Event()
    _GEN_CANCEL_EVENTS[job_id] = cancel_ev

    filt_label = ""
    if tag and query:
        filt_label = f" (#{tag} · '{query}')"
    elif tag:
        filt_label = f" (#{tag})"
    elif query:
        filt_label = f" ('{query}')"

    _JOBS[job_id] = {
        "id": job_id,
        "status": "running",
        "progress": 5,
        "total": cnt,
        "done": 0,
        "filter_label": filt_label.strip(),
        "message": f"Preparando {cnt} reel(s){filt_label}...",
        "results": [],
        "error": "",
    }

    def _worker():
        try:
            chosen = random.sample(pool_tpls, cnt) if cnt <= len(pool_tpls) else [random.choice(pool_tpls) for _ in range(cnt)]
            created = []
            for i, tpl in enumerate(chosen):
                if cancel_ev.is_set():
                    raise InterruptedError("Generación cancelada.")
                _JOBS[job_id]["message"] = f"Generando reel {i+1}/{cnt} con '{tpl.get('name', 'Template')}'..."
                _JOBS[job_id]["progress"] = int(10 + (i / cnt) * 85)
                gid = f"reel_{int(time.time())}_{uuid.uuid4().hex[:5]}"
                out_mp4 = TPL_GEN_DIR / f"{gid}.mp4"
                item = _render_single_template_reel(tpl, clips, out_mp4, cancel_event=cancel_ev)
                if cancel_ev.is_set():
                    for _p in (out_mp4, out_mp4.parent / f"{out_mp4.stem}_clean.mp4"):
                        try:
                            if _p.exists(): _p.unlink()
                        except Exception:
                            pass
                    raise InterruptedError("Generación cancelada.")
                created.append(item)
                _JOBS[job_id]["done"] = i + 1
                _JOBS[job_id]["results"] = list(created)
                with _LOCK:
                    all_gen = list_generated()
                    all_gen.insert(0, item)
                    _save_json(GEN_FILE, all_gen[:40])

            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["progress"] = 100
            n = len(created)
            _JOBS[job_id]["message"] = f"Se generó {n} reel con templates" if n == 1 else f"Se generaron {n} reels con templates"
        except InterruptedError:
            _JOBS[job_id]["status"] = "cancelled"
            _JOBS[job_id]["progress"] = 0
            _JOBS[job_id]["message"] = "Generación cancelada."
        except Exception as e:
            _JOBS[job_id]["status"] = "error"
            _JOBS[job_id]["error"] = str(e)
            _JOBS[job_id]["message"] = f"Error: {e}"
        finally:
            _GEN_CANCEL_EVENTS.pop(job_id, None)

    threading.Thread(target=_worker, daemon=True).start()
    return _JOBS[job_id]

def cancel_generation_job(job_id: str) -> Dict[str, Any]:
    ev = _GEN_CANCEL_EVENTS.get(job_id)
    if ev is not None:
        ev.set()
    j = _JOBS.get(job_id)
    if j and j.get("status") == "running":
        j["status"] = "cancelled"
        j["progress"] = 0
        j["message"] = "Cancelando generación..."
    return j or {"id": job_id, "status": "cancelled"}


def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    return _JOBS.get(job_id)

def get_generated_video_path(gid: str) -> Optional[Path]:
    safe = re.sub(r"[^a-zA-Z0-9_\-]", "", gid or "")
    if not safe:
        return None
    p = TPL_GEN_DIR / f"{safe}.mp4"
    return p if p.exists() else None

def delete_generated(gid: str) -> bool:
    p = get_generated_video_path(gid)
    if p and p.exists():
        for _fp in (p, p.parent / f"{p.stem}_clean.mp4"):
            try:
                if _fp.exists(): _fp.unlink()
            except Exception:
                pass
    with _LOCK:
        all_gen = [g for g in list_generated() if g.get("id") != gid]
        _save_json(GEN_FILE, all_gen)
    return True


# ============================================================================
# 7. CATÁLOGO EN LA NUBE (UN SOLO SENTIDO: GITHUB RAMA templates-cloud)
# ============================================================================
def _get_cloud_sync_meta() -> Dict[str, Any]:
    m = _load_json(CLOUD_META_FILE, {})
    return m if isinstance(m, dict) else {}

def sync_cloud_templates(force: bool = False) -> Dict[str, Any]:
    """Descarga el catálogo compartido desde GitHub (rama templates-cloud) sin tocar los locales."""
    meta = _get_cloud_sync_meta()
    now = time.time()
    if not force and (now - float(meta.get("last_sync") or 0.0)) < 75.0:
        return {
            "ok": True,
            "cached": True,
            "count": len(list_cloud_templates()),
            "last_sync": meta.get("last_sync") or 0,
        }

    with _CLOUD_SYNC_LOCK:
        url = f"{CLOUD_RAW_BASE}/catalog.json?t={int(now)}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ContentApp/1.6", "Cache-Control": "no-cache"})
            with urllib.request.urlopen(req, timeout=7) as resp:
                if resp.status == 200:
                    raw = json.loads(resp.read().decode("utf-8"))
                    items = raw if isinstance(raw, list) else (raw.get("templates") if isinstance(raw, dict) else [])
                    clean_items = []
                    seen = set()
                    for it in (items or []):
                        if not isinstance(it, dict) or not it.get("id"):
                            continue
                        tid = str(it["id"])
                        if tid in seen:
                            continue
                        seen.add(tid)
                        c = dict(it)
                        c["source"] = "cloud"
                        if c.get("has_audio"):
                            c["audio_url"] = f"/api/templates/audio/{tid}"
                        clean_items.append(c)
                    _save_json(CLOUD_CATALOG_FILE, clean_items)
                    meta.update({"last_sync": now, "status": "ok", "count": len(clean_items), "error": ""})
                    _save_json(CLOUD_META_FILE, meta)
                    return {"ok": True, "count": len(clean_items), "last_sync": now, "status": "ok"}
        except urllib.error.HTTPError as he:
            if he.code == 404:
                # Todavía no se ha publicado ningún template a la rama templates-cloud
                meta.update({"last_sync": now, "status": "empty", "count": len(list_cloud_templates()), "error": ""})
                _save_json(CLOUD_META_FILE, meta)
                return {"ok": True, "count": len(list_cloud_templates()), "last_sync": now, "status": "empty"}
            meta.update({"status": "offline", "error": f"HTTP {he.code}"})
            _save_json(CLOUD_META_FILE, meta)
            return {"ok": False, "offline": True, "error": f"HTTP {he.code}", "count": len(list_cloud_templates())}
        except Exception as e:
            meta.update({"status": "offline", "error": str(e)[:120]})
            _save_json(CLOUD_META_FILE, meta)
            return {"ok": False, "offline": True, "error": str(e)[:120], "count": len(list_cloud_templates())}

def _trigger_bg_cloud_sync_if_stale() -> None:
    global _CLOUD_BG_RUNNING
    meta = _get_cloud_sync_meta()
    if (time.time() - float(meta.get("last_sync") or 0.0)) < 90.0:
        return
    if _CLOUD_BG_RUNNING:
        return
    _CLOUD_BG_RUNNING = True
    def _run():
        global _CLOUD_BG_RUNNING
        try:
            sync_cloud_templates(force=True)
        finally:
            _CLOUD_BG_RUNNING = False
    threading.Thread(target=_run, daemon=True).start()

def _prepare_cloud_stage_repo() -> Path:
    CLOUD_STAGE_DIR.mkdir(parents=True, exist_ok=True)
    if not (CLOUD_STAGE_DIR / ".git").exists():
        r_init = subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "init", "-b", CLOUD_BRANCH], capture_output=True, text=True)
        if r_init.returncode != 0:
            subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "init"], capture_output=True, text=True)
            subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "checkout", "-B", CLOUD_BRANCH], capture_output=True, text=True)
        subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "remote", "add", "origin", CLOUD_REPO_URL], capture_output=True, text=True)
    subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "remote", "set-url", "origin", CLOUD_REPO_URL], capture_output=True, text=True)
    subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "config", "user.name", "Acuna ContentApp"], capture_output=True, text=True)
    subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "config", "user.email", "acunamusiccontact@users.noreply.github.com"], capture_output=True, text=True)

    # Traer la última versión de la rama templates-cloud si ya existe en GitHub
    rf = subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "fetch", "origin", CLOUD_BRANCH], capture_output=True, text=True, timeout=30)
    if rf.returncode == 0:
        subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "checkout", "-B", CLOUD_BRANCH, f"origin/{CLOUD_BRANCH}"], capture_output=True, text=True)
    else:
        subprocess.run(["git", "-C", str(CLOUD_STAGE_DIR), "checkout", "-B", CLOUD_BRANCH], capture_output=True, text=True)

    (CLOUD_STAGE_DIR / "audio_clips").mkdir(parents=True, exist_ok=True)
    return CLOUD_STAGE_DIR

def _clean_template_for_cloud(tpl: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(tpl)
    tid = str(out.get("id") or "")
    out["source"] = "cloud"
    out["published_at"] = out.get("published_at") or time.time()
    out["audio_url"] = f"/api/templates/audio/{tid}" if out.get("has_audio") else ""
    out.pop("filename", None)
    return out

def publish_to_cloud(template_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Publica uno o todos los templates locales a GitHub (rama templates-cloud) y los mueve de local a nube."""
    if not can_publish_cloud():
        raise PermissionError("Esta Mac no tiene permisos de publicación a la nube.")

    locals_now = list_local_templates()
    if template_ids:
        wanted = {str(x) for x in template_ids if x}
        to_pub = [t for t in locals_now if str(t.get("id")) in wanted]
    else:
        to_pub = list(locals_now)

    if not to_pub:
        raise ValueError("No hay templates nuevos en esta Mac para publicar.")

    with _CLOUD_SYNC_LOCK:
        stage = _prepare_cloud_stage_repo()
        stage_cat_file = stage / "catalog.json"
        stage_audio_dir = stage / "audio_clips"
        stage_audio_dir.mkdir(parents=True, exist_ok=True)

        existing_cloud = _load_json(stage_cat_file, [])
        if not isinstance(existing_cloud, list):
            existing_cloud = []

        pub_ids = set()
        by_id = {str(x.get("id")): x for x in existing_cloud if isinstance(x, dict) and x.get("id")}
        ordered_new = []

        for t in to_pub:
            tid = str(t["id"])
            pub_ids.add(tid)
            clean_t = _clean_template_for_cloud(t)
            src_mp3 = TPL_AUDIO_DIR / f"{tid}.mp3"
            if src_mp3.exists() and src_mp3.stat().st_size > 500:
                shutil.copy2(src_mp3, stage_audio_dir / f"{tid}.mp3")
                clean_t["has_audio"] = True
                clean_t["audio_url"] = f"/api/templates/audio/{tid}"
            by_id[tid] = clean_t
            ordered_new.append(clean_t)

        # Nuevos primero, luego el resto que ya estaba en la nube
        merged_cloud = list(ordered_new)
        for old_x in existing_cloud:
            if isinstance(old_x, dict) and old_x.get("id") and str(old_x["id"]) not in pub_ids:
                merged_cloud.append(old_x)

        _save_json(stage_cat_file, merged_cloud)
        (stage / "README.md").write_text(
            "# ContentApp Templates Cloud\n\nCatálogo compartido de templates (rama `templates-cloud`, independiente del código principal en `main`).\n",
            encoding="utf-8"
        )

        subprocess.run(["git", "-C", str(stage), "add", "-A"], capture_output=True, text=True, check=True)
        diff_r = subprocess.run(["git", "-C", str(stage), "diff", "--cached", "--quiet"], capture_output=True, text=True)
        if diff_r.returncode != 0:
            msg = f"Cloud templates: +{len(to_pub)} publicado(s) (total {len(merged_cloud)})"
            rc_cm = subprocess.run(["git", "-C", str(stage), "commit", "-m", msg], capture_output=True, text=True)
            if rc_cm.returncode != 0:
                raise RuntimeError(f"Error en commit local: {(rc_cm.stderr or rc_cm.stdout)[:200]}")

        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        rp = subprocess.run(
            ["git", "-C", str(stage), "push", "-u", "origin", CLOUD_BRANCH],
            capture_output=True, text=True, timeout=60, env=env
        )
        if rp.returncode != 0:
            raise RuntimeError(f"No se pudo subir a GitHub: {(rp.stderr or rp.stdout)[:260]}")

        # Push OK -> actualizar caché nube y mover de local a nube (cero duplicados)
        _save_json(CLOUD_CATALOG_FILE, merged_cloud)
        for tid in pub_ids:
            src_mp3 = TPL_AUDIO_DIR / f"{tid}.mp3"
            dst_mp3 = CLOUD_AUDIO_DIR / f"{tid}.mp3"
            if src_mp3.exists():
                shutil.copy2(src_mp3, dst_mp3)

        with _LOCK:
            raw_local = _load_json(CATALOG_FILE, [])
            if not isinstance(raw_local, list):
                raw_local = []
            remaining_local = [x for x in raw_local if isinstance(x, dict) and str(x.get("id")) not in pub_ids]
            _save_json(CATALOG_FILE, remaining_local)

        now = time.time()
        _save_json(CLOUD_META_FILE, {"last_sync": now, "status": "ok", "count": len(merged_cloud), "error": ""})
        return {"ok": True, "published": len(to_pub), "cloud_total": len(merged_cloud)}

def unpublish_from_cloud(tid: str, keep_local: bool = True) -> Dict[str, Any]:
    """Quita un template de la nube en GitHub y lo regresa a 'En esta Mac' para no perderlo."""
    if not can_publish_cloud():
        raise PermissionError("Esta Mac no tiene permisos para modificar la nube.")
    safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", tid or "")
    if not safe_id:
        raise ValueError("ID de template inválido.")

    with _CLOUD_SYNC_LOCK:
        stage = _prepare_cloud_stage_repo()
        stage_cat_file = stage / "catalog.json"
        existing_cloud = _load_json(stage_cat_file, [])
        if not isinstance(existing_cloud, list):
            existing_cloud = []

        removed_item = next((x for x in existing_cloud if isinstance(x, dict) and str(x.get("id")) == safe_id), None)
        new_cloud = [x for x in existing_cloud if isinstance(x, dict) and str(x.get("id")) != safe_id]
        _save_json(stage_cat_file, new_cloud)

        stage_mp3 = stage / "audio_clips" / f"{safe_id}.mp3"
        if stage_mp3.exists():
            try: stage_mp3.unlink()
            except Exception: pass

        subprocess.run(["git", "-C", str(stage), "add", "-A"], capture_output=True, text=True, check=True)
        diff_r = subprocess.run(["git", "-C", str(stage), "diff", "--cached", "--quiet"], capture_output=True, text=True)
        if diff_r.returncode != 0:
            subprocess.run(["git", "-C", str(stage), "commit", "-m", f"Cloud templates: quitar {safe_id}"], capture_output=True, text=True)

        env = dict(os.environ)
        env["GIT_TERMINAL_PROMPT"] = "0"
        rp = subprocess.run(
            ["git", "-C", str(stage), "push", "-u", "origin", CLOUD_BRANCH],
            capture_output=True, text=True, timeout=60, env=env
        )
        if rp.returncode != 0:
            raise RuntimeError(f"No se pudo actualizar GitHub: {(rp.stderr or rp.stdout)[:260]}")

        _save_json(CLOUD_CATALOG_FILE, new_cloud)

        if keep_local and removed_item:
            loc = dict(removed_item)
            loc["source"] = "local"
            c_mp3 = CLOUD_AUDIO_DIR / f"{safe_id}.mp3"
            l_mp3 = TPL_AUDIO_DIR / f"{safe_id}.mp3"
            if c_mp3.exists() and not l_mp3.exists():
                shutil.copy2(c_mp3, l_mp3)
            with _LOCK:
                raw_local = _load_json(CATALOG_FILE, [])
                if not isinstance(raw_local, list):
                    raw_local = []
                raw_local = [x for x in raw_local if isinstance(x, dict) and str(x.get("id")) != safe_id]
                raw_local.insert(0, loc)
                _save_json(CATALOG_FILE, raw_local)

        now = time.time()
        _save_json(CLOUD_META_FILE, {"last_sync": now, "status": "ok", "count": len(new_cloud), "error": ""})
        return {"ok": True, "cloud_total": len(new_cloud), "kept_local": bool(keep_local and removed_item)}

def get_templates_status() -> Dict[str, Any]:
    _trigger_bg_cloud_sync_if_stale()
    proj_cnt, clips = collect_delivered_clips()
    cloud_tpls = list_cloud_templates()
    local_tpls = list_local_templates()
    templates = cloud_tpls + local_tpls
    generated = list_generated()
    ready_drafts = list_ready_drafts()
    queue_jobs = list_queue_jobs()
    cmeta = _get_cloud_sync_meta()

    av_bin = _get_apple_vision_bin()
    _, t_model, t_status = _get_ollama_text_config()
    if av_bin:
        vis_ready = True
        vis_model = f"Apple Vision + {t_model}" if t_status == "ok" and t_model else "Apple Vision (sin filtro IA)"
        vis_status = "ok"
    else:
        vis_ready = False
        vis_model = ""
        vis_status = "apple_vision_missing"

    active_job = None
    for j in reversed(list(_JOBS.values())):
        if j.get("status") == "running":
            active_job = j
            break

    return {
        "ok": True,
        "has_delivered": proj_cnt > 0 and len(clips) > 0,
        "delivered_projects": proj_cnt,
        "delivered_clips": len(clips),
        "templates_count": len(templates),
        "cloud_count": len(cloud_tpls),
        "local_count": len(local_tpls),
        "can_publish_cloud": can_publish_cloud(),
        "cloud_last_sync": cmeta.get("last_sync") or 0,
        "cloud_sync_status": cmeta.get("status") or "",
        "min_to_generate": 5,
        "can_generate": (proj_cnt > 0 and len(clips) > 0 and len(templates) >= 5),
        "vision_ready": vis_ready,
        "vision_model": vis_model,
        "vision_status": vis_status,
        "default_tags": DEFAULT_TAGS,
        "project_tags": _collect_project_tags(),
        "templates": templates,
        "cloud_templates": cloud_tpls,
        "local_templates": local_tpls,
        "generated": generated,
        "queue_jobs": queue_jobs,
        "ready_drafts": ready_drafts,
        "active_job": active_job,
    }

