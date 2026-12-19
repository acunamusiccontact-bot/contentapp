import json
import os
import py_compile
import re
import shutil
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

try:
    from system_env import get_data_dir, log_app_error
except Exception:
    def get_data_dir() -> Path:
        p = Path.home() / "Library" / "Application Support" / "ContentApp"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def log_app_error(tag: str, msg: str):
        pass

APP_DIR = Path(__file__).resolve().parent
VERSION_FILE = APP_DIR / "VERSION.json"
DEFAULT_REPO_URL = "https://github.com/acunamusiccontact-bot/contentapp"
SAFE_EXTS = {".py", ".html", ".css", ".js"}
SAFE_NAMES = {"VERSION.json", "phrase_bank.json"}
PROTECTED_NAMES = {"spotify_auth.json", "spotify_tracks.json", "update_config.json"}


def _config_file() -> Path:
    d = get_data_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d / "update_config.json"


def _read_json_safe(path: Path) -> dict:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _ver_tuple(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v or "0"))
    parts = [int(x) for x in nums[:3]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def _parse_github_repo(url: str) -> tuple:
    s = (url or "").strip()
    if not s:
        return "", ""
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s#?]+)", s, flags=re.I)
    if not m:
        return "", ""
    owner = m.group(1).strip()
    repo = re.sub(r"\.git$", "", m.group(2).strip(), flags=re.I)
    return owner, repo


def get_local_version_info() -> dict:
    vdata = _read_json_safe(VERSION_FILE)
    cfg = _read_json_safe(_config_file())
    repo_url = (cfg.get("repo_url") or vdata.get("repo_url") or DEFAULT_REPO_URL).strip()
    return {
        "version": str(vdata.get("version") or "1.5.2"),
        "tag": str(vdata.get("tag") or "v1.5.2"),
        "notes": str(vdata.get("notes") or ""),
        "repo_url": repo_url,
    }


def set_repo_url(repo_url: str, token: str = "") -> dict:
    clean = (repo_url or "").strip().rstrip("/")
    if clean:
        owner, repo = _parse_github_repo(clean)
        if not owner or not repo:
            raise ValueError("URL inválida. Usa formato: https://github.com/usuario/repositorio")
        clean = f"https://github.com/{owner}/{repo}"
    cfg = _read_json_safe(_config_file())
    cfg["repo_url"] = clean
    if token:
        cfg["token"] = token.strip()
    _config_file().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        vdata = _read_json_safe(VERSION_FILE)
        vdata["repo_url"] = clean
        VERSION_FILE.write_text(json.dumps(vdata, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return get_local_version_info()


def _gh_headers() -> dict:
    cfg = _read_json_safe(_config_file())
    tok = (os.environ.get("CONTENTAPP_GH_TOKEN") or cfg.get("token") or "").strip()
    h = {
        "User-Agent": "ContentApp-Updater/1.5",
        "Accept": "application/vnd.github+json",
    }
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def check_remote_update() -> dict:
    loc = get_local_version_info()
    owner, repo = _parse_github_repo(loc.get("repo_url", ""))
    if not owner or not repo:
        return {
            "ok": True,
            "configured": False,
            "update_available": False,
            "latest_tag": loc["tag"],
            "latest_version": loc["version"],
            "notes": "",
            "zip_url": "",
            "message": "Aún no hay repositorio de GitHub conectado. Pega el link abajo para activar updates.",
        }

    headers = _gh_headers()
    # 1. Intentar Release oficial en GitHub
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{owner}/{repo}/releases/latest",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            rel = json.loads(r.read().decode("utf-8", errors="ignore"))
        latest_tag = str(rel.get("tag_name") or "").strip() or loc["tag"]
        latest_ver = latest_tag.lstrip("vV")
        zip_url = str(rel.get("zipball_url") or "")
        notes = str(rel.get("body") or "").strip()[:300]
        is_newer = _ver_tuple(latest_ver) > _ver_tuple(loc["version"])
        return {
            "ok": True,
            "configured": True,
            "update_available": is_newer,
            "latest_tag": latest_tag,
            "latest_version": latest_ver,
            "notes": notes,
            "zip_url": zip_url,
            "message": f"Nueva versión {latest_tag} disponible." if is_newer else f"Tu app está al día ({loc['tag']}).",
        }
    except urllib.error.HTTPError as e:
        if e.code != 404:
            return {
                "ok": False,
                "configured": True,
                "update_available": False,
                "latest_tag": loc["tag"],
                "latest_version": loc["version"],
                "notes": "",
                "zip_url": "",
                "message": f"GitHub devolvió HTTP {e.code} (verifica que el repo exista o tenga permiso).",
            }
    except Exception as e:
        return {
            "ok": False,
            "configured": True,
            "update_available": False,
            "latest_tag": loc["tag"],
            "latest_version": loc["version"],
            "notes": "",
            "zip_url": "",
            "message": f"Sin conexión con GitHub: {str(e)[:120]}",
        }

    # 2. Respaldo si aún no hay Releases: leer VERSION.json desde rama main
    try:
        req = urllib.request.Request(
            f"https://raw.githubusercontent.com/{owner}/{repo}/main/VERSION.json",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=8) as r:
            rv = json.loads(r.read().decode("utf-8", errors="ignore"))
        latest_ver = str(rv.get("version") or loc["version"])
        latest_tag = str(rv.get("tag") or f"v{latest_ver}")
        notes = str(rv.get("notes") or "")
        is_newer = _ver_tuple(latest_ver) > _ver_tuple(loc["version"])
        return {
            "ok": True,
            "configured": True,
            "update_available": is_newer,
            "latest_tag": latest_tag,
            "latest_version": latest_ver,
            "notes": notes,
            "zip_url": f"https://api.github.com/repos/{owner}/{repo}/zipball/main",
            "message": f"Nueva versión {latest_tag} disponible." if is_newer else f"Tu app está al día ({loc['tag']}).",
        }
    except Exception as e:
        return {
            "ok": False,
            "configured": True,
            "update_available": False,
            "latest_tag": loc["tag"],
            "latest_version": loc["version"],
            "notes": "",
            "zip_url": "",
            "message": f"No se encontró release ni VERSION.json en GitHub: {str(e)[:120]}",
        }


def apply_github_update() -> dict:
    rem = check_remote_update()
    zip_url = rem.get("zip_url") or ""
    if not rem.get("configured") or not zip_url:
        raise RuntimeError(rem.get("message") or "Conecta primero un repositorio de GitHub válido.")

    headers = _gh_headers()
    with tempfile.TemporaryDirectory(prefix="contentapp_upd_") as td:
        td_path = Path(td)
        zip_path = td_path / "update.zip"
        req = urllib.request.Request(zip_url, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp, zip_path.open("wb") as out:
            shutil.copyfileobj(resp, out)

        ext_dir = td_path / "extracted"
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(ext_dir)

        src_root = None
        for cand in [ext_dir] + list(ext_dir.rglob("app.py")):
            d = cand if cand.is_dir() else cand.parent
            if (d / "app.py").exists() or (d / "VERSION.json").exists():
                src_root = d
                break
        if not src_root:
            raise RuntimeError("El paquete descargado de GitHub no contiene archivos válidos de ContentApp.")

        to_copy = []
        for f in src_root.iterdir():
            if not f.is_file() or f.name in PROTECTED_NAMES:
                continue
            if f.suffix.lower() in SAFE_EXTS or f.name in SAFE_NAMES:
                if f.suffix.lower() == ".py":
                    py_compile.compile(str(f), doraise=True)
                to_copy.append(f)

        if not to_copy:
            raise RuntimeError("No se encontraron archivos actualizables en el release.")

        bak_dir = td_path / "bak"
        bak_dir.mkdir(exist_ok=True)
        copied = []
        try:
            for f in to_copy:
                dst = APP_DIR / f.name
                if dst.exists():
                    shutil.copy2(dst, bak_dir / f.name)
                shutil.copy2(f, dst)
                copied.append(f.name)
        except Exception as e:
            for name in copied:
                b = bak_dir / name
                if b.exists():
                    shutil.copy2(b, APP_DIR / name)
            log_app_error("github_update", str(e))
            raise RuntimeError(f"Error aplicando update (cambios revertidos): {e}")

    return {
        "ok": True,
        "tag": rem.get("latest_tag") or "latest",
        "updated_files": len(copied),
        "message": f"Actualizado a {rem.get('latest_tag') or 'nueva versión'} ({len(copied)} archivos).",
    }
