import socket
import json, os, shlex, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path

import engine
from system_env import (
    get_ollama_base_url,
    urlopen_local,
    APP_NAME,
    APP_VERSION,
    get_app_dir,
    get_data_dir,
    get_export_dir,
    get_hardware_profile,
    is_portable_mode,
    load_app_config,
    log_app_error,
    save_app_config,
)

TIERS = {
    "full": {
        "id": "full",
        "label": "Versión Completa",
        "models": ["qwen2.5vl:7b", "qwen2.5:7b"],
        "vision_model": "qwen2.5vl:7b",
        "plan_model": "qwen2.5:7b",
        "min_disk_gb": 11.0,
        "approx_download_gb": 9.8,
        "features": "Videos + Mesa + Jarvis + Audios Virales + Fotos/Grid/Upscaler + Vlogs/Whisper",
    },
    "light": {
        "id": "light",
        "label": "Versión Light",
        "models": ["qwen2.5vl:3b", "qwen2.5:3b"],
        "vision_model": "qwen2.5vl:3b",
        "plan_model": "qwen2.5:3b",
        "min_disk_gb": 4.5,
        "approx_download_gb": 4.2,
        "features": "Videos + Mesa de Edición + Jarvis + Audios Virales (sin Fotos/Upscaler ni Vlogs)",
    },
}

_INSTALL_LOCK = threading.Lock()
_INSTALL_STATE = {
    "running": False,
    "done": False,
    "error": "",
    "tier": "",
    "percent": 0.0,
    "current_model": "",
    "step_text": "",
    "downloaded_mb": 0.0,
    "total_mb": 0.0,
    "eta_sec": None,
    "started_at": 0.0,
}


def _ollama_host() -> str:
    return get_ollama_base_url()


def _pick_free_ollama_port(start: int = 11435) -> int:
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return start


