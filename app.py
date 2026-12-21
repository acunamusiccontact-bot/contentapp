import tempfile
import unicodedata
import json, os, re, shutil, threading, time, uuid, zipfile
from pathlib import Path
from typing import List, Optional
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from color_engine import PHOTO_PRESETS
from engine import (
    APP_DIR, AVAILABLE_TAGS, DATA_DIR, INTENT_TAGS, RAYCUE_DIR,
    apply_preset_to_grid, clean_voiceover_audio, edit_photo_output,
    process_photo_project, process_video_project, rerender_video_from_edl,
)
from mesa_engine import (
    LOCKUP_PRESETS, TEXT_FX, TEXT_STYLES, ban_font_permanently, get_active_text_styles, delete_mesa_item, extract_mesa_thumb_frame, render_mesa_thumbnail, get_delivered_project_clips, jarvis_auto_edit, list_delivered_video_projects, list_mesa_items, mark_mesa_ready, clear_jarvis_proposal, dismiss_jarvis_banner, rate_jarvis_proposal, reset_jarvis_taste, save_mesa_draft, scan_project_wildlife,
    process_mesa_voiceover, remove_mesa_voiceover, render_mesa_video,
    send_video_to_mesa, sync_mesa_to_beat,
)
from spotify_engine import (
    finish_spotify_callback, get_or_cache_song_mp3, get_library_tracks, get_spotify_status,
    recommend_track_for_style, resolve_itunes_preview, start_spotify_pkce,
    sync_liked_tracks,
)


