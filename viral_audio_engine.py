import concurrent.futures, hashlib, json, os, re, shutil, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path
import numpy as np

import engine
from engine import DATA_DIR, PLAN_MODEL, call_ollama, run_cmd

VIRAL_CACHE_PATH = DATA_DIR / "viral_audios_cache.json"
VIRAL_CUSTOM_PATH = DATA_DIR / "viral_custom_audios.json"
VIRAL_AUDIO_DIR = DATA_DIR / "viral_audio_cache"
VIRAL_AUDIO_DIR.mkdir(parents=True, exist_ok=True)
CACHE_TTL_SEC = 48 * 3600  # 48 horas automatico

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

DEFAULT_TAGS_FALLBACK = [
    {"id": "mar_playa", "label": "Mar / Playa"},
    {"id": "snorkel", "label": "Snorkel / Submarino"},
    {"id": "montana_naturaleza", "label": "Montaña / Naturaleza"},
    {"id": "viaje_roadtrip", "label": "Viaje / Roadtrip"},
    {"id": "amigos_fiesta", "label": "Amigos / Fiesta"},
    {"id": "comida_cafe", "label": "Comida / Café / Viñedo"},
    {"id": "ciudad_urbano", "label": "Ciudad / Urbano"},
    {"id": "deporte_accion", "label": "Deporte / Acción"},
    {"id": "atardecer_cine", "label": "Atardecer / Cine"},
]

# Bloqueo estricto de efectos de sonido, basura de clicks y compilaciones largas
SFX_GARBAGE_RE = re.compile(
    r"("
    r"sound\s*effect|\bsfx\b|efecto\s*de\s*sonido|sonido\s*de\s*(click|clic|mouse|raton|teclado|notificaci|alarma|timbre|campana|ped[oa]|bocina)|"
    r"\bclick\b|\bmouse\b|\bbeep\b|\bbuzzer\b|\bbutton\b|\bringtone\b|\bnotification\b|\balarm\b|\bwhoosh\b|\bswoosh\b|"
    r"\bvine\s*boom\b|\bfart\b|\bhorn\b|\bglitch\s*sound\b|\btransition\s*sound\b|\bpop\s*sound\b|\bding\b|\btyping\b|"
    r"compilation|compilaci[oó]n|recopilaci[oó]n|1\s*hour|1\s*hora|10\s*hours|top\s*\d+|mix\s*20\d\d|full\s*movie|pel[ií]cula\s*completa|"
    r"official\s*trailer|tr[aá]iler\s*oficial|green\s*screen|pantalla\s*verde|tutorial|how\s*to\s*make|como\s*hacer|"
    r"no\s*copyright\s*sound\s*effect|free\s*sound\s*effect|stock\s*sound"
    r")",
    re.I,
)

