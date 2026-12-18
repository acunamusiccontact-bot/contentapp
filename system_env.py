import datetime, json, os, platform, re, shutil, subprocess, sys, urllib.request
from pathlib import Path

def _read_app_version() -> str:
    try:
        vp = Path(__file__).resolve().parent / "VERSION.json"
        if vp.exists():
            d = json.loads(vp.read_text(encoding="utf-8"))
            if d.get("tag"):
                return str(d["tag"])
    except Exception:
        pass
    return "v1.5.1"

APP_VERSION = _read_app_version()
APP_NAME = "ContentApp"


def is_portable_mode() -> bool:
    if os.environ.get("CONTENTAPP_PORTABLE") == "1":
        return True
    if getattr(sys, "frozen", False):
        return True
    if ".app/Contents/" in str(Path(__file__).resolve()):
        return True
    return False


def get_app_dir() -> Path:
    return Path(__file__).resolve().parent


def get_data_dir() -> Path:
    env_d = (os.environ.get("CONTENTAPP_DATA_DIR") or "").strip()
    if env_d:
        p = Path(env_d).expanduser()
    elif not is_portable_mode() and Path("/Volumes/RAYCUE/ContentApp_Data").exists():
        p = Path("/Volumes/RAYCUE/ContentApp_Data")
    else:
        p = Path.home() / "Library" / "Application Support" / APP_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_media_root() -> Path:
    env_m = (os.environ.get("CONTENTAPP_MEDIA_ROOT") or "").strip()
    if env_m:
        return Path(env_m).expanduser()
    if not is_portable_mode() and Path("/Volumes/RAYCUE").exists():
        return Path("/Volumes/RAYCUE")
    return Path.home() / "Desktop"


def get_export_dir(create: bool = True) -> Path:
    env_e = (os.environ.get("CONTENTAPP_EXPORT_DIR") or "").strip()
    if env_e:
        p = Path(env_e).expanduser()
    elif not is_portable_mode() and Path("/Volumes/RAYCUE").exists():
        p = Path("/Volumes/RAYCUE/Listos_Para_Subir")
    else:
        p = Path.home() / "Desktop" / "ContentApp_Exportados"
    if create:
        p.mkdir(parents=True, exist_ok=True)
    return p


def get_app_config_path() -> Path:
    return get_data_dir() / "app_config.json"


def load_app_config() -> dict:
    p = get_app_config_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
        except Exception:
            pass
    return {}


def save_app_config(updates: dict) -> dict:
    cfg = load_app_config()
    cfg.update(updates or {})
    get_app_config_path().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg


def get_error_log_path() -> Path:
    return get_data_dir() / "app_errors.log"


def log_app_error(context: str, detail: str):
    try:
        lp = get_error_log_path()
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean = re.sub(r"(Bearer\s+[A-Za-z0-9._-]+|access_token[\"':=\s]+[^\s,\"'}]+|refresh_token[\"':=\s]+[^\s,\"'}]+)", "[REDACTED]", str(detail or ""))
        line = f"[{ts}] [{context}] {clean.strip()}\n"
        with lp.open("a", encoding="utf-8") as fh:
            fh.write(line)
        # Mantener log ligero (ultimas 250 lineas)
        lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
        if len(lines) > 250:
            lp.write_text("\n".join(lines[-250:]) + "\n", encoding="utf-8")
    except Exception:
        pass


def _run_short(cmd: list, timeout: int = 4) -> str:
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
        if r.returncode == 0:
            return (r.stdout or "").strip()
    except Exception:
        pass
    return ""


def get_hardware_profile() -> dict:
    arch = platform.machine() or "unknown"
    os_ver = _run_short(["sw_vers", "-productVersion"]) or platform.mac_ver()[0] or platform.platform()
    chip = _run_short(["sysctl", "-n", "machdep.cpu.brand_string"]) or platform.processor() or arch

    ram_bytes = 0
    mem_s = _run_short(["sysctl", "-n", "hw.memsize"])
    if mem_s.isdigit():
        ram_bytes = int(mem_s)
    ram_gb = round(ram_bytes / (1024 ** 3), 1) if ram_bytes else 0.0

    data_d = get_data_dir()
    try:
        du = shutil.disk_usage(str(data_d))
        disk_free_gb = round(du.free / (1024 ** 3), 1)
        disk_total_gb = round(du.total / (1024 ** 3), 1)
    except Exception:
        disk_free_gb, disk_total_gb = 0.0, 0.0

    is_apple_silicon = arch.lower() in {"arm64", "aarch64"} or ("apple" in chip.lower())
    # >= 16 GB RAM -> completa automatica; < 16 GB -> ofrecer Light o intentar Completa
    auto_full = ram_gb >= 15.5
    recommended_tier = "full" if auto_full else "light"

    return {
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "portable_mode": is_portable_mode(),
        "chip": chip,
        "arch": arch,
        "is_apple_silicon": is_apple_silicon,
        "macos_version": os_ver,
        "ram_gb": ram_gb,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "auto_full": auto_full,
        "recommended_tier": recommended_tier,
        "data_dir": str(data_d),
        "export_dir": str(get_export_dir(create=False)),
    }