def _list_ollama_models() -> tuple:
    try:
        req = urllib.request.Request(f"{_ollama_host()}/api/tags", headers={"Accept": "application/json"})
        with urlopen_local(req, timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", errors="ignore"))
        names = [m.get("name", "") for m in (d.get("models") or []) if isinstance(m, dict) and m.get("name")]
        return True, names
    except Exception:
        return False, []


def _find_ollama_bin() -> str:
    app_dir = get_app_dir()
    res_dir = app_dir.parent
    cands = [
        res_dir / "ollama" / "ollama",
        res_dir / "bin" / "ollama",
        app_dir / "bin" / "ollama",
        Path(sys.executable).parent / "ollama",
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
        Path("/usr/local/bin/ollama"),
        Path("/opt/homebrew/bin/ollama"),
    ]
    w = shutil.which("ollama")
    if w:
        cands.append(Path(w))
    for p in cands:
        try:
            if p and p.exists() and p.is_file() and os.access(str(p), os.X_OK):
                return str(p)
        except OSError:
            continue
    return ""


def _ensure_ollama_running() -> tuple:
    ok, _ = _list_ollama_models()
    if ok:
        return True, ""
    ol_bin = _find_ollama_bin()
    if not ol_bin:
        return False, "No se encontró el binario de Ollama dentro de la app."
    env = dict(os.environ)
    cur_host = (os.environ.get("OLLAMA_HOST") or "").strip()
    target_port = None
    if cur_host and ":" in cur_host:
        try:
            cand_p = int(cur_host.rsplit(":", 1)[1].strip("/"))
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as _s:
                if _s.connect_ex(("127.0.0.1", cand_p)) != 0:
                    target_port = cand_p
        except Exception:
            pass
    if target_port is None:
        target_port = _pick_free_ollama_port(11435)
    os.environ["OLLAMA_HOST"] = f"127.0.0.1:{target_port}"
    env["OLLAMA_HOST"] = os.environ["OLLAMA_HOST"]
    ol_parent = str(Path(ol_bin).parent)
    env["PATH"] = os.pathsep.join([ol_parent, env.get("PATH", "")])
    if is_portable_mode() or not env.get("OLLAMA_MODELS"):
        mdir = get_data_dir() / "ollama_models"
        mdir.mkdir(parents=True, exist_ok=True)
        env["OLLAMA_MODELS"] = str(mdir)
    log_path = get_data_dir() / "ollama.log"
    try:
        log_fh = log_path.open("w", encoding="utf-8")
        proc = subprocess.Popen(
            [ol_bin, "serve"],
            cwd=ol_parent,
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except Exception as e:
        log_app_error("ollama_serve", str(e))
        return False, f"Error lanzando Ollama ({ol_bin}): {e}"
    for _ in range(30):
        time.sleep(0.5)
        ok, _ = _list_ollama_models()
        if ok:
            return True, ""
        if proc.poll() is not None:
            break
    tail = ""
    try:
        lines = [l.strip() for l in log_path.read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
        tail = " | ".join(lines[-3:])[:260]
    except Exception:
        pass
    msg = f"Ollama no respondió ({ol_bin})." + (f" Detalle: {tail}" if tail else "")
    log_app_error("ollama_serve", msg)
    return False, msg


def _dir_size_gb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    try:
        for root, _, files in os.walk(path):
            for fn in files:
                try:
                    total += (Path(root) / fn).stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return round(total / (1024 ** 3), 2)


def _check_folder_rw(p: Path) -> bool:
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".contentapp_perm_check"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def _check_desktop_readable() -> bool:
    desk = Path.home() / "Desktop"
    try:
        if not desk.exists():
            return True
        next(os.scandir(desk), None)
        return True
    except Exception:
        return False


def check_permissions_status() -> dict:
    hw = get_hardware_profile()
    data_ok = _check_folder_rw(get_data_dir())
    desk_ok = _check_desktop_readable()
    folders_ok = bool(data_ok and desk_ok)

    free_gb = float(hw.get("disk_free_gb") or 0.0)
    min_needed = 4.5 if not hw.get("auto_full") else 11.0
    disk_ok = free_gb >= 4.5
    disk_full_ok = free_gb >= 11.0

    # Microfono: opcional, nunca bloquea
    mic_state = "optional"
    mic_detail = "Opcional (solo si grabas Voiceover en vivo desde el Teleprompter)."

    return {
        "folders": {
            "ok": folders_ok,
            "required": True,
            "label": "Permiso de Carpetas y Escritorio",
            "detail": "Acceso verificado para leer tus videos y guardar exportados." if folders_ok else "macOS bloqueó el acceso a Escritorio/Datos. Dale permiso en Ajustes del Sistema → Privacidad → Archivos y Carpetas.",
        },
        "disk": {
            "ok": disk_ok,
            "full_ok": disk_full_ok,
            "required": True,
            "free_gb": free_gb,
            "min_needed_gb": min_needed,
            "label": f"Espacio en Disco ({free_gb} GB libres)",
            "detail": (
                f"Espacio suficiente ({free_gb} GB libres)."
                if disk_full_ok else
                (f"Tienes {free_gb} GB libres: alcanza perfecto para Versión Light (Completa pide ~11 GB)." if disk_ok else f"Solo tienes {free_gb} GB libres. Necesitas mínimo 4.5 GB para Light o 11 GB para Completa.")
            ),
        },
        "microphone": {
            "ok": True,
            "required": False,
            "state": mic_state,
            "label": "Micrófono (Opcional)",
            "detail": mic_detail,
        },
        "can_continue": bool(folders_ok and disk_ok),
    }


def _find_app_bundle_path() -> str:
    p = str(get_app_dir().resolve())
    idx = p.find(".app/Contents")
    if idx != -1:
        return p[:idx + 4]
    return ""


def get_setup_status() -> dict:
    hw = get_hardware_profile()
    perms = check_permissions_status()
    cfg = load_app_config()
    ol_ok, ol_models = _list_ollama_models()

    tier = cfg.get("tier") or hw["recommended_tier"]
    if tier not in TIERS:
        tier = hw["recommended_tier"]

    portable = is_portable_mode()
    setup_done = bool(cfg.get("setup_completed", False)) if portable else True
    needs_setup = bool(portable and not setup_done)

    # Revisar si modelos del tier elegido ya estan instalados
    req_models = TIERS[tier]["models"]
    installed_set = {m.split(":")[0] + ":" + (m.split(":")[1] if ":" in m else "latest") for m in ol_models}
    missing = [m for m in req_models if m not in installed_set and m not in ol_models]

    data_size = _dir_size_gb(get_data_dir())
    app_bundle = _find_app_bundle_path()

    return {
        "ok": True,
        "portable_mode": portable,
        "needs_setup": needs_setup,
        "setup_completed": setup_done,
        "tier": tier,
        "tiers": TIERS,
        "hardware": hw,
        "permissions": perms,
        "ollama_running": ol_ok,
        "installed_models": ol_models,
        "missing_models": missing,
        "data_size_gb": data_size,
        "app_bundle_path": app_bundle,
        "install_state": get_install_progress(),
    }


def get_install_progress() -> dict:
    with _INSTALL_LOCK:
        return dict(_INSTALL_STATE)


def _apply_tier_live(tier_id: str):
    t = TIERS[tier_id]
    save_app_config({
        "tier": tier_id,
        "vision_model": t["vision_model"],
        "plan_model": t["plan_model"],
        "setup_completed": True,
        "setup_version": APP_VERSION,
        "setup_at": time.time(),
    })
    engine.VISION_MODEL = t["vision_model"]
    engine.PLAN_MODEL = t["plan_model"]


def _pull_model_stream(model_name: str, model_idx: int, total_models: int):
    url = f"{_ollama_host()}/api/pull"
    body = json.dumps({"name": model_name, "stream": True}).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})

    base_pct = (model_idx / total_models) * 100.0
    span_pct = 100.0 / total_models
    t0 = time.time()

    with urlopen_local(req, timeout=3600) as resp:
        for raw_line in resp:
            if not raw_line:
                continue
            try:
                ev = json.loads(raw_line.decode("utf-8", errors="ignore"))
            except Exception:
                continue
            if ev.get("error"):
                raise RuntimeError(f"Ollama error bajando {model_name}: {ev['error']}")

            status = str(ev.get("status") or "descargando")
            completed = float(ev.get("completed") or 0)
            total = float(ev.get("total") or 0)

            frac = (completed / total) if total > 0 else (1.0 if status == "success" else 0.05)
            frac = max(0.0, min(1.0, frac))
            overall = round(min(99.5, base_pct + frac * span_pct), 1)

            eta = None
            elapsed = max(0.5, time.time() - t0)
            if total > 0 and completed > 1024 * 1024 and frac < 0.995:
                speed = completed / elapsed
                if speed > 1000:
                    eta = int((total - completed) / speed)

            with _INSTALL_LOCK:
                _INSTALL_STATE.update({
                    "current_model": model_name,
                    "step_text": f"Instalando cerebro IA ({model_idx + 1}/{total_models}): {model_name} — {status}",
                    "percent": overall,
                    "downloaded_mb": round(completed / (1024 * 1024), 1) if completed else 0.0,
                    "total_mb": round(total / (1024 * 1024), 1) if total else 0.0,
                    "eta_sec": eta,
                })


def _install_worker(tier_id: str):
    t = TIERS[tier_id]
    try:
        with _INSTALL_LOCK:
            _INSTALL_STATE.update({
                "running": True,
                "done": False,
                "error": "",
                "tier": tier_id,
                "percent": 3.0,
                "step_text": "Verificando motor local de IA (Ollama)...",
                "downloaded_mb": 0.0,
                "total_mb": 0.0,
                "eta_sec": None,
                "started_at": time.time(),
            })

        ol_started, ol_err = _ensure_ollama_running()
        if not ol_started:
            raise RuntimeError(ol_err or "No se pudo iniciar Ollama en esta Mac.")

        _, installed = _list_ollama_models()
        models = list(t["models"])
        to_pull = [m for m in models if m not in installed]

        if not to_pull:
            with _INSTALL_LOCK:
                _INSTALL_STATE.update({
                    "percent": 95.0,
                    "step_text": "Los modelos de IA ya estaban listos en tu Mac. Guardando configuración...",
                    "eta_sec": 1,
                })
            time.sleep(0.4)
        else:
            for idx, mname in enumerate(to_pull):
                _pull_model_stream(mname, idx, len(to_pull))

        _apply_tier_live(tier_id)
        with _INSTALL_LOCK:
            _INSTALL_STATE.update({
                "running": False,
                "done": True,
                "error": "",
                "percent": 100.0,
                "step_text": f"¡Listo! {t['label']} instalada y verificada.",
                "eta_sec": 0,
            })
    except Exception as e:
        log_app_error("setup_install", str(e))
        with _INSTALL_LOCK:
            _INSTALL_STATE.update({
                "running": False,
                "done": False,
                "error": str(e),
                "step_text": "Ocurrió un problema durante la instalación.",
                "eta_sec": None,
            })


def start_tier_install(tier_id: str) -> dict:
    if tier_id not in TIERS:
        raise ValueError("Versión inválida (usa 'full' o 'light').")
    perms = check_permissions_status()
    if not perms["can_continue"]:
        raise RuntimeError("Faltan permisos obligatorios de carpeta o espacio en disco antes de instalar.")
    if tier_id == "full" and not perms["disk"]["full_ok"]:
        raise RuntimeError(f"Espacio insuficiente para Versión Completa (tienes {perms['disk']['free_gb']} GB libres y se requieren ~11 GB). Elige Versión Light o libera espacio.")

    with _INSTALL_LOCK:
        if _INSTALL_STATE["running"]:
            return {"ok": True, "already_running": True, "state": dict(_INSTALL_STATE)}

    th = threading.Thread(target=_install_worker, args=(tier_id,), daemon=True)
    th.start()
    return {"ok": True, "started": True, "tier": tier_id}


def trigger_clean_uninstall(confirm_text: str) -> dict:
    if (confirm_text or "").strip().upper() != "DESINSTALAR":
        raise ValueError("Escribe exactamente DESINSTALAR para confirmar.")

    data_dir = get_data_dir().resolve()
    app_bundle = _find_app_bundle_path()
    freed_gb = _dir_size_gb(data_dir)

    # PROTECCION ABSOLUTA: En la Mac Mini de desarrollo (~/ContentApp + RAYCUE) NUNCA borramos tus archivos
    if not is_portable_mode():
        return {
            "ok": True,
            "simulated": True,
            "freed_gb": freed_gb,
            "message": (
                "🛡️ Protección Modo Desarrollo activa en tu Mac Mini (no se borró nada de ~/ContentApp ni de tu disco). "
                "Cuando instales el .dmg en la laptop de tu papá o de tus amigos, este botón eliminará por completo "
                "~/Library/Application Support/ContentApp (modelos IA + caché), temporales y mandará la app a la Papelera."
            ),
        }

    # Validacion de seguridad extrema antes de borrar cualquier ruta
    data_str = str(data_dir)
    if "ContentApp" not in data_str or data_dir in {Path("/"), Path.home(), Path("/Users")}:
        raise RuntimeError(f"Ruta bloqueada por seguridad: {data_str}")

    trash_cmd = ""
    if app_bundle and app_bundle.endswith(".app") and "ContentApp" in Path(app_bundle).name:
        q_app = shlex.quote(app_bundle)
        q_dst = shlex.quote(str(Path.home() / ".Trash" / f"{Path(app_bundle).stem}_{int(time.time())}.app"))
        trash_cmd = f'mv {q_app} {q_dst} 2>/dev/null || rm -rf {q_app}'

    q_data = shlex.quote(data_str)
    script = f"""#!/bin/bash
sleep 1.6
pkill -f "uvicorn app:app" 2>/dev/null || true
pkill -f "ContentApp" 2>/dev/null || true
pkill -f "{data_str}/ollama_models" 2>/dev/null || true
sleep 0.6
rm -rf {q_data}
rm -f /tmp/contentapp_*.log /tmp/contentapp_*.pid 2>/dev/null || true
{trash_cmd}
osascript -e 'display notification "ContentApp y todos sus modelos IA fueron eliminados por completo." with title "ContentApp desinstalado"' 2>/dev/null || true
rm -f "$0"
"""
    uninst_sh = Path(f"/tmp/contentapp_uninstall_{int(time.time())}.sh")
    uninst_sh.write_text(script, encoding="utf-8")
    os.chmod(uninst_sh, 0o700)

    subprocess.Popen(
        ["/bin/bash", str(uninst_sh)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {
        "ok": True,
        "simulated": False,
        "freed_gb": freed_gb,
        "message": f"🗑️ Desinstalando ContentApp y liberando ~{freed_gb} GB (modelos IA + datos). La app se cerrará sola en 2 segundos.",
    }

# __REAL_UNINSTALL_V15_START__
def _calc_path_bytes_v15(path: Path) -> int:
    total = 0
    try:
        if not path.exists():
            return 0
        if path.is_file() or path.is_symlink():
            return path.lstat().st_size
        for root, _, files in os.walk(path):
            for fn in files:
                try:
                    total += (Path(root) / fn).lstat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _find_installed_app_bundles_v15() -> list:
    bundles = []
    cur = Path(__file__).resolve()
    for parent in [cur] + list(cur.parents):
        if parent.suffix == ".app" and parent.exists():
            bundles.append(parent)
            break
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if base.exists():
            for cand in base.glob("ContentApp*.app"):
                if cand.exists() and cand not in bundles:
                    bundles.append(cand)
    return bundles


def perform_real_uninstall_v15() -> dict:
    import shlex, tempfile

    data_dir = get_data_dir()
    cache_dir = Path.home() / "Library" / "Caches" / "ContentApp"
    bundles = _find_installed_app_bundles_v15()

    total_bytes = _calc_path_bytes_v15(data_dir) + _calc_path_bytes_v15(cache_dir)
    for b in bundles:
        total_bytes += _calc_path_bytes_v15(b)
    freed_gb = round(total_bytes / (1024 ** 3), 2)

    lines = [
        "#!/bin/bash",
        "sleep 2.2",
        f"kill -9 {os.getpid()} 2>/dev/null || true",
        "pkill -9 -f 'desktop_launcher.py' 2>/dev/null || true",
        "pkill -9 -f 'uvicorn app:app' 2>/dev/null || true",
        "pkill -9 -f 'ContentApp v' 2>/dev/null || true",
        "pkill -9 -f 'Resources/ollama/ollama' 2>/dev/null || true",
        "sleep 0.6",
    ]
    if "RAYCUE" not in str(data_dir):
        lines.append(f"rm -rf {shlex.quote(str(data_dir))} 2>/dev/null || true")
    lines.append(f"rm -rf {shlex.quote(str(cache_dir))} 2>/dev/null || true")

    for b in bundles:
        bq = shlex.quote(str(b))
        lines.append(f"osascript -e 'tell application \"Finder\" to delete POSIX file \"{str(b)}\"' >/dev/null 2>&1 || true")
        lines.append(f"rm -rf {bq} 2>/dev/null || true")

    msg = f"ContentApp fue desinstalado por completo ({freed_gb:.2f} GB liberados). Ya puedes cerrar esta ventana."
    lines.append(f"osascript -e 'display dialog \"{msg}\" with title \"ContentApp Desinstalado\" buttons {{\"Listo\"}} default button \"Listo\" with icon note' >/dev/null 2>&1 || true")
    lines.append('rm -f "$0" 2>/dev/null || true')

    script_path = Path(tempfile.gettempdir()) / f"contentapp_uninstall_{os.getpid()}.sh"
    script_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(script_path, 0o755)

    subprocess.Popen(
        ["/bin/bash", str(script_path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    return {
        "ok": True,
        "freed_gb": freed_gb,
        "removed_data": str(data_dir),
        "removed_apps": [str(b) for b in bundles],
        "message": f"Desinstalando ContentApp ({freed_gb:.2f} GB). La aplicación se cerrará en 2 segundos.",
    }
# __REAL_UNINSTALL_V15_END__


trigger_clean_uninstall = lambda *a, **kw: perform_real_uninstall_v15()