# Arsenal curado de alta calidad (siempre disponible y resuelto en audio real con yt-dlp)
CURATED_PACK = [
    # --- PELICULA / DISCURSO QUE ROMPE EN BEAT (musica_hablado) ---
    {
        "title": "Interstellar — Do Not Go Gentle (Beat Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Diálogo épico de Interstellar que rompe en beat brutal para acción y tomas aéreas",
        "yt_query": "interstellar do not go gentle into that good night beat drop edit audio",
        "duration_sec": 34.0,
        "hook_sec": 0.0,
    },
    {
        "title": "The Wolf of Wall Street — I'm Not Leaving (Beat Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Discurso de DiCaprio que explota en drop para fiesta, amigos o logros",
        "yt_query": "wolf of wall street im not leaving beat drop edit audio tiktok",
        "duration_sec": 30.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Oppenheimer — Can You Hear The Music (Edit Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "cine",
        "why": "Tensión cinematográfica que estalla para montajes rápidos de viaje o acción",
        "yt_query": "oppenheimer can you hear the music edit audio beat drop reels",
        "duration_sec": 35.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Fight Club — You Are Not Your Job (Beat Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Frase icónica de Tyler Durden + beat para reels rebeldes, viaje o aventura",
        "yt_query": "fight club tyler durden speech edit audio beat drop tiktok",
        "duration_sec": 28.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Batman — Why Do We Fall? (Cinematic Beat Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Diálogo intenso que entra a beat épico para deporte, esfuerzo o reto",
        "yt_query": "batman why do we fall edit audio beat drop tiktok reels",
        "duration_sec": 30.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Rocky Balboa — How Hard You Hit (Beat Drop)",
        "artist": "Película + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Discurso clásico que rompe en beat pesado para acción y gym/deporte",
        "yt_query": "rocky balboa speech beat drop edit audio reels",
        "duration_sec": 32.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Peaky Blinders — Already Broken (Beat Drop)",
        "artist": "Serie + Beat Drop",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "accion",
        "why": "Voz grave de Thomas Shelby + drop oscuro para transiciones con estilo",
        "yt_query": "thomas shelby peaky blinders edit audio beat drop tiktok",
        "duration_sec": 26.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Alan Watts — What If Money Was No Object (Chill Drop)",
        "artist": "Filosofía + Beat Cine",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "cine",
        "why": "Voz reflexiva que abre a beat atmosférico — oro puro para viajes y mar",
        "yt_query": "alan watts what if money was no object edit audio reels",
        "duration_sec": 38.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Dead Poets Society — Carpe Diem (Cinematic Drop)",
        "artist": "Película + Beat Cine",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "nostalgia",
        "why": "Robin Williams hablando de aprovechar la vida + drop nostálgico de viaje",
        "yt_query": "dead poets society carpe diem edit audio tiktok reels",
        "duration_sec": 30.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Walter Mitty — To See The World (Travel Drop)",
        "artist": "Película + Beat Viaje",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "cine",
        "why": "El diálogo definitivo de viajes y aventura que abre a música épica",
        "yt_query": "secret life of walter mitty to see the world edit audio reels",
        "duration_sec": 32.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Good Will Hunting — You Don't Know About Real Loss (Drop)",
        "artist": "Película + Beat Cine",
        "kind": "musica_hablado",
        "region": "Global",
        "vibe": "nostalgia",
        "why": "Diálogo emocional que rompe en beat suave para mini vlogs y atardeceres",
        "yt_query": "good will hunting speech edit audio tiktok reels",
        "duration_sec": 30.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Diálogo Cine Español — Vivir el Momento (Beat Drop)",
        "artist": "Película ES + Beat Drop",
        "kind": "musica_hablado",
        "region": "MX",
        "vibe": "cine",
        "why": "Voz en español reflexiva que entra a beat emotivo para viajes y amigos",
        "yt_query": "dialogo pelicula motivacional beat drop edit audio espanol tiktok",
        "duration_sec": 30.0,
        "hook_sec": 0.0,
    },
    # --- POV VIAJES / LIFESTYLE EN INGLES (hablado) ---
    {
        "title": "POV Travel — Nothing Beats a Jet2 Holiday",
        "artist": "Trend POV Viajes",
        "kind": "hablado",
        "region": "Global",
        "vibe": "humor",
        "why": "Trend irónico top para caos, fails graciosos o anécdotas de viaje",
        "yt_query": "nothing beats a jet2 holiday tiktok sound original audio",
        "duration_sec": 22.0,
        "hook_sec": 0.0,
    },
    {
        "title": "POV Travel — If You're Waiting For a Sign, Book The Trip",
        "artist": "Trend POV Viajes",
        "kind": "hablado",
        "region": "Global",
        "vibe": "vlog",
        "why": "Audio hablado viral para revelar destino de playa, snorkel o montaña",
        "yt_query": "if you are waiting for a sign book the trip travel reels audio",
        "duration_sec": 18.0,
        "hook_sec": 0.0,
    },
    {
        "title": "POV Travel — Take The Trip, You Can Always Make Money Back",
        "artist": "Trend POV Viajes",
        "kind": "hablado",
        "region": "Global",
        "vibe": "vlog",
        "why": "Voiceover viral de viajes para cortes rápidos de aventura y playa",
        "yt_query": "you can always make money back you cant make time back travel reels audio",
        "duration_sec": 20.0,
        "hook_sec": 0.0,
    },
    {
        "title": "POV — Core Memory Unlocked (Travel Voiceover)",
        "artist": "Trend POV Reels",
        "kind": "hablado",
        "region": "Global",
        "vibe": "nostalgia",
        "why": "Ideal para momentos inolvidables con amigos, mar o atardeceres",
        "yt_query": "core memory unlocked travel reel trending audio tiktok",
        "duration_sec": 18.0,
        "hook_sec": 0.0,
    },
    {
        "title": "POV — I Think Every Day Should Look Like This",
        "artist": "Trend POV Lifestyle",
        "kind": "hablado",
        "region": "Global",
        "vibe": "vlog",
        "why": "Audio relajado para mañanas en la playa, café, viñedo o barco",
        "yt_query": "my problem is i think every day should look like this tiktok audio",
        "duration_sec": 16.0,
        "hook_sec": 0.0,
    },
    {
        "title": "POV — Here's To The Nights That Turned Into Mornings",
        "artist": "Trend POV Amigos",
        "kind": "hablado",
        "region": "Global",
        "vibe": "nostalgia",
        "why": "Voz + ambiente ideal para recaps de viajes con compas y fiesta",
        "yt_query": "nights that turned into mornings friends that turned into family tiktok audio",
        "duration_sec": 20.0,
        "hook_sec": 0.0,
    },
    # --- FRASES CAGADAS / PODCAST / COMEDIA EN ESPAÑOL MX (hablado) ---
    {
        "title": "Comedia MX — Ya me urge irme de vacaciones (Audio Viral)",
        "artist": "Comedia / Reels MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Transición graciosa de oficina/rutina a toma épica de playa o viaje",
        "yt_query": "ya me urge irme de vacaciones audio viral tiktok mexico",
        "duration_sec": 15.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Podcast MX — Todo era risas hasta que... (Audio Viral)",
        "artist": "Podcast Comedia MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Perfecto para anécdotas cagadas, caídas en acción o imprevistos de viaje",
        "yt_query": "todo era risas hasta que audio viral tiktok mexico",
        "duration_sec": 16.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Comedia MX — No me arrepiento de nada (Audio Viral)",
        "artist": "Comedia / Podcast MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Para malas ideas chidas, saltos al agua, fiesta o gastos de viaje",
        "yt_query": "no me arrepiento de nada audio gracioso viral tiktok mexico",
        "duration_sec": 14.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Comedia MX — Un día eres joven y al otro... (Podcast Clip)",
        "artist": "Podcast Comedia MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Humor relatable en español para vlogs con amigos, café o viñedo",
        "yt_query": "un dia eres joven y al otro audio viral comedia tiktok mexico",
        "duration_sec": 18.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Comedia MX — Qué bendición / Qué chulada (Audio Viral)",
        "artist": "Trend México",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Remate cagado y auténtico para comida brutal, vista de playa o vino",
        "yt_query": "que bendicion audio viral tiktok mexico reels",
        "duration_sec": 12.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Podcast MX — La Cotorrisa / Franco Escamilla (Clip Comedia Viaje)",
        "artist": "Standup / Podcast MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Chiste/anécdota estilo podcast mexicano para darle humor a tus reels",
        "yt_query": "la cotorrisa anécdota graciosa viaje audio viral tiktok clip corto",
        "duration_sec": 24.0,
        "hook_sec": 0.0,
    },
    {
        "title": "Comedia MX — Si me escuchan decir 'chingue su...' (Audio Viral)",
        "artist": "Comedia / Acción MX",
        "kind": "hablado",
        "region": "MX",
        "vibe": "humor",
        "why": "Clásico de aventura y malas ideas para deportes, saltos y compas",
        "yt_query": "malas ideas amigos comedia audio viral tiktok mexico",
        "duration_sec": 16.0,
        "hook_sec": 0.0,
    },
]


def _get_available_tags() -> list:
    tags = getattr(engine, "AVAILABLE_TAGS", None)
    if isinstance(tags, list) and tags:
        return tags
    return DEFAULT_TAGS_FALLBACK


def _ytdlp_bin() -> str:
    cand = Path(sys.executable).parent / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    if cand.exists():
        return str(cand)
    return shutil.which("yt-dlp") or ""


def _http_get_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", errors="ignore"))


def _norm_key(title: str, artist: str = "") -> str:
    s = f"{title} {artist}".lower()
    s = re.sub(r"\(.*?\)|\[.*?\]|official|video|audio|lyrics|lyric|ft\.|feat\.|tiktok|reels|shorts|viral", " ", s)
    s = re.sub(r"[^a-z0-9áéíóúñ]+", " ", s).strip()
    return s


def _make_id(prefix: str, seed: str) -> str:
    return f"{prefix}_{hashlib.md5(seed.encode('utf-8', errors='ignore')).hexdigest()[:10]}"


def _is_garbage_audio(title: str, dur: float, kind: str) -> bool:
    if not title or len(title.strip()) < 4:
        return True
    if SFX_GARBAGE_RE.search(title):
        return True
    if kind != "cancion":
        if dur > 0 and (dur < 6.0 or dur > 85.0):
            return True
    return False


def _clean_yt_title(raw: str) -> str:
    t = re.sub(r"\s*[\(\[]?(official\s*(music\s*)?video|audio|lyrics?|hd|4k|tiktok|reels?|shorts?|#[\wáéíóúñ]+)[\)\]]?", "", raw or "", flags=re.I)
    t = re.sub(r"#\S+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -|•·")
    return t[:95] if t else (raw or "Audio viral")[:95]


def _resolve_itunes_preview_fast(title: str, artist: str) -> dict:
    try:
        q = urllib.parse.urlencode({"term": f"{title} {artist}", "media": "music", "entity": "song", "limit": 1})
        data = _http_get_json(f"https://itunes.apple.com/search?{q}", timeout=6)
        res = data.get("results") or []
        if res:
            it = res[0]
            return {
                "preview_url": it.get("previewUrl") or "",
                "cover": it.get("artworkUrl100") or "",
                "duration_sec": round(float(it.get("trackTimeMillis") or 180000) / 1000.0, 1),
            }
    except Exception:
        pass
    return {}


def _enrich_song_previews(items: list):
    targets = [it for it in items if it.get("kind") == "cancion" and not it.get("preview_url")]
    if not targets:
        return
    def _work(it):
        info = _resolve_itunes_preview_fast(it.get("title", ""), it.get("artist", ""))
        if info.get("preview_url"):
            it["preview_url"] = info["preview_url"]
        if info.get("cover") and not it.get("cover"):
            it["cover"] = info["cover"]
        if info.get("duration_sec") and float(it.get("duration_sec") or 0) <= 0:
            it["duration_sec"] = info["duration_sec"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        list(ex.map(_work, targets[:35]))


def _fetch_apple_charts(region_code: str, region_label: str, limit: int = 16) -> list:
    out = []
    url = f"https://rss.applemarketingtools.com/api/v2/{region_code}/music/most-played/{limit}/songs.json"
    try:
        data = _http_get_json(url, timeout=10)
        results = ((data.get("feed") or {}).get("results")) or []
        for idx, it in enumerate(results):
            title = (it.get("name") or "").strip()
            artist = (it.get("artistName") or "").strip()
            if not title:
                continue
            out.append({
                "id": _make_id("vs", f"{title}|{artist}"),
                "title": title,
                "artist": artist,
                "kind": "cancion",
                "platform": "IG Reels / TikTok",
                "region": region_label,
                "vibe": "vlog",
                "tags": [],
                "why": f"Top #{idx+1} en tendencia {region_label} esta semana",
                "duration_sec": 180.0,
                "hook_sec": 35.0,
                "hook_analyzed": False,
                "source_url": "",
                "yt_query": f"{artist} {title} official audio",
                "preview_url": "",
                "cover": it.get("artworkUrl100", ""),
                "search_copy": f"{title} - {artist}" if artist else title,
                "source_name": f"Top {region_label}",
            })
    except Exception:
        pass
    return out


def _fetch_deezer_viral() -> list:
    out = []
    queries = [
        ("TikTok Viral Mexico", "MX"),
        ("Reels Trending", "Global"),
    ]
    for q, reg in queries:
        try:
            sq = urllib.parse.urlencode({"q": q, "limit": 2})
            pl_data = _http_get_json(f"https://api.deezer.com/search/playlist?{sq}", timeout=10)
            for pl in (pl_data.get("data") or [])[:2]:
                pid = pl.get("id")
                if not pid:
                    continue
                tr_data = _http_get_json(f"https://api.deezer.com/playlist/{pid}/tracks?limit=14", timeout=10)
                for it in (tr_data.get("data") or []):
                    title = (it.get("title_short") or it.get("title") or "").strip()
                    artist = ((it.get("artist") or {}).get("name") or "").strip()
                    if not title:
                        continue
                    dur = float(it.get("duration") or 180)
                    out.append({
                        "id": _make_id("vs", f"{title}|{artist}"),
                        "title": title,
                        "artist": artist,
                        "kind": "cancion",
                        "platform": "IG Reels / TikTok",
                        "region": reg,
                        "vibe": "accion",
                        "tags": [],
                        "why": f"Playlist viral {reg} de Reels y TikTok",
                        "duration_sec": round(dur, 1),
                        "hook_sec": round(min(45.0, max(15.0, dur * 0.28)), 1),
                        "hook_analyzed": False,
                        "source_url": "",
                        "yt_query": f"{artist} {title} official audio",
                        "preview_url": it.get("preview") or "",
                        "cover": ((it.get("album") or {}).get("cover_medium") or ""),
                        "search_copy": f"{title} - {artist}" if artist else title,
                        "source_name": f"Viral {reg}",
                    })
        except Exception:
            continue
    return out


def _fetch_ytdlp_targeted(query: str, kind: str, region: str, max_items: int, min_dur: int, max_dur: int, why_default: str) -> list:
    ytdlp = _ytdlp_bin()
    if not ytdlp:
        return []
    out = []
    try:
        cmd = [
            ytdlp, "--flat-playlist", "--dump-single-json", "--no-warnings", "--quiet",
            f"ytsearch{max_items}:{query}",
        ]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=25)
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        data = json.loads(proc.stdout)
        for ent in (data.get("entries") or []):
            if not isinstance(ent, dict):
                continue
            dur = float(ent.get("duration") or 0)
            if dur < min_dur or dur > max_dur:
                continue
            raw_title = (ent.get("title") or "").strip()
            if _is_garbage_audio(raw_title, dur, kind):
                continue
            vid_id = ent.get("id") or ""
            url = ent.get("url") or (f"https://www.youtube.com/watch?v={vid_id}" if vid_id else "")
            if url and not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={url}"
            clean_t = _clean_yt_title(raw_title)
            if _is_garbage_audio(clean_t, dur, kind):
                continue
            creator = (ent.get("channel") or ent.get("uploader") or ("Trend " + region)).strip()
            thumbs = ent.get("thumbnails") or []
            cover = thumbs[-1].get("url", "") if thumbs and isinstance(thumbs[-1], dict) else (f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg" if vid_id else "")
            prefix = "vm" if kind == "musica_hablado" else "vh"
            out.append({
                "id": _make_id(prefix, url or f"{clean_t}|{creator}"),
                "title": clean_t,
                "artist": creator,
                "kind": kind,
                "platform": "IG Reels / TikTok",
                "region": region,
                "vibe": "accion" if kind == "musica_hablado" else "humor",
                "tags": [],
                "why": why_default,
                "duration_sec": round(dur, 1),
                "hook_sec": 0.0,
                "hook_analyzed": False,
                "source_url": url,
                "yt_query": clean_t,
                "preview_url": "",
                "cover": cover,
                "search_copy": clean_t,
                "source_name": "Live Película/Beat" if kind == "musica_hablado" else "Live Hablado/Comedia",
            })
    except Exception:
        pass
    return out


def _build_curated_items() -> list:
    out = []
    for c in CURATED_PACK:
        prefix = "vm" if c["kind"] == "musica_hablado" else "vh"
        out.append({
            "id": _make_id(prefix, f"curated|{c['title']}"),
            "title": c["title"],
            "artist": c["artist"],
            "kind": c["kind"],
            "platform": "IG Reels / TikTok",
            "region": c["region"],
            "vibe": c["vibe"],
            "tags": [],
            "why": c["why"],
            "duration_sec": float(c.get("duration_sec") or 25.0),
            "hook_sec": float(c.get("hook_sec") or 0.0),
            "hook_analyzed": False,
            "source_url": "",
            "yt_query": c.get("yt_query") or c["title"],
            "preview_url": "",
            "cover": "",
            "search_copy": c["title"],
            "source_name": "Curado Pro",
            "curated": True,
        })
    return out


def _heuristic_classify(item: dict, tag_ids: list):
    txt = f"{item.get('title','')} {item.get('artist','')} {item.get('why','')}".lower()
    matched = []
    kw_map = {
        "mar": ["mar", "playa", "ocean", "sea", "beach", "summer", "verano", "ola", "sun", "sol", "tropical", "surf", "isla", "bahia", "cabo", "vacaciones", "trip"],
        "snorkel": ["agua", "water", "underwater", "mar", "ocean", "dive", "swim", "tortuga", "coral", "summer", "chill", "tropical", "aventura", "salto"],
        "montana": ["mountain", "nature", "forest", "wild", "camp", "road", "free", "adventure", "aire", "tierra", "montaña", "bosque", "world", "mitter", "mitty"],
        "viaje": ["travel", "viaje", "trip", "flight", "airport", "vacaciones", "road", "mundo", "world", "explore", "vlog", "aesthetic", "destin", "jet2", "money", "sign", "memory"],
        "amigos": ["party", "fiesta", "amigos", "friends", "meme", "risa", "gracioso", "funny", "comedia", "chiste", "pov", "bro", "banda", "peda", "reggaeton", "corrido", "podcast", "cotorrisa", "malas ideas", "arrepiento", "leaving"],
        "comida": ["vino", "wine", "viñedo", "cafe", "coffee", "food", "brunch", "dinner", "cena", "jazz", "bossa", "lounge", "chill", "bendicion", "joven"],
        "vinedo": ["vino", "wine", "viñedo", "sunset", "chill", "acoustic", "indie", "romance", "lounge", "golden", "joven"],
        "ciudad": ["city", "ciudad", "night", "noche", "urban", "street", "club", "hip", "rap", "trap", "house", "cdmx", "shelby", "peaky", "wolf", "fight club"],
        "deporte": ["gym", "run", "action", "accion", "fast", "phonk", "workout", "adrenaline", "epic", "drop", "bass", "energy", "rocky", "batman", "interstellar", "oppenheimer", "beat drop", "reto"],
        "cine": ["cinematic", "cine", "sunset", "atardecer", "nostalgia", "dream", "slow", "ambient", "piano", "indie", "golden", "emotional", "voiceover", "interstellar", "oppenheimer", "alan watts", "carpe diem", "walter mitty", "good will"],
    }
    for tid in tag_ids:
        tlow = tid.lower()
        for kgroup, words in kw_map.items():
            if kgroup in tlow or any(part in kgroup for part in tlow.split("_") if len(part) >= 3):
                if any(w in txt for w in words):
                    if tid not in matched:
                        matched.append(tid)
                    break

    if not matched and tag_ids:
        if item.get("kind") == "musica_hablado":
            matched = [t for t in tag_ids if any(k in t.lower() for k in ["deporte", "accion", "cine", "viaje", "montana"])][:3] or tag_ids[:2]
        elif item.get("kind") == "hablado":
            matched = [t for t in tag_ids if any(k in t.lower() for k in ["amigos", "viaje", "mar", "comida"])][:3] or tag_ids[:2]
        else:
            matched = tag_ids[:2]
    item["tags"] = matched[:4]


def _classify_viral_with_ollama(items: list):
    avail = _get_available_tags()
    tag_ids = [t["id"] for t in avail if isinstance(t, dict) and t.get("id")]
    tag_desc = [{"id": t["id"], "label": t.get("label", t["id"])} for t in avail if isinstance(t, dict) and t.get("id")]

    for it in items:
        _heuristic_classify(it, tag_ids)

    batch_size = 24
    for start in range(0, len(items), batch_size):
        chunk = items[start:start + batch_size]
        brief = [
            {"id": it["id"], "title": it["title"], "artist": it["artist"], "kind": it["kind"], "region": it["region"]}
            for it in chunk
        ]
        prompt = (
            "Eres director creativo de Instagram Reels y TikTok en México.\n"
            f"Tags válidos del proyecto: {json.dumps(tag_desc, ensure_ascii=False)}\n"
            "Para cada audio ('cancion', 'musica_hablado' = película/discurso con beat drop, o 'hablado' = comedia/podcast/POV), asigna:\n"
            "- vibe: UNA entre 'accion', 'cine', 'nostalgia', 'vlog', 'humor'\n"
            "- tags: lista de 2 a 4 IDs EXACTOS de los tags válidos donde mejor queda\n"
            "- why: 1 frase cortita en español (máx 10 palabras) de cómo usarlo en un Reel\n"
            "- keep: false SOLO si el título es un efecto de sonido genérico (click, beep, alarm, sfx), si no true\n"
            f"Audios: {json.dumps(brief, ensure_ascii=False)}\n"
            "Responde SOLO JSON válido con clave 'map': {\"map\": {\"id\": {\"vibe\": \"...\", \"tags\": [\"...\"], \"why\": \"...\", \"keep\": true}}}."
        )
        try:
            res = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=55)
            vmap = res.get("map") if isinstance(res, dict) else {}
            if not isinstance(vmap, dict):
                continue
            valid_set = set(tag_ids)
            for it in chunk:
                info = vmap.get(it["id"])
                if not isinstance(info, dict):
                    continue
                if info.get("keep") is False and not it.get("curated") and not it.get("custom"):
                    it["_drop"] = True
                    continue
                v = str(info.get("vibe", "")).strip().lower()
                if v in {"accion", "cine", "nostalgia", "vlog", "humor"}:
                    it["vibe"] = v
                tgs = [t for t in (info.get("tags") or []) if t in valid_set]
                if tgs:
                    it["tags"] = tgs[:4]
                why = str(info.get("why", "")).strip()
                if why and len(why) >= 6 and not it.get("curated"):
                    it["why"] = why[:105]
        except Exception:
            break


def _load_custom_audios() -> list:
    if VIRAL_CUSTOM_PATH.exists():
        try:
            d = json.loads(VIRAL_CUSTOM_PATH.read_text(encoding="utf-8"))
            if isinstance(d, list):
                return d
        except Exception:
            pass
    return []


def _save_custom_audios(items: list):
    VIRAL_CUSTOM_PATH.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_viral_cache() -> dict:
    if VIRAL_CACHE_PATH.exists():
        try:
            d = json.loads(VIRAL_CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("items"), list):
                return d
        except Exception:
            pass
    return {"items": [], "updated_at": 0, "sources_used": []}


def _save_viral_cache(data: dict):
    VIRAL_CACHE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def refresh_viral_audios(force: bool = True) -> dict:
    existing = _load_viral_cache()
    now = time.time()
    if not force and existing.get("items") and (now - float(existing.get("updated_at") or 0)) < CACHE_TTL_SEC:
        return existing

    prev_by_id = {it["id"]: it for it in (existing.get("items") or []) if isinstance(it, dict) and it.get("id")}

    collected = []
    sources_used = []

    # 1. Arsenal curado real (Pelicula/Beat Drop + Comedia MX + POV Viajes)
    curated = _build_curated_items()
    collected.extend(curated)
    sources_used.append(f"Curados Película/Comedia/POV ({len(curated)})")

    # 2. Live: Peliculas / Discursos que rompen en Beat Drop
    live_drops = []
    live_drops.extend(_fetch_ytdlp_targeted(
        "movie dialogue beat drop edit audio reels",
        kind="musica_hablado", region="Global", max_items=10, min_dur=10, max_dur=70,
        why_default="Diálogo de película + beat drop en tendencia para acción/cine",
    ))
    live_drops.extend(_fetch_ytdlp_targeted(
        "speech into beat drop edit audio tiktok motivational",
        kind="musica_hablado", region="Global", max_items=8, min_dur=12, max_dur=70,
        why_default="Discurso + beat drop viral para montajes con energía",
    ))
    live_drops.extend(_fetch_ytdlp_targeted(
        "dialogo pelicula beat drop edit audio espanol",
        kind="musica_hablado", region="MX", max_items=8, min_dur=10, max_dur=70,
        why_default="Diálogo en español que rompe en beat para Reels",
    ))
    if live_drops:
        collected.extend(live_drops)
        sources_used.append(f"Live Película/Beat ({len(live_drops)})")

    # 3. Live: Comedia MX / Podcast + POV Viajes Ingles
    live_spoken = []
    live_spoken.extend(_fetch_ytdlp_targeted(
        "podcast comedia mexico clip gracioso shorts",
        kind="hablado", region="MX", max_items=10, min_dur=8, max_dur=65,
        why_default="Clip de comedia / podcast mexicano para humor en Reels",
    ))
    live_spoken.extend(_fetch_ytdlp_targeted(
        "audio gracioso comedia mexico tiktok reels",
        kind="hablado", region="MX", max_items=8, min_dur=7, max_dur=55,
        why_default="Frase cagada / comedia MX para humor y amigos",
    ))
    live_spoken.extend(_fetch_ytdlp_targeted(
        "pov travel trending audio instagram reels voiceover",
        kind="hablado", region="Global", max_items=10, min_dur=8, max_dur=65,
        why_default="Trend POV de viajes en inglés para Reels y TikTok",
    ))
    if live_spoken:
        collected.extend(live_spoken)
        sources_used.append(f"Live Comedia/POV ({len(live_spoken)})")

    # 4. Canciones virales MX + Global (Apple + Deezer)
    songs = []
    mx_apple = _fetch_apple_charts("mx", "MX", limit=15)
    if mx_apple:
        songs.extend(mx_apple)
        sources_used.append(f"Apple MX ({len(mx_apple)})")
    us_apple = _fetch_apple_charts("us", "Global", limit=12)
    if us_apple:
        songs.extend(us_apple)
        sources_used.append(f"Apple Global ({len(us_apple)})")
    dz = _fetch_deezer_viral()
    if dz:
        songs.extend(dz)
        sources_used.append(f"Deezer Viral ({len(dz)})")

    # Enriquecer previewUrl de iTunes en paralelo para que TODAS las canciones suenen al instante
    _enrich_song_previews(songs)
    collected.extend(songs)

    # Deduplicar + conservar hook_sec analizado
    dedup = []
    seen = set()
    for it in collected:
        if not it.get("curated") and _is_garbage_audio(it.get("title", ""), float(it.get("duration_sec") or 0), it.get("kind", "hablado")):
            continue
        k = _norm_key(it.get("title", ""), it.get("artist", "") if it.get("kind") == "cancion" else "")
        if not k or k in seen:
            continue
        seen.add(k)
        old = prev_by_id.get(it["id"])
        if old and old.get("hook_analyzed"):
            it["hook_sec"] = old.get("hook_sec", it["hook_sec"])
            it["duration_sec"] = old.get("duration_sec", it["duration_sec"])
            it["hook_analyzed"] = True
        dedup.append(it)

    _classify_viral_with_ollama(dedup)
    dedup = [x for x in dedup if not x.get("_drop")]

    # Orden intercalado equilibrado: Pelicula/Beat + Hablado/Comedia + Cancion
    drops = [x for x in dedup if x.get("kind") == "musica_hablado"]
    spoken = [x for x in dedup if x.get("kind") == "hablado"]
    tracks = [x for x in dedup if x.get("kind") == "cancion"]
    mixed = []
    di = si = ti = 0
    while di < len(drops) or si < len(spoken) or ti < len(tracks):
        if di < len(drops): mixed.append(drops[di]); di += 1
        if si < len(spoken): mixed.append(spoken[si]); si += 1
        if ti < len(tracks): mixed.append(tracks[ti]); ti += 1

    payload = {
        "items": mixed,
        "updated_at": now,
        "sources_used": sources_used,
    }
    _save_viral_cache(payload)
    return payload


def get_viral_audios(tags: list = None, kind: str = "all", region: str = "all", q: str = "", force: bool = False) -> dict:
    data = refresh_viral_audios(force=force)
    customs = [dict(x, custom=True) for x in _load_custom_audios()]
    items = customs + [dict(x) for x in (data.get("items") or [])]

    if kind in {"cancion", "musica_hablado", "hablado"}:
        items = [x for x in items if x.get("kind") == kind]
    if region in {"MX", "Global"}:
        items = [x for x in items if x.get("region") == region]

    ql = (q or "").strip().lower()
    if ql:
        items = [
            x for x in items
            if ql in (x.get("title") or "").lower()
            or ql in (x.get("artist") or "").lower()
            or ql in (x.get("why") or "").lower()
            or any(ql in t.lower() for t in (x.get("tags") or []))
        ]

    req_tags = [t.strip() for t in (tags or []) if t and t.strip()]
    req_set = set(req_tags)
    for it in items:
        it_tags = set(it.get("tags") or [])
        overlap = sorted(req_set.intersection(it_tags))
        it["matched_tags"] = overlap
        it["tag_score"] = len(overlap)
        it["cached"] = (VIRAL_AUDIO_DIR / f"{it['id']}.mp3").exists()
        if it["cached"]:
            it["cached_url"] = f"/api/viral/audio/{it['id']}?v={int((VIRAL_AUDIO_DIR / (it['id'] + '.mp3')).stat().st_mtime)}"
        else:
            it["cached_url"] = ""

    if req_set:
        items.sort(key=lambda x: (0 if x.get("custom") else 1, -int(x.get("tag_score", 0)), 0 if x.get("curated") else 1, 0 if x.get("region") == "MX" else 1))
    else:
        items.sort(key=lambda x: (0 if x.get("custom") else 1, 0 if x.get("curated") else 1))

    updated_at = float(data.get("updated_at") or 0)
    age_h = round(max(0.0, (time.time() - updated_at) / 3600.0), 1) if updated_at else 999.0
    counts = {
        "all": len(customs) + len(data.get("items") or []),
        "musica_hablado": sum(1 for x in (customs + (data.get("items") or [])) if x.get("kind") == "musica_hablado"),
        "hablado": sum(1 for x in (customs + (data.get("items") or [])) if x.get("kind") == "hablado"),
        "cancion": sum(1 for x in (customs + (data.get("items") or [])) if x.get("kind") == "cancion"),
    }
    return {
        "items": items,
        "total": len(items),
        "counts": counts,
        "updated_at": updated_at,
        "age_hours": age_h,
        "cache_ttl_hours": int(CACHE_TTL_SEC // 3600),
        "sources_used": data.get("sources_used") or [],
        "available_tags": _get_available_tags(),
        "active_tags": req_tags,
    }


def _probe_duration(path: Path) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10,
        )
        val = float((r.stdout or "").strip())
        if val > 0.5:
            return round(val, 1)
    except Exception:
        pass
    return 0.0


def detect_viral_hook_sec(audio_path: Path, duration_sec: float = 0.0, kind: str = "cancion") -> float:
    sr = 16000
    cmd = ["ffmpeg", "-v", "error", "-i", str(audio_path), "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1"]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    samples = np.frombuffer(proc.stdout, dtype=np.float32)
    if samples.size < sr // 2:
        return 0.0

    hop = 4000  # 0.25s
    fps = sr / hop
    n = len(samples) // hop
    if n < 4:
        return 0.0
    frames = samples[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-10)
    dur = duration_sec if duration_sec > 1 else (n / fps)

    # Hablados, comedia, POV o dialogos de pelicula cortos (<55s): iniciar justo donde empieza la voz sin silencio muerto
    if kind in {"hablado", "musica_hablado"} or dur <= 45.0:
        peak = float(np.max(rms))
        if peak <= 1e-6:
            return 0.0
        idx = int(np.argmax(rms > peak * 0.12))
        sec = max(0.0, (idx / fps) - 0.1)
        return round(min(sec, max(0.0, dur - 3.0)), 1)

    # Canciones largas: buscar la ventana de 16s con mayor energia (coro/drop) + ritmo
    onset = np.maximum(0.0, np.diff(rms, prepend=rms[0]))
    rms_n = rms / (np.percentile(rms, 98) + 1e-8)
    ons_n = onset / (np.percentile(onset, 98) + 1e-8)
    score = 0.68 * rms_n + 0.32 * ons_n

    win = max(8, int(16.0 * fps))
    if n <= win + 8:
        return round(max(0.0, dur * 0.2), 1)

    csum = np.cumsum(np.insert(score, 0, 0.0))
    win_scores = (csum[win:] - csum[:-win]) / win
    start_idx = max(1, int(n * 0.12))
    end_idx = min(len(win_scores) - 1, int(n * 0.82))
    if end_idx <= start_idx:
        start_idx, end_idx = 0, len(win_scores) - 1

    best_idx = start_idx + int(np.argmax(win_scores[start_idx:end_idx]))
    lookback = max(0, best_idx - int(1.5 * fps))
    if best_idx > lookback:
        jump = np.diff(rms[lookback:best_idx + 1])
        if jump.size > 0:
            best_idx = lookback + int(np.argmax(jump))

    hook = max(0.0, min(best_idx / fps, max(0.0, dur - 12.0)))
    return round(hook, 1)


def _format_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    return f"{s // 60}:{s % 60:02d}"


def get_viral_item_by_id(vid: str) -> dict:
    for it in _load_custom_audios():
        if it.get("id") == vid:
            return it
    data = _load_viral_cache()
    for it in (data.get("items") or []):
        if it.get("id") == vid:
            return it
    return {}


def find_viral_item_by_meta(title: str = "", artist: str = "", preview_url: str = "") -> dict:
    if preview_url and "/api/viral/audio/" in preview_url:
        vid = preview_url.split("/api/viral/audio/")[-1].split("?")[0].strip()
        found = get_viral_item_by_id(vid)
        if found:
            return found
    t_low = (title or "").strip().lower()
    a_low = (artist or "").strip().lower()
    for pool in (_load_custom_audios(), _load_viral_cache().get("items") or []):
        for it in pool:
            if (it.get("title") or "").strip().lower() == t_low:
                if not a_low or (it.get("artist") or "").strip().lower() == a_low:
                    return it
    return {}


def ensure_viral_audio_cached(vid: str = "", title: str = "", artist: str = "", source_url: str = "", kind: str = "cancion", preview_url: str = "", yt_query: str = "") -> dict:
    item = get_viral_item_by_id(vid) if vid else find_viral_item_by_meta(title, artist, preview_url)
    if item:
        vid = item["id"]
        title = title or item.get("title", "")
        artist = artist or item.get("artist", "")
        source_url = source_url or item.get("source_url", "")
        kind = item.get("kind", kind)
        preview_url = preview_url or item.get("preview_url", "")
        yt_query = yt_query or item.get("yt_query", "")
    if not vid:
        vid = _make_id("va", source_url or yt_query or f"{title}|{artist}")

    mp3_path = VIRAL_AUDIO_DIR / f"{vid}.mp3"

    # __VIRAL_FULL_AUDIO_V2__
    import os as _vos
    from pathlib import Path as _VPath
    for _xp in ("/opt/homebrew/bin", "/usr/local/bin", str(_VPath.home() / "ContentApp" / "venv" / "bin")):
        if _vos.path.isdir(_xp) and _xp not in _vos.environ.get("PATH", ""):
            _vos.environ["PATH"] = _xp + ":" + _vos.environ.get("PATH", "")
    _need_dl = (not mp3_path.exists()) or (mp3_path.stat().st_size < 10000)
    if not _need_dl and kind == "cancion":
        _cur_d = _probe_duration(mp3_path) or 0.0
        if 0 < _cur_d <= 35.0:
            _need_dl = True
    if _need_dl:
        _venv_yt = str(_VPath.home() / "ContentApp" / "venv" / "bin" / "yt-dlp")
        ytdlp = _ytdlp_bin() or (_venv_yt if _vos.path.exists(_venv_yt) else None)
        tmp_stem = VIRAL_AUDIO_DIR / f"tmp_{vid}"
        downloaded = None

        if ytdlp and (source_url or yt_query or title):
            if source_url:
                target = source_url
                extra_filter = []
            else:
                q_str = yt_query or (f"{artist} {title} official audio" if kind == "cancion" else title)
                target = f"ytsearch3:{q_str}"
                extra_filter = ["--max-downloads", "1", "--match-filter", "duration >= 6 & duration <= 120"] if kind != "cancion" else ["--max-downloads", "1", "--match-filter", "duration <= 420"]
            tpl = str(tmp_stem) + ".%(ext)s"
            run_cmd([ytdlp, "-q", "--no-warnings", "--no-playlist", "--max-filesize", "25M", *extra_filter, "-f", "bestaudio/best", "-o", tpl, target])
            cands = [p for p in VIRAL_AUDIO_DIR.glob(f"tmp_{vid}.*") if p.is_file() and p.stat().st_size > 8000]
            if not cands and extra_filter:
                # Reintento relajado si el filtro de duracion descarto los primeros 3
                q_str = yt_query or (f"{artist} {title} audio" if kind == "cancion" else title)
                run_cmd([ytdlp, "-q", "--no-warnings", "--no-playlist", "--max-filesize", "25M", "-f", "bestaudio/best", "-o", tpl, f"ytsearch1:{q_str}"])
                cands = [p for p in VIRAL_AUDIO_DIR.glob(f"tmp_{vid}.*") if p.is_file() and p.stat().st_size > 8000]
            if cands:
                downloaded = cands[0]

        if not downloaded and preview_url and preview_url.startswith("http"):
            raw_p = VIRAL_AUDIO_DIR / f"tmp_{vid}.m4a"
            try:
                urllib.request.urlretrieve(preview_url, str(raw_p))
                if raw_p.exists() and raw_p.stat().st_size > 8000:
                    downloaded = raw_p
            except Exception:
                pass

        if not downloaded:
            raise RuntimeError(f"No se pudo obtener el audio para '{title}'.")

        run_cmd(["ffmpeg", "-y", "-i", str(downloaded), "-ar", "44100", "-ac", "2", "-b:a", "128k", str(mp3_path)])
        for p in VIRAL_AUDIO_DIR.glob(f"tmp_{vid}.*"):
            p.unlink(missing_ok=True)
        if not mp3_path.exists() or mp3_path.stat().st_size < 8000:
            raise RuntimeError(f"FFmpeg no pudo convertir el audio para '{title}'.")

    dur = _probe_duration(mp3_path) or float((item or {}).get("duration_sec") or 30.0)
    if item and item.get("hook_analyzed") and float(item.get("duration_sec") or 0) > 1:
        hook_sec = float(item.get("hook_sec") or 0.0)
    else:
        hook_sec = detect_viral_hook_sec(mp3_path, duration_sec=dur, kind=kind)
        if item:
            if item.get("custom"):
                cust = _load_custom_audios()
                for x in cust:
                    if x.get("id") == vid:
                        x["duration_sec"] = dur; x["hook_sec"] = hook_sec; x["hook_analyzed"] = True
                _save_custom_audios(cust)
            else:
                data = _load_viral_cache()
                for x in (data.get("items") or []):
                    if x.get("id") == vid:
                        x["duration_sec"] = dur; x["hook_sec"] = hook_sec; x["hook_analyzed"] = True
                        break
                _save_viral_cache(data)

    search_label = (item or {}).get("search_copy") or (f"{title} - {artist}" if artist and kind == "cancion" else title)
    return {
        "id": vid,
        "path": str(mp3_path),
        "audio_url": f"/api/viral/audio/{vid}?v={int(mp3_path.stat().st_mtime)}",
        "duration_sec": dur,
        "hook_sec": hook_sec,
        "hook_mmss": _format_mmss(hook_sec),
        "copy_text": f"{search_label} · entrar en {_format_mmss(hook_sec)}",
    }


def import_viral_from_url(url: str, title: str = "", kind: str = "hablado", region: str = "MX") -> dict:
    clean_url = (url or "").strip()
    if not clean_url.startswith("http"):
        raise ValueError("Pega un link válido de Instagram Reel, TikTok o YouTube.")
    ytdlp = _ytdlp_bin()
    if not ytdlp:
        raise RuntimeError("No se encontró yt-dlp en el entorno.")

    vid = _make_id("vc", clean_url)
    mp3_path = VIRAL_AUDIO_DIR / f"{vid}.mp3"
    tmp_stem = VIRAL_AUDIO_DIR / f"tmp_{vid}"

    meta_title = (title or "").strip()
    creator = "Link Importado"
    cover = ""
    try:
        mproc = subprocess.run(
            [ytdlp, "--dump-single-json", "--no-warnings", "--no-playlist", clean_url],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=25,
        )
        if mproc.returncode == 0 and mproc.stdout.strip():
            md = json.loads(mproc.stdout)
            if not meta_title:
                meta_title = _clean_yt_title(md.get("title") or md.get("description") or "Audio importado")
            creator = (md.get("uploader") or md.get("channel") or md.get("extractor_key") or "Guardado").strip()
            cover = md.get("thumbnail") or ""
    except Exception:
        pass
    if not meta_title:
        meta_title = "Audio Viral Guardado"

    tpl = str(tmp_stem) + ".%(ext)s"
    run_cmd([ytdlp, "-q", "--no-warnings", "--no-playlist", "--max-filesize", "30M", "-f", "bestaudio/best", "-o", tpl, clean_url])
    cands = [p for p in VIRAL_AUDIO_DIR.glob(f"tmp_{vid}.*") if p.is_file() and p.stat().st_size > 5000]
    if not cands:
        raise RuntimeError("No se pudo extraer el audio de ese link (verifica que el Reel/TikTok sea público).")

    run_cmd(["ffmpeg", "-y", "-i", str(cands[0]), "-ar", "44100", "-ac", "2", "-b:a", "128k", str(mp3_path)])
    for p in VIRAL_AUDIO_DIR.glob(f"tmp_{vid}.*"):
        p.unlink(missing_ok=True)
    if not mp3_path.exists() or mp3_path.stat().st_size < 5000:
        raise RuntimeError("No se pudo convertir el audio importado.")

    dur = _probe_duration(mp3_path) or 20.0
    if kind not in {"cancion", "musica_hablado", "hablado"}:
        kind = "hablado"
    hook_sec = detect_viral_hook_sec(mp3_path, duration_sec=dur, kind=kind)
    plat = "Instagram" if "instagram.com" in clean_url.lower() else ("TikTok" if "tiktok.com" in clean_url.lower() else "YouTube")

    new_item = {
        "id": vid,
        "title": meta_title,
        "artist": creator,
        "kind": kind,
        "platform": plat,
        "region": region if region in {"MX", "Global"} else "MX",
        "vibe": "accion" if kind == "musica_hablado" else "humor",
        "tags": [],
        "why": f"Importado de {plat} a tu arsenal viral",
        "duration_sec": dur,
        "hook_sec": hook_sec,
        "hook_analyzed": True,
        "source_url": clean_url,
        "yt_query": meta_title,
        "preview_url": "",
        "cover": cover,
        "search_copy": meta_title,
        "source_name": f"Guardado ({plat})",
        "custom": True,
    }
    _classify_viral_with_ollama([new_item])

    cust = [x for x in _load_custom_audios() if x.get("id") != vid]
    cust.insert(0, new_item)
    _save_custom_audios(cust)
    return {
        "item": new_item,
        "audio_url": f"/api/viral/audio/{vid}?v={int(mp3_path.stat().st_mtime)}",
    }


def delete_custom_viral(vid: str) -> bool:
    cust = _load_custom_audios()
    new_cust = [x for x in cust if x.get("id") != vid]
    if len(new_cust) == len(cust):
        return False
    _save_custom_audios(new_cust)
    (VIRAL_AUDIO_DIR / f"{vid}.mp3").unlink(missing_ok=True)
    return True


def get_mesa_project_tags(mid: str) -> list:
    mdir = DATA_DIR / "mesa_edicion" / mid
    mjson = mdir / "mesa.json"
    if not mjson.exists():
        return []
    try:
        item = json.loads(mjson.read_text(encoding="utf-8"))
    except Exception:
        return []
    tags = list(item.get("tags") or [])
    if tags:
        return tags
    src_pid = item.get("source_pid") or item.get("pid") or ""
    src_name = (item.get("source_project") or "").strip().lower()
    ent_dir = DATA_DIR / "entregados"
    if ent_dir.exists():
        if src_pid and (ent_dir / src_pid / "meta.json").exists():
            try:
                m = json.loads((ent_dir / src_pid / "meta.json").read_text(encoding="utf-8"))
                if m.get("tags"):
                    return list(m["tags"])
            except Exception:
                pass
        if src_name:
            for p in ent_dir.iterdir():
                mp = p / "meta.json"
                if not mp.exists():
                    continue
                try:
                    m = json.loads(mp.read_text(encoding="utf-8"))
                    if (m.get("name") or "").strip().lower() == src_name and m.get("tags"):
                        return list(m["tags"])
                except Exception:
                    continue
    return []