def _check_ollama_models() -> dict:
    host = get_ollama_base_url()
    try:
        req = urllib.request.Request(f"{host}/api/tags", headers={"Accept": "application/json"})
        with urlopen_local(req, timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", errors="ignore"))
        models = [m.get("name", "") for m in (d.get("models") or []) if isinstance(m, dict)]
        return {"running": True, "models": models, "host": host}
    except Exception as e:
        return {"running": False, "models": [], "host": host, "error": str(e)[:120]}


def _find_tool(name: str) -> str:
    py_bin = Path(sys.executable).parent / name
    if py_bin.exists():
        return str(py_bin)
    app_bin = get_app_dir() / "bin" / name
    if app_bin.exists():
        return str(app_bin)
    return shutil.which(name) or ""


def pick_folder_native_mac(prompt_text: str = "Selecciona la carpeta con tus videos o fotos") -> dict:
    if sys.platform != "darwin":
        return {"ok": False, "cancelled": False, "path": "", "error": "Selector nativo disponible solo en macOS."}
    safe_prompt = prompt_text.replace('"', "'")
    script = (
        'try\n'
        '  tell me to activate\n'
        f'  set f to choose folder with prompt "{safe_prompt}"\n'
        '  return POSIX path of f\n'
        'on error number -128\n'
        '  return "__CANCELLED__"\n'
        'end try'
    )
    try:
        r = subprocess.run(["osascript", "-e", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
        out = (r.stdout or "").strip()
        if out == "__CANCELLED__" or not out:
            return {"ok": True, "cancelled": True, "path": ""}
        p = Path(out).resolve()
        if not p.exists() or not p.is_dir():
            return {"ok": False, "cancelled": False, "path": "", "error": "La carpeta seleccionada no es válida."}
        return {"ok": True, "cancelled": False, "path": str(p)}
    except subprocess.TimeoutExpired:
        return {"ok": True, "cancelled": True, "path": ""}
    except Exception as e:
        log_app_error("pick_folder", str(e))
        return {"ok": False, "cancelled": False, "path": "", "error": str(e)}


def build_diagnostics_report(js_errors: list = None) -> dict:
    hw = get_hardware_profile()
    ol = _check_ollama_models()
    cfg = load_app_config()

    tools = {
        "ffmpeg": bool(_find_tool("ffmpeg")),
        "ffprobe": bool(_find_tool("ffprobe")),
        "ollama_bin": bool(_find_tool("ollama")),
        "yt_dlp": bool(_find_tool("yt-dlp")),
        "whisper": bool(_find_tool("whisper-cli") or _find_tool("whisper") or (get_app_dir() / "models" / "ggml-base.bin").exists()),
    }

    err_lines = []
    lp = get_error_log_path()
    if lp.exists():
        err_lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()[-20:]

    srv_tail = []
    for cand in [Path("/tmp/contentapp_server.log"), get_data_dir() / "server.log"]:
        if cand.exists():
            raw = cand.read_text(encoding="utf-8", errors="ignore").splitlines()[-15:]
            srv_tail = [
                re.sub(r"(Bearer\s+[A-Za-z0-9._-]+|access_token[\"':=\s]+[^\s,\"'}]+)", "[REDACTED]", l)
                for l in raw
            ]
            break

    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"=== REPORTE {APP_NAME} {APP_VERSION} ===",
        f"Fecha: {now_str}",
        f"Modo: {'App Portable (.dmg)' if hw['portable_mode'] else 'Local Dev'} | Tier: {cfg.get('tier', 'auto/' + hw['recommended_tier'])}",
        f"Mac: {hw['chip']} ({hw['arch']}) | macOS {hw['macos_version']}",
        f"RAM: {hw['ram_gb']} GB | Disco libre: {hw['disk_free_gb']} GB / {hw['disk_total_gb']} GB",
        f"Motores: ffmpeg={'OK' if tools['ffmpeg'] else 'FALTA'} | ffprobe={'OK' if tools['ffprobe'] else 'FALTA'} | yt-dlp={'OK' if tools['yt_dlp'] else 'FALTA'} | whisper={'OK' if tools['whisper'] else 'NO'}",
        f"Ollama: {'ACTIVO' if ol['running'] else 'APAGADO'} | Modelos: {', '.join(ol['models']) if ol['models'] else 'ninguno'}",
        f"Carpeta datos: {hw['data_dir']}",
        f"Carpeta export: {hw['export_dir']} (existe={'SI' if Path(hw['export_dir']).exists() else 'se crea al exportar'})",
    ]
    if err_lines:
        lines.append("\n--- Últimos errores App ---")
        lines.extend(err_lines[-12:])
    if js_errors:
        lines.append("\n--- Errores Interfaz (JS) ---")
        lines.extend([str(e)[:220] for e in js_errors[-8:]])
    if srv_tail:
        lines.append("\n--- Últimas líneas servidor ---")
        lines.extend(srv_tail[-10:])

    report_text = "\n".join(lines)
    return {
        "ok": True,
        "hardware": hw,
        "tools": tools,
        "ollama": ol,
        "report_text": report_text,
    }


def get_ollama_base_url() -> str:
    h = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip()
    if not h.startswith("http://") and not h.startswith("https://"):
        h = "http://" + h
    return h.rstrip("/")


def urlopen_local(req_or_url, timeout: float = 5.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req_or_url, timeout=timeout)

