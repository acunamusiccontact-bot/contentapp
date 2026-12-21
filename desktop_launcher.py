import atexit, os, shutil, signal, socket, subprocess, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from system_env import get_ollama_base_url, urlopen_local, APP_NAME, APP_VERSION, get_data_dir, is_portable_mode, log_app_error

_SERVER_PROC = None
_OLLAMA_PROC = None
_CLEANED_UP = False
_CLEANUP_LOCK = threading.Lock()


def _find_free_port(preferred: int = 8000) -> int:
    for port in [preferred] + list(range(8001, 8030)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def _ollama_alive(host: str = "") -> bool:
    base = (host or get_ollama_base_url()).rstrip("/")
    try:
        with urlopen_local(f"{base}/api/tags", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def _find_free_ollama_port(preferred: int = 11435) -> int:
    for port in range(preferred, preferred + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


def _start_local_ollama_if_needed():
    global _OLLAMA_PROC
    if not is_portable_mode() and _ollama_alive():
        return
    res_dir = APP_DIR.parent
    cands = [
        res_dir / "ollama" / "ollama",
        res_dir / "bin" / "ollama",
        APP_DIR / "bin" / "ollama",
        Path(sys.executable).parent / "ollama",
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
        Path(shutil.which("ollama") or ""),
    ]
    ol_bin = next((str(p) for p in cands if str(p) and p.exists() and p.is_file() and os.access(str(p), os.X_OK)), "")
    if not ol_bin:
        return

    # En modo portable siempre elegimos un puerto 100% libre (11435+) para no chocar con 11434
    ol_port = _find_free_ollama_port(11435 if is_portable_mode() else 11434)
    os.environ["OLLAMA_HOST"] = f"127.0.0.1:{ol_port}"

    env = dict(os.environ)
    env["OLLAMA_HOST"] = os.environ["OLLAMA_HOST"]
    ol_parent = str(Path(ol_bin).parent)
    env["PATH"] = os.pathsep.join([ol_parent, env.get("PATH", "")])
    if is_portable_mode() or not env.get("OLLAMA_MODELS"):
        mdir = get_data_dir() / "ollama_models"
        mdir.mkdir(parents=True, exist_ok=True)
        env["OLLAMA_MODELS"] = str(mdir)
    try:
        log_fh = (get_data_dir() / "ollama.log").open("w", encoding="utf-8")
        _OLLAMA_PROC = subprocess.Popen(
            [ol_bin, "serve"],
            cwd=ol_parent,
            env=env,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        # Esperar hasta 6s a que Ollama arranque listo antes de abrir la interfaz
        for _ in range(24):
            if _ollama_alive():
                break
            if _OLLAMA_PROC.poll() is not None:
                break
            time.sleep(0.25)
    except Exception as e:
        log_app_error("launcher_ollama", str(e))


def _start_uvicorn_server(port: int):
    global _SERVER_PROC
    env = dict(os.environ)
    env["CONTENTAPP_DESKTOP"] = "1"
    env["CONTENTAPP_PORT"] = str(port)
    # Asegurar que binarios empaquetados (ffmpeg/ffprobe/yt-dlp/ollama) vayan primero en PATH
    extra_bins = [str(APP_DIR / "bin"), str(Path(sys.executable).parent)]
    env["PATH"] = os.pathsep.join(extra_bins + [env.get("PATH", "")])

    log_path = get_data_dir() / "server.log"
    log_fh = log_path.open("w", encoding="utf-8")
    _SERVER_PROC = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(APP_DIR),
        env=env,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )


def _wait_for_server(port: int, timeout_sec: float = 25.0) -> bool:
    url = f"http://127.0.0.1:{port}/api/system/info"
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if _SERVER_PROC and _SERVER_PROC.poll() is not None:
            return False
        try:
            with urlopen_local(url, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def _kill_proc_group(proc):
    if not proc:
        return
    try:
        if proc.poll() is None:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def cleanup_all(*_args):
    global _CLEANED_UP
    with _CLEANUP_LOCK:
        if _CLEANED_UP:
            return
        _CLEANED_UP = True
    _kill_proc_group(_SERVER_PROC)
    _kill_proc_group(_OLLAMA_PROC)


atexit.register(cleanup_all)
for _sig in (signal.SIGINT, signal.SIGTERM):
    try:
        signal.signal(_sig, lambda s, f: (cleanup_all(), sys.exit(0)))
    except Exception:
        pass


def _find_chromium_app_browser() -> str:
    cands = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return ""






# __KADRO_NATIVE_GLASS_START__
_KADRO_TITLEBAR_INSET = 28.0

def _kadro_apply_macos_glass_mainthread(win):
    """Activa Liquid Glass nativo persistente, barra superior arrastrable (28px) e ícono en el Dock."""
    try:
        import AppKit, WebKit
        from Foundation import NSMakeRect
        from AppKit import (
            NSApp, NSImage, NSColor, NSAppearance,
            NSVisualEffectView,
            NSVisualEffectBlendingModeBehindWindow,
            NSVisualEffectStateActive,
            NSWindowBelow,
            NSViewWidthSizable, NSViewHeightSizable,
            NSWindowStyleMaskFullSizeContentView,
        )

        # 1. Ícono oficial de Kadro en el Dock
        for ic in (
            APP_DIR.parent / "Kadro.icns",
            APP_DIR / "Kadro.icns",
            APP_DIR / "kadro_icon.png",
        ):
            if ic.exists():
                ns_img = NSImage.alloc().initWithContentsOfFile_(str(ic))
                if ns_img is not None:
                    NSApp.setApplicationIconImage_(ns_img)
                    break

        # 2. Localizar NSWindow activa
        ns_win = None
        for w in list(NSApp.windows() or []):
            if w.contentView() is not None:
                ns_win = w
                break
        if ns_win is None:
            return

        dark_app = NSAppearance.appearanceNamed_("NSAppearanceNameVibrantDark")
        if dark_app is not None:
            ns_win.setAppearance_(dark_app)

        ns_win.setOpaque_(False)
        ns_win.setBackgroundColor_(NSColor.clearColor())
        ns_win.setTitlebarAppearsTransparent_(True)
        ns_win.setMovable_(True)
        try:
            ns_win.setMovableByWindowBackground_(True)
            ns_win.setTitleVisibility_(1)  # NSWindowTitleHidden
        except Exception:
            pass
        ns_win.setStyleMask_(ns_win.styleMask() | NSWindowStyleMaskFullSizeContentView)

        cv = ns_win.contentView()
        if cv is not None:
            bounds = cv.bounds()
            vev = next((sv for sv in (cv.subviews() or []) if isinstance(sv, NSVisualEffectView)), None)
            if vev is None:
                vev = NSVisualEffectView.alloc().initWithFrame_(bounds)
                vev.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
                vev.setBlendingMode_(NSVisualEffectBlendingModeBehindWindow)
                vev.setState_(NSVisualEffectStateActive)
                try:
                    vev.setMaterial_(13)  # HUDWindow: cristal esmerilado oscuro real
                except Exception:
                    pass
                cv.addSubview_positioned_relativeTo_(vev, NSWindowBelow, None)
            else:
                vev.setFrame_(bounds)
                vev.setState_(NSVisualEffectStateActive)

            # Dejar los 28px superiores libres para arrastrar la ventana de forma 100% nativa
            def _configure_wk(view):
                try:
                    if isinstance(view, WebKit.WKWebView):
                        view.setValue_forKey_(False, "drawsBackground")
                        if hasattr(view, "setUnderPageBackgroundColor_"):
                            view.setUnderPageBackgroundColor_(NSColor.clearColor())
                        sup = view.superview()
                        if sup is not None:
                            sb = sup.bounds()
                            target_h = max(200.0, float(sb.size.height) - _KADRO_TITLEBAR_INSET)
                            cur_f = view.frame()
                            if abs(float(cur_f.size.height) - target_h) > 1.0 or abs(float(cur_f.origin.y)) > 1.0:
                                view.setFrame_(NSMakeRect(0.0, 0.0, float(sb.size.width), target_h))
                                view.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
                except Exception:
                    pass
                for sub in (view.subviews() or []):
                    _configure_wk(sub)

            _configure_wk(cv)
    except Exception as e:
        log_app_error("kadro_macos_glass", str(e))


def _kadro_reapply_glass_async(win):
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSOperationQueue
        NSOperationQueue.mainQueue().addOperationWithBlock_(lambda: _kadro_apply_macos_glass_mainthread(win))
    except Exception:
        pass


def _kadro_schedule_macos_glass(win):
    if sys.platform != "darwin":
        return
    try:
        for delay in (0.05, 0.35, 1.0, 2.2):
            time.sleep(delay)
            _kadro_reapply_glass_async(win)
            try:
                win.evaluate_js("document.documentElement.classList.add('kadro-native-glass');")
            except Exception:
                pass
    except Exception as e:
        log_app_error("kadro_macos_glass_sched", str(e))
# __KADRO_NATIVE_GLASS_END__


def _launch_desktop_window(url: str):
    ver_clean = str(APP_VERSION or "1.6").lstrip("vV")
    title = f"Kadro v{ver_clean}"
    launch_url = url
    if sys.platform == "darwin" and "native_glass=" not in launch_url:
        launch_url = launch_url + ("&" if "?" in launch_url else "?") + "native_glass=1"

    # 1. Ventana nativa Cocoa via pywebview con Liquid Glass real + barra superior arrastrable
    try:
        import webview
        win = webview.create_window(
            title,
            url=launch_url,
            width=1380,
            height=890,
            min_size=(960, 660),
            transparent=(sys.platform == "darwin"),
            text_select=True,
        )
        win.events.closed += lambda: cleanup_all()
        if sys.platform == "darwin":
            def _on_loaded():
                _kadro_reapply_glass_async(win)
                try:
                    win.evaluate_js("sessionStorage.setItem('kadroNativeGlass','1');document.documentElement.classList.add('kadro-native-glass');")
                except Exception:
                    pass
            win.events.loaded += _on_loaded
            webview.start(_kadro_schedule_macos_glass, (win,), debug=False)
        else:
            webview.start(debug=False)
        return
    except Exception as e:
        log_app_error("desktop_webview_fallback", str(e))

    # 2. Respaldo ventana app sin barra de navegador (Chrome/Brave/Edge --app)
    chrome = _find_chromium_app_browser()
    if chrome:
        profile_dir = get_data_dir() / "desktop_window_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.Popen(
            [
                chrome,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--window-size=1360,880",
                "--no-first-run",
                "--no-default-browser-check",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        proc.wait()
        return

    # 3. Ultimo recurso: navegador por defecto esperando cierre
    webbrowser.open(url)
    try:
        while _SERVER_PROC and _SERVER_PROC.poll() is None:
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass

def main():
    port = _find_free_port(8000)
    _start_local_ollama_if_needed()
    _start_uvicorn_server(port)
    if not _wait_for_server(port):
        log_app_error("launcher_boot", f"Uvicorn no respondió en puerto {port}")
        cleanup_all()
        if sys.platform == "darwin":
            subprocess.run(
                ["osascript", "-e", 'display dialog "ContentApp no pudo iniciar su servidor local. Revisa server.log o manda reporte a Acuña." buttons {"OK"} default button "OK" with icon stop'],
                check=False,
            )
        sys.exit(1)

    url = f"http://127.0.0.1:{port}"
    try:
        _launch_desktop_window(url)
    finally:
        cleanup_all()


if __name__ == "__main__":
    main()