# __RESOLVE_DIR_V151_START__
def _resolve_any_existing_dir(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    for form in (s, unicodedata.normalize("NFC", s), unicodedata.normalize("NFD", s)):
        try:
            p = Path(form).expanduser()
            if p.exists() and p.is_dir():
                return str(p.resolve())
        except Exception:
            pass
    try:
        mr = globals().get("MEDIA_ROOT")
        if mr:
            rel = s.lstrip("/")
            for form in (rel, unicodedata.normalize("NFC", rel), unicodedata.normalize("NFD", rel)):
                p2 = Path(mr) / form
                if p2.exists() and p2.is_dir():
                    return str(p2.resolve())
    except Exception:
        pass
    return ""
# __RESOLVE_DIR_V151_END__

app = FastAPI()
app.mount("/media", StaticFiles(directory=str(DATA_DIR)), name="media")
if (APP_DIR / "fonts").exists():
    app.mount("/fonts", StaticFiles(directory=str(APP_DIR / "fonts")), name="fonts")

VID_EXTS = {".mp4", ".mov", ".m4v"}
IMG_EXTS = {".jpg", ".jpeg", ".png", ".heic"}

class CreateProjectReq(BaseModel):
    name: str; kind: str; tags: List[str] = []; intents: List[str] = []; source_folders: List[str] = []
class ProcessReq(BaseModel):
    mode: str = "completo"
class RerenderReq(BaseModel):
    edl: List[dict]
class EditPhotoReq(BaseModel):
    rot_deg: Optional[int] = None; crop_x: Optional[float] = None; preset: Optional[str] = None; intensity: Optional[float] = None
class ApplyAllPresetReq(BaseModel):
    preset: str; intensity: float = 0.85
class UpdateGridReq(BaseModel):
    izquierda: dict; derecha: dict; dump: List[dict]
class MesaRenderReq(BaseModel):
    titulo: Optional[str] = None; guion_voiceover: Optional[str] = None; audio_mix: Optional[dict] = None
    text_overlay: Optional[dict] = None; text_overlays: Optional[List[dict]] = None; edl: Optional[List[dict]] = None; music: Optional[dict] = None; beat_mode: Optional[str] = None; jarvis_active: Optional[bool] = None; jarvis_note: Optional[str] = None; thumbnail: Optional[dict] = None
    photo_overlays: Optional[list] = None
class MarkReadyReq(BaseModel):
    export_mode: str = "with_music"
    titulo: Optional[str] = None; guion_voiceover: Optional[str] = None; audio_mix: Optional[dict] = None
    text_overlay: Optional[dict] = None; text_overlays: Optional[List[dict]] = None
    photo_overlays: Optional[list] = None
    edl: Optional[List[dict]] = None; music: Optional[dict] = None; thumbnail: Optional[dict] = None
class JarvisRateReq(BaseModel):
    rating: int; note: str = ""
class SpotifyConnectReq(BaseModel):
    client_id: str

def fast_folder_counts(folder_path: Path):
    v_cnt = p_cnt = sub_cnt = 0
    try:
        with os.scandir(folder_path) as it:
            for e in it:
                if e.name.startswith("."): continue
                if e.is_dir(follow_symlinks=False): sub_cnt += 1
                elif e.is_file(follow_symlinks=False):
                    ext = os.path.splitext(e.name)[1].lower()
                    if ext in VID_EXTS: v_cnt += 1
                    elif ext in IMG_EXTS: p_cnt += 1
    except OSError: pass
    return v_cnt, p_cnt, sub_cnt

@app.get("/")
def home():
    return FileResponse(str(APP_DIR / "index.html"), headers={"Cache-Control": "no-store"})

@app.get("/api/tags")
def api_tags():
    return {"tags": AVAILABLE_TAGS, "intents": INTENT_TAGS, "presets": PHOTO_PRESETS, "text_styles": get_active_text_styles(), "text_fx": TEXT_FX, "lockup_presets": LOCKUP_PRESETS}

@app.get("/api/feed_bg")
def api_get_feed_bg():
    fp = DATA_DIR / "feed_bg.jpg"
    return {"exists": fp.exists(), "url": f"/media/feed_bg.jpg?t={int(fp.stat().st_mtime)}" if fp.exists() else ""}

@app.post("/api/feed_bg")
async def api_upload_feed_bg(file: UploadFile = File(...)):
    fp = DATA_DIR / "feed_bg.jpg"
    with fp.open("wb") as out: shutil.copyfileobj(file.file, out)
    return {"ok": True, "url": f"/media/feed_bg.jpg?t={int(time.time())}"}

def _get_browse_roots() -> list:
    roots, seen = [], set()
    def _add(label: str, p: Path):
        try:
            rp = p.resolve()
            if rp.exists() and rp.is_dir() and str(rp) not in seen:
                seen.add(str(rp))
                roots.append({"label": label, "path": str(rp)})
        except OSError:
            pass

    if RAYCUE_DIR.exists():
        _add(f"💾 {RAYCUE_DIR.name or 'Disco'}", RAYCUE_DIR)
    home = Path.home()
    _add("💻 Escritorio", home / "Desktop")
    _add("⬇️ Descargas", home / "Downloads")
    _add("🎬 Películas", home / "Movies")
    _add("🎬 Videos", home / "Videos")
    _add("📸 Imágenes", home / "Pictures")
    _add("📄 Documentos", home / "Documents")

    if os.name == "posix" and Path("/Volumes").exists():
        for vol in sorted(Path("/Volumes").iterdir(), key=lambda x: x.name.lower()):
            if vol.name.startswith(".") or vol.name == "Macintosh HD":
                continue
            _add(f"🔌 {vol.name}", vol)
    elif os.name == "nt":
        for drv in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            dp = Path(f"{drv}:\\")
            if dp.exists():
                _add(f"🔌 Disco {drv}:", dp)
    return roots

@app.get("/api/browse")
def api_browse(path: str = ""):
    roots = _get_browse_roots()
    default_base = RAYCUE_DIR.resolve() if RAYCUE_DIR.exists() else (Path(roots[0]["path"]) if roots else Path.home())

    try:
        target = Path(path).expanduser().resolve() if path else default_base
        if not target.exists() or not target.is_dir():
            target = default_base
    except OSError:
        target = default_base

    cur_v, cur_p, _ = fast_folder_counts(target)
    folders = []
    try:
        entries = sorted(os.scandir(target), key=lambda e: e.name.lower())
        for e in entries:
            if e.name.startswith(".") or e.name in {
                "ContentApp_Data", "ContentApp_Portable", "Listos_Para_Subir",
                "$RECYCLE.BIN", "System Volume Information", "Library", "Applications",
            }:
                continue
            try:
                if e.is_dir(follow_symlinks=False):
                    vc, pc, sc = fast_folder_counts(Path(e.path))
                    folders.append({
                        "name": e.name, "path": e.path,
                        "videos": vc, "photos": pc, "subfolders": sc,
                    })
            except OSError:
                continue
    except OSError as ex:
        return {"current": str(target), "parent": None, "roots": roots, "folders": [], "cur_videos": cur_v, "cur_photos": cur_p, "error": f"Sin permiso para leer: {ex}"}

    parent = str(target.parent) if target.parent != target else None
    return {
        "current": str(target), "parent": parent, "roots": roots,
        "folders": folders, "cur_videos": cur_v, "cur_photos": cur_p,
    }


def find_project_dir(pid: str):
    for st in ["pendientes", "en_proceso", "entregados"]:
        d = DATA_DIR / st / pid
        if d.exists(): return st, d
    return None, None

def _estimate_pending_meta(meta: dict) -> dict:
    """Calcula un estimado rápido para tarjetas en Pendientes según archivos en sus carpetas."""
    if meta.get("est_label"):
        return meta
    kind = meta.get("kind") or "video"
    exts = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm"} if kind == "video" else {".jpg", ".jpeg", ".png", ".heic", ".webp"}
    cnt = 0
    try:
        for sf in (meta.get("source_folders") or []):
            p = Path(sf)
            if not p.exists() or not p.is_dir():
                continue
            for f in p.rglob("*"):
                if f.is_file() and not f.name.startswith("._") and f.suffix.lower() in exts:
                    cnt += 1
                    if cnt >= 250:
                        break
    except Exception:
        pass
    if cnt > 0:
        if kind == "video":
            lo = max(1, int(round((cnt * 30) / 60.0)))
            hi = max(lo + 1, int(round((cnt * 55) / 60.0)))
            meta["est_label"] = f"~{lo}-{hi} min ({cnt} videos)"
        else:
            lo = max(1, int(round((cnt * 4) / 60.0)))
            hi = max(lo + 1, int(round((cnt * 9) / 60.0)))
            meta["est_label"] = f"~{lo}-{hi} min ({cnt} fotos)"
    return meta


# __LIVE_ETA_BACKEND_V1__
def _enrich_live_timing(meta: dict) -> dict:
    if not isinstance(meta, dict):
        return meta
    if meta.get("status") == "en_proceso" and meta.get("started_at"):
        try:
            el = max(0, int(time.time() - float(meta["started_at"])))
            meta["elapsed_sec"] = el
            pct = float(meta.get("progress") or 0)
            if 5 <= pct < 100:
                meta["eta_sec"] = max(5, int((el / (pct / 100.0)) - el))
            elif meta.get("eta_sec") is not None:
                meta["eta_sec"] = max(5, int(meta["eta_sec"]))
        except Exception:
            pass
    return meta

@app.get("/api/projects/{kind}")
def list_projects(kind: str):
    out = {"pendientes": [], "en_proceso": [], "entregados": []}
    for st in out.keys():
        base = DATA_DIR / st
        if not base.exists(): continue
        items = []
        for d in base.iterdir():
            mp = d / "meta.json"
            if d.is_dir() and mp.exists():
                try:
                    m = json.loads(mp.read_text())
                    if m.get("kind") == kind:
                        if st == "pendientes" and not m.get("est_label"):
                            m = _estimate_pending_meta(m)
                            try:
                                mp.write_text(json.dumps(m, indent=2, ensure_ascii=False))
                            except Exception:
                                pass
                        items.append(m)
                except Exception: pass
        items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
        out[st] = items
    _res_live = out
    if isinstance(_res_live, dict):
        for _v in _res_live.values():
            if isinstance(_v, list):
                for _it in _v: _enrich_live_timing(_it)
    elif isinstance(_res_live, list):
        for _it in _res_live: _enrich_live_timing(_it)
    return _res_live

@app.post("/api/projects")
def create_project(req: CreateProjectReq):
    ray_root, clean_folders = RAYCUE_DIR.resolve(), []
    for sf in req.source_folders:
        if not sf: continue
        try: p = Path(sf).resolve()
        except OSError: continue
        if p == ray_root or not p.exists() or not str(p).startswith(str(ray_root)): continue
        if str(p) not in clean_folders: clean_folders.append(str(p))

    if not clean_folders:
        _raw_list = []
        for _cv in ('req', 'payload', 'body', 'data', 'folders', 'folder', 'raw_folders', 'folder_paths'):
            _obj = locals().get(_cv)
            if isinstance(_obj, list): _raw_list.extend(_obj)
            elif isinstance(_obj, str) and _obj: _raw_list.append(_obj)
            elif _obj is not None:
                for _attr in ('folders', 'folder_paths', 'paths'):
                    _fl = getattr(_obj, _attr, None) if not isinstance(_obj, dict) else _obj.get(_attr)
                    if isinstance(_fl, list): _raw_list.extend(_fl)
                for _attr in ('folder', 'path'):
                    _sf = getattr(_obj, _attr, None) if not isinstance(_obj, dict) else _obj.get(_attr)
                    if isinstance(_sf, str) and _sf: _raw_list.append(_sf)
        for _rf in _raw_list:
            _okp = _resolve_any_existing_dir(_rf)
            if _okp:
                if isinstance(clean_folders, set): clean_folders.add(_okp)
                elif isinstance(clean_folders, list) and _okp not in clean_folders: clean_folders.append(_okp)
    # __FIX_ANY_FOLDER_V151_START__
    if not clean_folders:
        _raw_f = []
        for _k, _v in list(locals().items()):
            if _k.startswith('_') or _k == 'clean_folders': continue
            if isinstance(_v, (list, tuple, set)):
                for _it in _v:
                    if isinstance(_it, str) and ('/' in _it or os.path.isdir(_it)): _raw_f.append(_it)
            elif isinstance(_v, str) and ('/' in _v or os.path.isdir(_v)):
                _raw_f.append(_v)
            elif _v is not None:
                _dmap = _v if isinstance(_v, dict) else (getattr(_v, 'model_dump', dict)() if hasattr(_v, 'model_dump') else getattr(_v, '__dict__', dict()))
                if isinstance(_dmap, dict):
                    for _ak, _av in _dmap.items():
                        if isinstance(_av, (list, tuple, set)):
                            for _it in _av:
                                if isinstance(_it, str) and ('/' in _it or 'folder' in _ak.lower() or 'path' in _ak.lower() or 'dir' in _ak.lower()): _raw_f.append(_it)
                        elif isinstance(_av, str) and _av and ('/' in _av or 'folder' in _ak.lower() or 'path' in _ak.lower() or 'dir' in _ak.lower()):
                            _raw_f.append(_av)
        for _rf in _raw_f:
            _okp = _resolve_any_existing_dir(_rf)
            if _okp:
                if isinstance(clean_folders, set): clean_folders.add(_okp)
                elif isinstance(clean_folders, list) and _okp not in clean_folders: clean_folders.append(_okp)
    # __FIX_ANY_FOLDER_V151_END__
    if not clean_folders: raise HTTPException(400, "Selecciona al menos una carpeta válida con videos o fotos.")
    pid = f"{req.kind}_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    pdir = DATA_DIR / "pendientes" / pid
    (pdir / "inputs").mkdir(parents=True, exist_ok=True)
    meta = {"id": pid, "name": req.name.strip() or f"Proyecto {pid[-4:]}", "kind": req.kind, "tags": req.tags, "intents": req.intents, "source_folders": clean_folders, "status": "pendientes", "progress": 0, "log": "Listo para procesar.", "created_at": time.time(), "outputs": [], "grid_plan": None}
    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return meta

@app.post("/api/projects/{pid}/process")
def start_process(pid: str, req: ProcessReq):
    pdir = DATA_DIR / "pendientes" / pid
    if not pdir.exists(): raise HTTPException(404, "No esta en pendientes.")
    meta = json.loads((pdir / "meta.json").read_text())
    fn = process_video_project if meta.get("kind") == "video" else process_photo_project
    threading.Thread(target=fn, args=(pid, req.mode), daemon=True).start()
    return {"ok": True}

@app.post("/api/projects/{pid}/reprocess")
def reprocess_project(pid: str):
    st, pdir = find_project_dir(pid)
    if not pdir: raise HTTPException(404, "Proyecto no encontrado")
    meta = json.loads((pdir / "meta.json").read_text())
    mode = meta.get("mode") or ("completo" if meta.get("kind") == "video" else "grid")
    shutil.rmtree(pdir / "outputs", ignore_errors=True); shutil.rmtree(pdir / "sources", ignore_errors=True)
    meta.update({"status": "pendientes", "progress": 0, "log": "Reiniciando proceso...", "outputs": [], "grid_plan": None})
    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    dest = DATA_DIR / "pendientes" / pid
    if st != "pendientes":
        if dest.exists(): shutil.rmtree(dest)
        shutil.move(str(pdir), str(dest))
    fn = process_video_project if meta.get("kind") == "video" else process_photo_project
    threading.Thread(target=fn, args=(pid, mode), daemon=True).start()
    return {"ok": True}


# __MORE_REELS_API_V1__
class MoreReelsReq(BaseModel):
    count: int = 3

@app.post("/api/projects/{pid}/more_reels")
def api_generate_more_reels(pid: str, req: MoreReelsReq):
    st, pdir = find_project_dir(pid)
    if not pdir:
        raise HTTPException(404, "Proyecto no encontrado")
    meta = json.loads((pdir / "meta.json").read_text(encoding="utf-8"))
    if meta.get("kind") != "video":
        raise HTTPException(400, "Solo disponible para proyectos de video.")
    cnt = max(1, min(8, int(req.count or 1)))
    job_id = f"{pid}__extra_{int(time.time()) % 100000}"
    work = DATA_DIR / "en_proceso" / job_id
    work.mkdir(parents=True, exist_ok=True)
    orig_name = meta.get("name") or meta.get("title") or pid
    job_meta = dict(meta)
    job_meta.update({
        "id": job_id,
        "parent_pid": pid,
        "name": f"{orig_name} (+{cnt} reels extra)",
        "status": "en_proceso",
        "progress": 3,
        "started_at": time.time(),
        "eta_sec": None,
        "elapsed_sec": 0,
        "outputs": [],
        "log": f"Preparando {cnt} reels extra (tus {len(meta.get('outputs') or [])} entregados siguen intactos)...",
    })
    (work / "meta.json").write_text(json.dumps(job_meta, indent=2, ensure_ascii=False), encoding="utf-8")
    from engine import generate_more_reels as _gen_more
    threading.Thread(target=_gen_more, args=(pid, cnt, job_id), daemon=True).start()
    return {"ok": True, "count": cnt, "job_id": job_id, "status": "en_proceso"}

# __CANCEL_API_V153_START__
from engine import request_cancel_project, is_project_running, finalize_cancelled_project

class CancelReq(BaseModel):
    action: Optional[str] = None

@app.post("/api/projects/{pid}/cancel")
def cancel_project(pid: str, req: Optional[CancelReq] = None):
    action = req.action if req else None
    st, pdir = find_project_dir(pid)
    if not pdir and "_v152_find_project_dir" in globals():
        st, pdir = _v152_find_project_dir(pid)
    if not pdir:
        raise HTTPException(404, "Proyecto no encontrado.")

    if st == "pendientes":
        shutil.rmtree(pdir, ignore_errors=True)
        return {"ok": True, "pid": pid, "state": "deleted", "from": "pendientes"}

    if st == "en_proceso":
        mode = "delete" if action == "delete" else "return"
        info = request_cancel_project(pid, action=mode)
        if info.get("running"):
            mf = pdir / "meta.json"
            if mf.exists():
                try:
                    m = json.loads(mf.read_text(encoding="utf-8"))
                    m["log"] = "⏹️ Cancelando proceso..."
                    mf.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass
            deadline = time.time() + 3.0
            while is_project_running(pid) and time.time() < deadline:
                time.sleep(0.15)
        if not is_project_running(pid) and pdir.exists():
            mf = pdir / "meta.json"
            meta = {"id": pid}
            if mf.exists():
                try:
                    meta = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    meta = {"id": pid}
            state = finalize_cancelled_project(pid, pdir, meta, action=mode)
            return {"ok": True, "pid": pid, "state": state, "from": "en_proceso"}
        return {"ok": True, "pid": pid, "state": "cancelling", "from": "en_proceso", **info}

    if action == "delete":
        shutil.rmtree(pdir, ignore_errors=True)
        return {"ok": True, "pid": pid, "state": "deleted", "from": st}
    return {"ok": True, "pid": pid, "state": "noop", "from": st}
# __CANCEL_API_V153_END__

@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    st, pdir = find_project_dir(pid)
    if st == "en_proceso":
        request_cancel_project(pid, action="delete")
        deadline = time.time() + 2.5
        while is_project_running(pid) and time.time() < deadline:
            time.sleep(0.12)
    if pdir and pdir.exists():
        shutil.rmtree(pdir, ignore_errors=True)
    return {"deleted": pid}

@app.delete("/api/projects/{pid}/item/{item_name}")
def delete_item(pid: str, item_name: str):
    _, pdir = find_project_dir(pid)
    if not pdir: raise HTTPException(404, "No encontrado")
    meta = json.loads((pdir / "meta.json").read_text())
    meta["outputs"] = [o for o in meta.get("outputs", []) if o.get("id") != item_name and o.get("name") != item_name]
    gp = meta.get("grid_plan")
    if isinstance(gp, dict): gp["dump"] = [d for d in gp.get("dump", []) if d.get("name") != item_name]
    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    (pdir / "outputs" / item_name).unlink(missing_ok=True); (pdir / "outputs" / f"{item_name}.mp4").unlink(missing_ok=True)
    return {"ok": True}

@app.post("/api/projects/{pid}/rerender/{vid_id}")
def api_rerender(pid: str, vid_id: str, req: RerenderReq):
    try: return {"ok": True, "video": rerender_video_from_edl(pid, vid_id, req.edl)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/projects/{pid}/edit_photo/{photo_name}")
def api_edit_photo(pid: str, photo_name: str, req: EditPhotoReq):
    try: return {"ok": True, **edit_photo_output(pid, photo_name, rot_deg=req.rot_deg, crop_x=req.crop_x, preset=req.preset, intensity=req.intensity)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/projects/{pid}/apply_preset_all")
def api_apply_preset_all(pid: str, req: ApplyAllPresetReq):
    try: return {"ok": True, **apply_preset_to_grid(pid, preset=req.preset, intensity=req.intensity)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/projects/{pid}/update_grid")
def api_update_grid(pid: str, req: UpdateGridReq):
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists(): raise HTTPException(404, "Proyecto no encontrado")
    meta = json.loads((pdir / "meta.json").read_text())
    meta["grid_plan"] = {"izquierda": req.izquierda, "derecha": req.derecha, "dump": req.dump}
    (pdir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    return {"ok": True, "grid_plan": meta["grid_plan"]}

@app.get("/api/projects/{pid}/export_grid")
def api_export_grid(pid: str):
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists(): raise HTTPException(404, "Proyecto no encontrado")
    meta = json.loads((pdir / "meta.json").read_text())
    out_dir = pdir / "outputs"
    safe_name = re.sub(r"[^A-Za-z0-9_\-]+", "_", meta.get("name", pid)).strip("_") or pid
    export_items, gp = [], meta.get("grid_plan")
    if isinstance(gp, dict) and gp.get("izquierda") and gp.get("derecha"):
        izq = out_dir / gp["izquierda"]["name"]
        if izq.exists(): export_items.append((izq, f"01_IZQUIERDA_{izq.name}"))
        for i, d in enumerate(gp.get("dump", []), start=1):
            fp = out_dir / d["name"]
            if fp.exists(): export_items.append((fp, f"02_DUMP_{i:02d}_{'PORTADA_' if i==1 else ''}{fp.name}"))
        der = out_dir / gp["derecha"]["name"]
        if der.exists(): export_items.append((der, f"03_DERECHA_{der.name}"))
    else:
        for i, o in enumerate(meta.get("outputs", []), start=1):
            fp = out_dir / o["name"]
            if fp.exists(): export_items.append((fp, f"{i:02d}_{fp.name}"))
    if not export_items: raise HTTPException(404, "No hay fotos para exportar.")
    ready_dir = RAYCUE_DIR / "Listos_Para_Subir" / f"{safe_name}_Grid"
    try:
        if ready_dir.exists(): shutil.rmtree(ready_dir, ignore_errors=True)
        ready_dir.mkdir(parents=True, exist_ok=True)
        for src_f, arc_name in export_items: shutil.copy2(str(src_f), str(ready_dir / arc_name))
    except Exception: pass
    zip_path = pdir / f"{safe_name}_Grid_IG.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for src_f, arc_name in export_items: zf.write(str(src_f), arcname=f"{safe_name}_Grid/{arc_name}")
    return FileResponse(str(zip_path), filename=f"{safe_name}_Grid_IG.zip", media_type="application/zip")

# ====== SPOTIFY PREMIUM & MUSICA ======
@app.get("/api/spotify/status")
def api_sp_status():
    return get_spotify_status()

@app.post("/api/spotify/connect")
def api_sp_connect(req: SpotifyConnectReq):
    try: return {"ok": True, "auth_url": start_spotify_pkce(req.client_id)}
    except Exception as e: raise HTTPException(400, str(e))

@app.get("/api/spotify/callback")
def api_sp_callback(code: str = "", error: str = ""):
    if error or not code: return RedirectResponse("/?spotify=error")
    try:
        finish_spotify_callback(code)
        return RedirectResponse("/?spotify=ok")
    except Exception:
        return RedirectResponse("/?spotify=error")

@app.post("/api/spotify/sync")
def api_sp_sync():
    try: return {"ok": True, **sync_liked_tracks()}
    except Exception as e: raise HTTPException(500, str(e))

@app.get("/api/spotify/tracks")
def api_sp_tracks(vibe: str = "", q: str = ""):
    return {"tracks": get_library_tracks(vibe=vibe, q=q)}

@app.get("/api/spotify/recommend")
def api_sp_recommend(estilo: str = "", seed: int = 0):
    return {"track": recommend_track_for_style(estilo, seed_idx=seed)}

@app.get("/api/spotify/stream_audio")
def api_sp_stream_audio(title: str = "", artist: str = "", preview_url: str = "", duration_sec: float = 0.0):
    if not title:
        raise HTTPException(400, "Falta el titulo de la cancion.")
    try:
        mp3 = get_or_cache_song_mp3(title, artist, preview_url=preview_url, duration_sec=duration_sec)
        return FileResponse(str(mp3), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})  # __SPOTIFY_NOCACHE_V2__
    except Exception as e:
        raise HTTPException(500, str(e))

@app.get("/api/spotify/preview")
def api_sp_preview(title: str = "", artist: str = ""):
    return resolve_itunes_preview(title, artist)

def _resolve_allowed_video(path: str) -> Path:
    import unicodedata
    raw = (path or "").strip()
    if not raw:
        raise HTTPException(400, "Ruta vacia.")
    p = None
    for cand in (raw, unicodedata.normalize("NFC", raw), unicodedata.normalize("NFD", raw)):
        try:
            cp = Path(cand).expanduser().resolve()
            if cp.exists() and cp.is_file():
                p = cp
                break
        except Exception:
            continue
    if p is None:
        raise HTTPException(404, "Archivo de video no encontrado (verifica que el disco o carpeta siga conectado).")
    video_exts = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".mpg", ".mpeg", ".3gp", ".insv"}
    if p.suffix.lower() not in video_exts:
        raise HTTPException(403, "El archivo no es un video permitido.")
    allowed = []
    for base in (RAYCUE_DIR, DATA_DIR, Path.home(), Path("/Volumes")):
        try:
            allowed.append(base.resolve())
        except Exception:
            pass
    try:
        for rt in _get_browse_roots():
            rp = rt.get("path")
            if rp:
                allowed.append(Path(rp).resolve())
    except Exception:
        pass
    if not any(p == base or base in p.parents for base in allowed):
        raise HTTPException(403, "Ruta fuera de carpetas permitidas.")
    return p

@app.get("/api/clip_preview")
def api_clip_preview(path: str):
    p = _resolve_allowed_video(path)
    media_type = "video/mp4" if p.suffix.lower() in {".mp4", ".m4v"} else "video/quicktime"
    return FileResponse(str(p), media_type=media_type)

@app.get("/api/clip_proxy")
def api_clip_proxy(path: str):
    import hashlib
    from engine import run_cmd
    p = _resolve_allowed_video(path)
    st = p.stat()
    key = hashlib.md5(f"{p}_{st.st_mtime}_{st.st_size}".encode("utf-8")).hexdigest()[:16]
    pdir = DATA_DIR / "proxies"
    pdir.mkdir(parents=True, exist_ok=True)
    proxy_mp4 = pdir / f"prev_{key}.mp4"
    if not proxy_mp4.exists() or proxy_mp4.stat().st_size < 10000:
        tmp_mp4 = pdir / f"tmp_{key}.mp4"
        run_cmd([
            "ffmpeg", "-y", "-i", str(p),
            "-vf", "scale=-2:720", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:v", "h264_videotoolbox", "-b:v", "3M",
            "-c:a", "aac", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", str(tmp_mp4)
        ])
        if tmp_mp4.exists() and tmp_mp4.stat().st_size > 10000:
            tmp_mp4.replace(proxy_mp4)
        else:
            tmp_mp4.unlink(missing_ok=True)
            raise HTTPException(500, "No se pudo generar la vista rapida del clip.")
    return FileResponse(str(proxy_mp4), media_type="video/mp4")

# ====== 4TA PESTANA: MESA DE EDICION ======
@app.get("/api/mesa/delivered_projects")
def api_mesa_delivered_projects():
    return {"projects": list_delivered_video_projects()}

@app.get("/api/mesa/delivered_clips/{pid}")
def api_mesa_delivered_clips(pid: str, refresh: bool = False):
    try: return {"ok": True, **get_delivered_project_clips(pid, force_refresh=refresh)}
    except Exception as e: raise HTTPException(500, str(e))

@app.get("/api/mesa")
def api_mesa_list():
    return {"items": list_mesa_items()}

@app.post("/api/mesa/from_delivered/{pid}/{vid_id}")
def api_mesa_add(pid: str, vid_id: str):
    try: return {"ok": True, "item": send_video_to_mesa(pid, vid_id)}
    except Exception as e: raise HTTPException(500, str(e))

@app.delete("/api/mesa/{mid}")
def api_mesa_delete(mid: str):
    delete_mesa_item(mid); return {"ok": True}

@app.post("/api/mesa/{mid}/render")
def api_mesa_render(mid: str, req: MesaRenderReq):
    try:
        updates = {k: v for k, v in req.dict().items() if v is not None}
        return {"ok": True, "item": render_mesa_video(mid, updates=updates, include_music=True)}
    except Exception as e: raise HTTPException(500, str(e))


# __LIVE_PREVIEW_API_V1__
@app.post("/api/mesa/{mid}/preview_live")
def api_mesa_preview_live(mid: str, req: MesaRenderReq):
    try:
        from mesa_engine import render_mesa_live_preview
        updates = {k: v for k, v in req.dict().items() if v is not None}
        info = render_mesa_live_preview(mid, updates=updates)
        return {"ok": True, **info}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/sync_beat")
def api_mesa_sync_beat(mid: str, req: MesaRenderReq):
    try:
        updates = {k: v for k, v in req.dict().items() if v is not None}
        return {"ok": True, "item": sync_mesa_to_beat(mid, updates=updates, beat_mode=req.beat_mode)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/voiceover")
async def api_mesa_voiceover(mid: str, file: UploadFile = File(...), script: str = Form("")):
    try:
        mdir = DATA_DIR / "mesa_edicion" / mid
        if not mdir.exists(): raise HTTPException(404, "No encontrado en Mesa")
        ext = os.path.splitext(file.filename or "vo.webm")[1] or ".webm"
        raw = mdir / f"raw_vo_{int(time.time())}{ext}"
        with raw.open("wb") as out: shutil.copyfileobj(file.file, out)
        res = process_mesa_voiceover(mid, raw, script_text=script)
        raw.unlink(missing_ok=True)
        return {"ok": True, **res}
    except Exception as e: raise HTTPException(500, str(e))


# __STEP5_LYRICS_API_V1__
class MesaLyricsReq(BaseModel):
    music: Optional[dict] = None
    edl: Optional[list] = None
    text_overlays: Optional[list] = None
    total_dur: Optional[float] = None
    style: Optional[str] = "ig_sans"
    color: Optional[str] = "#FDE047"

@app.post("/api/mesa/{mid}/lyrics")
def api_mesa_generate_lyrics(mid: str, req: Optional[MesaLyricsReq] = None):
    from mesa_engine import generate_mesa_lyrics
    payload = {}
    if req is not None:
        payload = req.model_dump() if hasattr(req, "model_dump") else req.dict()
    try:
        return generate_mesa_lyrics(mid, payload)
    except ValueError as ve:
        raise HTTPException(400, str(ve))
    except FileNotFoundError as fe:
        raise HTTPException(404, str(fe))
    except Exception as e:
        raise HTTPException(500, f"Error generando lyrics: {e}")


# __STEP4_PHOTO_API_V1__
@app.post("/api/mesa/{mid}/photo_overlay")
async def api_mesa_upload_photo_overlay(mid: str, file: UploadFile = File(...)):
    import uuid as _u4
    from mesa_engine import _convert_uploaded_photo_to_png
    mdir = DATA_DIR / "mesa_edicion" / mid
    if not mdir.exists():
        raise HTTPException(404, "Proyecto no encontrado en Mesa")
    ph_dir = mdir / "photo_overlays"
    ph_dir.mkdir(parents=True, exist_ok=True)
    raw_name = Path(file.filename or "foto.png").name
    ext = Path(raw_name).suffix.lower() or ".png"
    uid = _u4.uuid4().hex[:10]
    tmp_raw = ph_dir / f"raw_{uid}{ext}"
    final_png = ph_dir / f"ph_{uid}.png"
    try:
        data = await file.read()
        if not data:
            raise HTTPException(400, "Archivo vacío.")
        tmp_raw.write_bytes(data)
        _convert_uploaded_photo_to_png(tmp_raw, final_png)
    finally:
        tmp_raw.unlink(missing_ok=True)

    return {
        "ok": True,
        "photo": {
            "id": f"ph_{uid}",
            "name": raw_name,
            "file": final_png.name,
            "url": f"/media/mesa_edicion/{mid}/photo_overlays/{final_png.name}?t={int(time.time()*1000)}",
            "start": 0.0,
            "end": 3.0,
            "x": 50,
            "y": 50,
            "scale": 42,
            "opacity": 100,
            "radius": 16,
            "rotation": 0,
        },
    }

@app.delete("/api/mesa/{mid}/photo_overlay/{pid}")
def api_mesa_delete_photo_overlay(mid: str, pid: str):
    mdir = DATA_DIR / "mesa_edicion" / mid
    ph_dir = mdir / "photo_overlays"
    for cand in (ph_dir / f"{pid}.png", ph_dir / pid):
        if cand.exists() and cand.is_file():
            cand.unlink(missing_ok=True)
    return {"ok": True}

@app.delete("/api/mesa/{mid}/voiceover")
def api_mesa_delete_vo(mid: str):
    try: return {"ok": True, "item": remove_mesa_voiceover(mid)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/save")
def api_mesa_save(mid: str, req: MesaRenderReq):
    try:
        updates = {k: v for k, v in req.dict().items() if v is not None}
        return {"ok": True, "item": save_mesa_draft(mid, updates=updates)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/jarvis")
def api_mesa_jarvis(mid: str, req: MesaRenderReq):
    try:
        updates = {k: v for k, v in req.dict().items() if v is not None}
        return {"ok": True, "item": jarvis_auto_edit(mid, updates=updates)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/jarvis_clear")
def api_mesa_jarvis_clear(mid: str):
    try: return {"ok": True, "item": clear_jarvis_proposal(mid)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/jarvis_dismiss")
def api_mesa_jarvis_dismiss(mid: str):
    try: return {"ok": True, "item": dismiss_jarvis_banner(mid)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/jarvis_taste/reset")
def api_mesa_jarvis_reset():
    return reset_jarvis_taste()

class FontBanReq(BaseModel):
    style_id: str

@app.post("/api/mesa/fonts/ban")
def api_mesa_font_ban(req: FontBanReq):
    return ban_font_permanently(req.style_id)


# __FONTBOOK_API_V1__
@app.get("/api/fonts/system")
def api_list_system_fonts(refresh: bool = False):
    from mesa_engine import list_system_fonts
    return {"ok": True, "fonts": list_system_fonts(force_refresh=refresh)}

@app.get("/api/fonts/system/{font_id}")
def api_get_system_font_file(font_id: str):
    from mesa_engine import resolve_system_font_path
    fp = resolve_system_font_path(font_id)
    if not fp or not fp.exists():
        raise HTTPException(404, "Fuente no encontrada.")
    mime = "font/otf" if fp.suffix.lower() == ".otf" else "font/ttf"
    return FileResponse(str(fp), media_type=mime, headers={"Cache-Control": "public, max-age=86400"})

@app.post("/api/mesa/{mid}/jarvis_rate")
def api_mesa_jarvis_rate(mid: str, req: JarvisRateReq):
    try: return {"ok": True, **rate_jarvis_proposal(mid, rating=req.rating, note=req.note)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/delivered_clips/{pid}/scan_wildlife")
def api_mesa_scan_wildlife(pid: str):
    try: return {"ok": True, **scan_project_wildlife(pid)}
    except Exception as e: raise HTTPException(500, str(e))

class ThumbFrameReq(BaseModel):
    time: float = 0.5

class ThumbRenderReq(BaseModel):
    thumbnail: dict

@app.post("/api/mesa/{mid}/thumbnail/frame")
def api_mesa_thumb_frame(mid: str, req: ThumbFrameReq):
    try: return {"ok": True, **extract_mesa_thumb_frame(mid, ts=req.time)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/thumbnail/render")
def api_mesa_thumb_render(mid: str, req: ThumbRenderReq):
    try: return {"ok": True, **render_mesa_thumbnail(mid, thumb_cfg=req.thumbnail)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/mesa/{mid}/mark_ready")
def api_mesa_ready(mid: str, req: MarkReadyReq):
    try:
        d = req.dict()
        mode = d.pop("export_mode", "with_music")
        updates = {k: v for k, v in d.items() if v is not None}
        return {"ok": True, "item": mark_mesa_ready(mid, export_mode=mode, updates=updates or None)}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/api/studio/clean_voiceover")
async def api_clean_voiceover(file: UploadFile = File(...)):
    sdir = DATA_DIR / "studio_lab"; sdir.mkdir(exist_ok=True)
    raw = sdir / f"raw_{int(time.time())}_{file.filename}"
    with raw.open("wb") as out: shutil.copyfileobj(file.file, out)
    res = clean_voiceover_audio(raw, sdir); raw.unlink(missing_ok=True)
    url = f"/media/studio_lab/{res['cleaned_file']}" if res["cleaned_file"] else ""
    return {"ok": bool(url), "url": url, "transcript": res["transcript"]}


# ====== AUDIOS VIRALES (IG / TIKTOK MX + GLOBAL) ======
from fastapi.responses import FileResponse as _ViralFileResponse
from viral_audio_engine import (
    VIRAL_AUDIO_DIR,
    ensure_viral_audio_cached,
    get_mesa_project_tags,
    get_viral_audios,
    refresh_viral_audios,
)

class ViralPrepareReq(BaseModel):
    id: str = ""
    title: str = ""
    artist: str = ""
    source_url: str = ""
    kind: str = "cancion"
    preview_url: str = ""
    yt_query: str = ""

@app.get("/api/viral/audios")
def api_viral_audios(tags: str = "", kind: str = "all", region: str = "all", q: str = "", force: bool = False):
    try:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        return {"ok": True, **get_viral_audios(tags=tag_list, kind=kind, region=region, q=q, force=force)}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/api/viral/refresh")
def api_viral_refresh(tags: str = "", kind: str = "all", region: str = "all", q: str = ""):
    try:
        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        return {"ok": True, **get_viral_audios(tags=tag_list, kind=kind, region=region, q=q, force=True)}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/api/viral/prepare")
def api_viral_prepare(req: ViralPrepareReq):
    try:
        return {
            "ok": True,
            **ensure_viral_audio_cached(
                vid=req.id, title=req.title, artist=req.artist,
                source_url=req.source_url, kind=req.kind, preview_url=req.preview_url, yt_query=req.yt_query,
            ),
        }
    except Exception as e:
        raise HTTPException(500, str(e))

@app.get("/api/viral/audio/{vid}")
def api_viral_audio_file(vid: str):
    safe = "".join(ch for ch in vid if ch.isalnum() or ch in "_-")
    p = VIRAL_AUDIO_DIR / f"{safe}.mp3"
    if not p.exists():
        res = ensure_viral_audio_cached(vid=safe)
        p = Path(res["path"])
    if not p.exists():
        raise HTTPException(404, "Audio viral no encontrado en cache.")
    return _ViralFileResponse(str(p), media_type="audio/mpeg", filename=f"{safe}.mp3")

@app.get("/api/viral/mesa_tags/{mid}")
def api_viral_mesa_tags(mid: str):
    return {"ok": True, "tags": get_mesa_project_tags(mid)}


# ====== VIRAL IMPORT URL (IG / TIKTOK / YT) ======
from viral_audio_engine import delete_custom_viral, import_viral_from_url

class ViralImportUrlReq(BaseModel):
    url: str
    title: str = ""
    kind: str = "hablado"
    region: str = "MX"

@app.post("/api/viral/import_url")
def api_viral_import_url(req: ViralImportUrlReq):
    try:
        return {"ok": True, **import_viral_from_url(req.url, title=req.title, kind=req.kind, region=req.region)}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.delete("/api/viral/custom/{vid}")
def api_viral_delete_custom(vid: str):
    return {"ok": True, "deleted": delete_custom_viral(vid)}


# ====== SISTEMA PORTABLE: HARDWARE + FINDER NATIVO + DIAGNOSTICO ======
from fastapi import Request as _DiagRequest
from system_env import (
    APP_VERSION,
    build_diagnostics_report,
    get_export_dir,
    get_hardware_profile,
    log_app_error,
    pick_folder_native_mac,
)

@app.middleware("http")
async def _log_server_errors_mw(request: _DiagRequest, call_next):
    try:
        resp = await call_next(request)
        if resp.status_code >= 500:
            log_app_error(f"HTTP {resp.status_code}", f"{request.method} {request.url.path}")
        return resp
    except Exception as exc:
        log_app_error("EXCEPTION", f"{request.method} {request.url.path} -> {type(exc).__name__}: {exc}")
        raise

class DiagReportReq(BaseModel):
    js_errors: Optional[List[str]] = []

@app.get("/api/system/info")
def api_system_info():
    return {"ok": True, **get_hardware_profile()}

@app.post("/api/system/pick_folder")
def api_system_pick_folder():
    res = pick_folder_native_mac()
    if res.get("ok") and not res.get("cancelled") and res.get("path"):
        try:
            vc, pc, sc = fast_folder_counts(Path(res["path"]))
            res.update({"videos": vc, "photos": pc, "subfolders": sc})
        except Exception:
            pass
    return res

@app.post("/api/system/diagnostics")
def api_system_diagnostics(req: DiagReportReq = None):
    errs = (req.js_errors if req and req.js_errors else [])
    return build_diagnostics_report(js_errors=errs)

@app.get("/api/system/diagnostics")
def api_system_diagnostics_get():
    return build_diagnostics_report(js_errors=[])


# ====== ASISTENTE PRIMER ARRANQUE (LIGHT / COMPLETA) + DESINSTALADOR ======
from setup_engine import (
    check_permissions_status,
    get_install_progress,
    get_setup_status,
    start_tier_install,
    trigger_clean_uninstall,
)

class SetupInstallReq(BaseModel):
    tier: str = "full"

class UninstallReq(BaseModel):
    confirm_text: str = ""

@app.get("/api/setup/status")
def api_setup_status():
    return get_setup_status()

@app.get("/api/setup/permissions")
def api_setup_permissions():
    return {"ok": True, "permissions": check_permissions_status()}

@app.post("/api/setup/install")
def api_setup_install(req: SetupInstallReq):
    try:
        return start_tier_install(req.tier)
    except Exception as e:
        raise HTTPException(400, str(e))

@app.get("/api/setup/progress")
def api_setup_progress():
    return {"ok": True, **get_install_progress()}

@app.post("/api/system/uninstall")
def api_system_uninstall(req: UninstallReq):
    try:
        return trigger_clean_uninstall(req.confirm_text)
    except Exception as e:
        raise HTTPException(400, str(e))


# ====== BLOQUE 3: PUENTE VENTANA NATIVA + CAMBIO DE CUENTA SPOTIFY ======
class OpenExternalReq(BaseModel):
    url: str

@app.post("/api/system/open_external")
def api_system_open_external(req: OpenExternalReq):
    u = (req.url or "").strip()
    if not (u.startswith("https://") or u.startswith("http://")):
        raise HTTPException(400, "URL inválida.")
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", u], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            import webbrowser as _wb
            _wb.open(u)
        return {"ok": True}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/api/spotify/disconnect")
def api_spotify_disconnect():
    try:
        from spotify_engine import SPOTIFY_CFG_PATH, SPOTIFY_CACHE_PATH
        for p in (SPOTIFY_CFG_PATH, SPOTIFY_CACHE_PATH):
            if p.exists():
                p.unlink(missing_ok=True)
        (SPOTIFY_CFG_PATH.parent / '.spotify_user_disconnected').write_text('1', encoding='utf-8')
        return {"ok": True}
    except Exception as e:
        raise HTTPException(500, str(e))

# ====== ACTUALIZACIONES POR GITHUB (V1.5) ======
from updater_engine import (
    apply_github_update,
    check_remote_update,
    get_local_version_info,
    set_repo_url,
)

class UpdateRepoReq(BaseModel):
    repo_url: str = ""

@app.get("/api/update/status")
def api_update_status():
    return {"ok": True, "local": get_local_version_info(), "remote": check_remote_update()}

@app.post("/api/update/repo")
def api_update_repo(req: UpdateRepoReq):
    try:
        return {"ok": True, "local": set_repo_url(req.repo_url)}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/update/apply")
def api_update_apply():
    try:
        return apply_github_update()
    except Exception as e:
        raise HTTPException(500, str(e))
# __V152_ENDPOINTS_START__
_V152_PROC_TPL = "/api/projects/{pid}/process"

def _v152_find_project_dir(pid: str):
    if not pid or "/" in pid or "\\" in pid or ".." in pid:
        return None, None
    for bucket in ("pendientes", "en_proceso", "entregados", "error"):
        cand = DATA_DIR / bucket / pid
        if cand.exists() and cand.is_dir():
            return bucket, cand
    return None, None

@app.get("/api/v152/projects")
def api_v152_list_projects():
    items = []
    for bucket in ("pendientes", "en_proceso", "entregados", "error"):
        bdir = DATA_DIR / bucket
        if not bdir.exists():
            continue
        for pdir in sorted(bdir.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not pdir.is_dir():
                continue
            mf = pdir / "meta.json"
            meta = dict()
            if mf.exists():
                try:
                    meta = json.loads(mf.read_text(encoding="utf-8"))
                except Exception:
                    meta = dict()
            items.append({
                "id": str(meta.get("id") or pdir.name),
                "name": str(meta.get("name") or pdir.name),
                "status": str(meta.get("status") or bucket),
                "bucket": bucket,
                "log": str(meta.get("log") or ""),
                "progress": meta.get("progress", 0),
                "kind": str(meta.get("kind") or "video"),
            })
    return {"ok": True, "projects": items, "process_tpl": _V152_PROC_TPL}

@app.post("/api/v152/projects/{pid}/delete")
def api_v152_delete_project(pid: str):
    bucket, pdir = _v152_find_project_dir(pid)
    if not pdir:
        raise HTTPException(404, "Proyecto no encontrado.")
    if bucket == "en_proceso":
        request_cancel_project(pid, action="delete")
        deadline = time.time() + 2.5
        while is_project_running(pid) and time.time() < deadline:
            time.sleep(0.12)
    try:
        if pdir.exists():
            shutil.rmtree(pdir)
    except Exception as e:
        raise HTTPException(500, f"No se pudo eliminar el proyecto: {e}")
    return {"ok": True, "deleted": pid, "from": bucket}

@app.post("/api/v152/projects/{pid}/retry")
def api_v152_retry_project(pid: str):
    bucket, pdir = _v152_find_project_dir(pid)
    if not pdir:
        raise HTTPException(404, "Proyecto no encontrado.")
    if bucket == "en_proceso":
        request_cancel_project(pid, action="return")
        deadline = time.time() + 2.5
        while is_project_running(pid) and time.time() < deadline:
            time.sleep(0.12)
        bucket, pdir = _v152_find_project_dir(pid)
        if not pdir:
            raise HTTPException(404, "Proyecto no encontrado tras cancelar.")
    dst_dir = DATA_DIR / "pendientes" / pid
    dst_dir.parent.mkdir(parents=True, exist_ok=True)
    if pdir.resolve() != dst_dir.resolve():
        if dst_dir.exists():
            shutil.rmtree(dst_dir, ignore_errors=True)
        shutil.move(str(pdir), str(dst_dir))
    mf = dst_dir / "meta.json"
    meta = dict()
    if mf.exists():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            meta = dict()
    meta["id"] = pid
    meta["status"] = "pendientes"
    meta["progress"] = 0
    meta["log"] = "Listo para reintentar."
    mf.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "project": meta, "process_tpl": _V152_PROC_TPL}

@app.post("/api/update/restart")
def api_update_restart():
    import shlex, subprocess, tempfile
    bundle = None
    cur = Path(__file__).resolve()
    for parent in [cur] + list(cur.parents):
        if parent.suffix == ".app" and parent.exists():
            bundle = parent
            break
    if not bundle:
        return {"ok": True, "auto_restarted": False, "message": "Actualizado. Reinicia el servidor local para aplicar."}
    lines = [
        "#!/bin/bash",
        "sleep 1.2",
        f"kill -9 {os.getpid()} 2>/dev/null || true",
        "pkill -9 -f 'desktop_launcher.py' 2>/dev/null || true",
        "pkill -9 -f 'uvicorn app:app' 2>/dev/null || true",
        "sleep 0.7",
        f"open -n {shlex.quote(str(bundle))} >/dev/null 2>&1 || true",
        'rm -f "$0" 2>/dev/null || true',
    ]
    sp = Path(tempfile.gettempdir()) / f"contentapp_restart_{os.getpid()}.sh"
    sp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(sp, 0o755)
    subprocess.Popen(["/bin/bash", str(sp)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"ok": True, "auto_restarted": True, "message": "Reiniciando ContentApp..."}
# __V152_ENDPOINTS_END__



# __AUTO_RESUME_V155__
_AUTO_RESUME_LOCK = threading.Lock()
_AUTO_RESUME_DONE = False

def _auto_resume_interrupted_projects():
    global _AUTO_RESUME_DONE
    with _AUTO_RESUME_LOCK:
        if _AUTO_RESUME_DONE:
            return
        _AUTO_RESUME_DONE = True
    time.sleep(2.2)
    base = DATA_DIR / "en_proceso"
    if not base.exists():
        return
    for pdir in sorted(base.iterdir()):
        if not pdir.is_dir():
            continue
        mf = pdir / "meta.json"
        if not mf.exists():
            continue
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            continue
        st = str(meta.get("status") or "").lower()
        log = str(meta.get("log") or "").lower()
        pct = int(meta.get("progress") or 0)
        if "error" in st or log.startswith("error:") or pct >= 100:
            continue
        pid = str(meta.get("id") or pdir.name)
        kind = str(meta.get("kind") or "video")
        mode = str(meta.get("mode") or ("completo" if kind == "video" else "grid"))
        try:
            dest = DATA_DIR / "pendientes" / pid
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            shutil.rmtree(pdir / "outputs", ignore_errors=True)
            meta.update({
                "status": "pendientes",
                "progress": 0,
                "started_at": None,
                "eta_sec": None,
                "log": "♻️ Reanudando automáticamente tras actualización/reinicio...",
            })
            mf.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
            shutil.move(str(pdir), str(dest))
            fn = process_video_project if kind == "video" else process_photo_project
            threading.Thread(target=fn, args=(pid, mode), daemon=True).start()
        except Exception:
            pass

threading.Thread(target=_auto_resume_interrupted_projects, daemon=True).start()


# __V16_TEMPLATES_API_V1__
class TemplateSaveReq(BaseModel):
    id: str
    name: str
    tags: List[str] = []
    song_title: Optional[str] = ""
    song_artist: Optional[str] = ""
    song_start_sec: Optional[float] = 0.0
    text_overlays: Optional[List[dict]] = None

class TemplateGenReq(BaseModel):
    count: int = 3
    tag: Optional[str] = ""
    query: Optional[str] = ""

@app.get("/api/templates/status")
def api_templates_status():
    from templates_engine import get_templates_status
    return get_templates_status()

@app.post("/api/templates/analyze")
async def api_templates_analyze(file: UploadFile = File(...)):
    from templates_engine import start_analyze_job
    suffix = Path(file.filename or "ref.mp4").suffix or ".mp4"
    tmp_f = Path(tempfile.gettempdir()) / f"ca_tpl_upload_{int(time.time())}_{os.getpid()}{suffix}"
    try:
        with open(tmp_f, "wb") as out:
            shutil.copyfileobj(file.file, out)
        job = start_analyze_job(tmp_f, original_filename=file.filename or "Template.mp4")
        return {"ok": True, "job_id": job["id"], "job": job}
    except Exception as e:
        try:
            if tmp_f.exists():
                tmp_f.unlink()
        except Exception:
            pass
        raise HTTPException(500, f"Error subiendo video de referencia: {e}")

@app.get("/api/templates/analyze_job/{job_id}")
def api_templates_analyze_job(job_id: str):
    from templates_engine import get_analyze_job
    j = get_analyze_job(job_id)
    if not j:
        raise HTTPException(404, "Análisis no encontrado")
    return {"ok": True, "job": j}

@app.post("/api/templates/save")
def api_templates_save(req: TemplateSaveReq):
    from templates_engine import save_template_from_draft
    try:
        tpl = save_template_from_draft(req.dict())
        return {"ok": True, "template": tpl}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.delete("/api/templates/{tid}")
def api_templates_delete(tid: str):
    from templates_engine import delete_template
    return {"ok": True, "deleted": delete_template(tid)}

@app.get("/api/templates/audio/{tid}")
def api_templates_audio(tid: str, draft: int = 0):
    from templates_engine import get_audio_path
    p = get_audio_path(tid, is_draft=bool(draft))
    if not p or not p.exists():
        raise HTTPException(404, "Audio no encontrado")
    return FileResponse(str(p), media_type="audio/mpeg")

@app.post("/api/templates/generate")
def api_templates_generate(req: TemplateGenReq):
    from templates_engine import start_random_generation
    try:
        job = start_random_generation(req.count, tag=req.tag or '', query=req.query or '')
        return {"ok": True, "job": job}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.get("/api/templates/job/{job_id}")
def api_templates_job(job_id: str):
    from templates_engine import get_job
    j = get_job(job_id)
    if not j:
        raise HTTPException(404, "Proceso no encontrado")
    return {"ok": True, "job": j}

@app.get("/api/templates/video/{gid}")
def api_templates_video(gid: str):
    from templates_engine import get_generated_video_path
    p = get_generated_video_path(gid)
    if not p or not p.exists():
        raise HTTPException(404, "Video generado no encontrado")
    return FileResponse(str(p), media_type="video/mp4")

@app.delete("/api/templates/generated/{gid}")
def api_templates_delete_generated(gid: str):
    from templates_engine import delete_generated
    return {"ok": True, "deleted": delete_generated(gid)}


# __V16_TEMPLATES_API_V2__
class TemplateTrimReq(BaseModel):
    seconds: float = 1.0

class TemplateSendMesaReq(BaseModel):
    template_id: Optional[str] = ""
    generated_id: Optional[str] = ""

@app.post("/api/templates/{tid}/trim_tail")
def api_templates_trim_tail(tid: str, req: TemplateTrimReq):
    from templates_engine import trim_template_tail
    try:
        tpl = trim_template_tail(tid, seconds=req.seconds)
        return {"ok": True, "template": tpl}
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/templates/send_to_mesa")
def api_templates_send_to_mesa(req: TemplateSendMesaReq):
    from templates_engine import send_template_to_mesa
    try:
        item = send_template_to_mesa(template_id=req.template_id or "", generated_id=req.generated_id or "")
        return {"ok": True, "item": item}
    except Exception as e:
        raise HTTPException(400, str(e))


# __V16_TEMPLATES_API_V3__
@app.get("/api/templates/drafts")
def api_templates_list_drafts():
    from templates_engine import list_ready_drafts, list_queue_jobs
    return {"ok": True, "ready_drafts": list_ready_drafts(), "queue_jobs": list_queue_jobs()}

@app.delete("/api/templates/drafts/{tid}")
def api_templates_discard_draft(tid: str):
    from templates_engine import discard_draft
    return {"ok": True, "deleted": discard_draft(tid)}

@app.post("/api/templates/queue/{job_id}/dismiss")
def api_templates_dismiss_queue_job(job_id: str):
    from templates_engine import dismiss_queue_job
    return {"ok": True, "dismissed": dismiss_queue_job(job_id)}


# __V16_TEMPLATES_API_V4__
@app.post("/api/templates/job/{job_id}/cancel")
def api_templates_cancel_job(job_id: str):
    from templates_engine import cancel_generation_job
    return {"ok": True, "job": cancel_generation_job(job_id)}


# __V16_TEMPLATES_CLOUD_API_V1__
class TemplateCloudPublishReq(BaseModel):
    ids: Optional[List[str]] = None

@app.post("/api/templates/cloud/sync")
def api_templates_cloud_sync():
    from templates_engine import sync_cloud_templates
    return sync_cloud_templates(force=True)

@app.post("/api/templates/cloud/publish")
def api_templates_cloud_publish(req: Optional[TemplateCloudPublishReq] = None):
    from templates_engine import publish_to_cloud
    try:
        ids = req.ids if req else None
        return publish_to_cloud(template_ids=ids)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except Exception as e:
        raise HTTPException(400, str(e))

@app.post("/api/templates/cloud/unpublish/{tid}")
def api_templates_cloud_unpublish(tid: str):
    from templates_engine import unpublish_from_cloud
    try:
        return unpublish_from_cloud(tid, keep_local=True)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except Exception as e:
        raise HTTPException(400, str(e))
