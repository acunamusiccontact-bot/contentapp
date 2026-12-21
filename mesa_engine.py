# __STEP6_EXACT_CUTS_V1__
from system_env import get_export_dir
import json, math, os, re, shutil, subprocess, textwrap, time, uuid, wave
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from color_engine import generate_clip_cube_lut
from engine import (
    VIDEO_ENC_ARGS,
    APP_DIR, DATA_DIR, MODEL_PATH, PLAN_MODEL, RAYCUE_DIR,
    build_video_vf, call_ollama, find_whisper, get_dur, run_cmd,
)
from spotify_engine import (
    detect_beats_from_audio, fetch_track_audio_temp, recommend_track_for_style,
)

MESA_DIR = DATA_DIR / "mesa_edicion"
READY_DIR = get_export_dir(create=False)
FONTS_DIR = APP_DIR / "fonts"
MESA_DIR.mkdir(parents=True, exist_ok=True)

_VIDSTAB_AVAILABLE = None

TEXT_STYLES = [
    {"id": "ig_sans", "label": "IG Clean Sans", "font": "InterMed", "file": "Inter-Medium.ttf"},
    {"id": "ig_serif", "label": "IG Editorial Serif", "font": "LoraReg", "file": "Lora-Regular.ttf"},
    {"id": "ig_sans_soft", "label": "Clean Lower", "font": "DMSansMed", "file": "DMSans-Medium.ttf"},
    {"id": "ig_serif_italic", "label": "Editorial Italic", "font": "LoraItal", "file": "Lora-Italic.ttf"},
    {"id": "combo_script", "label": "Combo Script", "font": "GreatVibes", "file": "GreatVibes-Regular.ttf"},
    {"id": "combo_heavy", "label": "COMBO BLOCK", "font": "ArchivoBlack", "file": "ArchivoBlack-Regular.ttf"},
    {"id": "combo_cond", "label": "combo alto", "font": "BarlowCond", "file": "BarlowCondensed-Bold.ttf"},
    {"id": "combo_script_white", "label": "Script Blanco", "font": "GreatVibes", "file": "GreatVibes-Regular.ttf"},
    {"id": "instrument_serif", "label": "Editorial Reel", "font": "InstrumentSerif", "file": "InstrumentSerif-Regular.ttf"},
    {"id": "instrument_italic", "label": "Vogue Italic", "font": "InstrumentItalic", "file": "InstrumentSerif-Italic.ttf"},
    {"id": "cormorant_italic", "label": "Old Money", "font": "CormorantItalic", "file": "CormorantGaramond-Italic.ttf"},
    {"id": "cormorant_sc", "label": "VALLE LUXE", "font": "CormorantSC", "file": "CormorantSC-SemiBold.ttf"},
    {"id": "playfair_luxe", "label": "Luxury Travel", "font": "PlayfairBoldItalic", "file": "PlayfairDisplay-BoldItalic.ttf"},
    {"id": "bodoni_luxe", "label": "Alta Moda", "font": "BodoniBold", "file": "BodoniModa-Bold.ttf"},
    {"id": "daily_gold", "label": "DAILY VLOGS", "font": "CinzelBold", "file": "Cinzel-Bold.ttf"},
    {"id": "space_clean", "label": "Minimal Clean", "font": "SpaceGroteskBold", "file": "SpaceGrotesk-Bold.ttf"},
    {"id": "caveat_journal", "label": "Diario Mano", "font": "CaveatSemi", "file": "Caveat-SemiBold.ttf"},
    {"id": "typewriter_mono", "label": "Máquina Film", "font": "SpecialElite", "file": "SpecialElite-Regular.ttf"},
    {"id": "retro_dump", "label": "Photo Dump", "font": "Shrikhand", "file": "Shrikhand-Regular.ttf"},
    {"id": "bebas_tall", "label": "Travel Poster", "font": "BebasNeue", "file": "BebasNeue-Regular.ttf"},
]

TEXT_FX = [
    {"id": "none", "label": "Seco", "emoji": "➖"},
    {"id": "fade", "label": "Fade Suave", "emoji": "🌫️"},
    {"id": "pop", "label": "Salto / Pop", "emoji": "💥"},
    {"id": "slide_up", "label": "Subir Suave", "emoji": "⬆️"},
    {"id": "typewriter", "label": "Mecanografía", "emoji": "⌨️"},
    {"id": "bounce", "label": "Brinco", "emoji": "🏀"},
    {"id": "flash", "label": "Golpe Zoom", "emoji": "⚡"},
]

LOCKUP_PRESETS = [
    {"id": "lockup_harmony", "label": "HARMONY + Script", "desc": "Condensada ultra alta + Pinyon Script montada abajo", "lines": 2, "sample": ["BAJO EL AGUA", "mini vlog · ep. 01", ""]},
    {"id": "lockup_elegant", "label": "ELEGANT + Sloop", "desc": "Bold ancha + caligrafía encajada abajo a la derecha", "lines": 2, "sample": ["MINI VLOG", "bajo el agua", ""]},
    {"id": "lockup_editorial", "label": "helvetica / serif.", "desc": "Sans bold apretada + serif itálica + mini ep. a la derecha", "lines": 3, "sample": ["mini vlog", "bajo el agua.", "ep. 01"]},
    {"id": "lockup_blur3", "label": "try this / BLUR / effect", "desc": "Script arriba + bloque grueso centro + condensada abajo", "lines": 3, "sample": ["mini vlog", "EN EL MAR", "episodio 01"]},
    {"id": "lockup_vlog", "label": "GUARDA / este reels", "desc": "Bold crema + Dancing Script blanca traslapada abajo", "lines": 2, "sample": ["SIN SEÑAL", "bajo el agua", ""]},
]

PHRASE_BANK_PATH = APP_DIR / "phrase_bank.json"

_DEFAULT_PHRASE_BANK_V153 = {'lockup_vlog': {'underwater': [{'l1': 'MINI VLOG', 'l2': 'bajo el agua', 'l3': 'ep. 01'}, {'l1': 'BAJO EL AGUA', 'l2': 'mini vlog', 'l3': 'ep. 01'}, {'l1': 'SIN SEÑAL', 'l2': 'en el mar', 'l3': 'ep. 01'}, {'l1': 'UN DÍA', 'l2': 'en el mar', 'l3': 'mini vlog'}, {'l1': 'MODO MAR', 'l2': 'agua helada', 'l3': 'ep. 01'}], 'underwater_turtle': [{'l1': 'MINI VLOG', 'l2': 'con tortugas', 'l3': 'ep. 01'}, {'l1': 'BAJO EL AGUA', 'l2': 'nadando con tortugas', 'l3': 'ep. 01'}], 'montana': [{'l1': 'SUBIENDO', 'l2': 'al cerro', 'l3': 'ep. 01'}, {'l1': 'PIERNAS ROTAS', 'l2': 'pero qué vista', 'l3': 'día 01'}, {'l1': 'A 2,500 M', 'l2': 'sin filtro', 'l3': 'mini vlog'}, {'l1': 'MADRUGADA', 'l2': 'en la montaña', 'l3': 'ep. 01'}, {'l1': 'PURO CERRO', 'l2': 'cero tráfico', 'l3': 'día 01'}, {'l1': 'LA SUBIDA', 'l2': 'valió todo', 'l3': 'ep. 01'}], 'camping': [{'l1': 'NOCHE DE', 'l2': 'fogata', 'l3': 'ep. 01'}, {'l1': 'CAFÉ AL', 'l2': 'amanecer', 'l3': 'campamento'}, {'l1': 'CON FRÍO', 'l2': 'pero a gusto', 'l3': 'día 01'}, {'l1': 'CASA DE', 'l2': 'campaña', 'l3': 'mini vlog'}, {'l1': 'HUMO Y', 'l2': 'estrellas', 'l3': 'noche 01'}], 'roadtrip': [{'l1': 'KILÓMETROS', 'l2': 'sin prisa', 'l3': 'ep. 01'}, {'l1': 'TANQUE LLENO', 'l2': 'y a rodar', 'l3': 'día 01'}, {'l1': 'CARRETERA', 'l2': 'abierta', 'l3': 'mini vlog'}, {'l1': 'OTRA CIUDAD', 'l2': 'mismo caos', 'l3': 'ep. 01'}, {'l1': 'VENTANA ABAJO', 'l2': 'buena música', 'l3': 'día 01'}], 'dia_vida': [{'l1': 'UN DÍA', 'l2': 'normalito', 'l3': 'mini vlog'}, {'l1': 'MI MARTES', 'l2': 'sin editar', 'l3': 'ep. 01'}, {'l1': 'CAFÉ PRIMERO', 'l2': 'luego vemos', 'l3': 'vlog'}, {'l1': 'RUTINA REAL', 'l2': 'cero pose', 'l3': 'día 01'}, {'l1': 'ASÍ SE VE', 'l2': 'mi semana', 'l3': 'ep. 01'}, {'l1': 'ENTRE CAFÉ', 'l2': 'y pendientes', 'l3': 'mini vlog'}], 'deporte': [{'l1': 'ENTRENO', 'l2': 'tempranito', 'l3': 'día 01'}, {'l1': 'SIN EXCUSA', 'l2': 'aunque duela', 'l3': 'ep. 01'}, {'l1': 'DÍA DE', 'l2': 'carrera', 'l3': 'mini vlog'}, {'l1': 'SUDARLO', 'l2': 'todo hoy', 'l3': 'día 01'}, {'l1': 'RITMO ALTO', 'l2': 'cabeza clara', 'l3': 'ep. 01'}], 'amigos': [{'l1': 'MINI VLOG', 'l2': 'con mi gente', 'l3': 'ep. 01'}, {'l1': 'PLAN DE', 'l2': 'último minuto', 'l3': 'ep. 01'}, {'l1': 'MALAS IDEAS', 'l2': 'con buenos compas', 'l3': 'día 01'}, {'l1': 'BUEN PLAN', 'l2': 'cero itinerario', 'l3': 'ep. 01'}, {'l1': 'FIN DE', 'l2': 'pura risa', 'l3': 'ep. 01'}], 'solo': [{'l1': 'BAJANDO', 'l2': 'revoluciones', 'l3': 'ep. 01'}, {'l1': 'SILENCIO', 'l2': 'necesario', 'l3': 'día 01'}, {'l1': 'A MI RITMO', 'l2': 'sin apuro', 'l3': 'mini vlog'}, {'l1': 'PAUSA REAL', 'l2': 'solo yo', 'l3': 'ep. 01'}], 'general': [{'l1': 'UN DÍA', 'l2': 'bien vivido', 'l3': 'ep. 01'}, {'l1': 'SIN PRISA', 'l2': 'este fin', 'l3': 'día 01'}, {'l1': 'LIFE LATELY', 'l2': 'mini vlog', 'l3': 'ep. 01'}, {'l1': 'LO QUE PASÓ', 'l2': 'hoy', 'l3': 'día 01'}, {'l1': 'OTRO DÍA', 'l2': 'que suma', 'l3': 'ep. 01'}]}, 'lockup_blur3': {'underwater': [{'l1': 'mini vlog', 'l2': 'BAJO EL AGUA', 'l3': 'ep. 01'}, {'l1': 'cambié el', 'l2': 'TRÁFICO', 'l3': 'por el mar'}, {'l1': 'un día', 'l2': 'SIN SEÑAL', 'l3': 'en el agua'}, {'l1': 'agua fría', 'l2': 'MENTE CLARA', 'l3': 'ep. 01'}], 'underwater_turtle': [{'l1': 'nadando', 'l2': 'CON TORTUGAS', 'l3': 'ep. 01'}, {'l1': 'bajo el agua', 'l2': 'TORTUGAS', 'l3': 'día 01'}], 'montana': [{'l1': 'subiendo', 'l2': 'LA MONTAÑA', 'l3': '6:00 am'}, {'l1': 'cero señal', 'l2': 'PURO CERRO', 'l3': 'ep. 01'}, {'l1': 'piernas rotas', 'l2': 'VISTA BRUTAL', 'l3': 'día 01'}, {'l1': 'aire frío', 'l2': 'ARRIBA', 'l3': 'mini vlog'}], 'camping': [{'l1': 'noche de', 'l2': 'FOGATA', 'l3': 'sin prisa'}, {'l1': 'café caliente', 'l2': 'CAMPING', 'l3': '6:30 am'}, {'l1': 'olor a humo', 'l2': 'CERO PRISA', 'l3': 'ep. 01'}], 'roadtrip': [{'l1': 'tanque lleno', 'l2': 'CARRETERA', 'l3': 'ep. 01'}, {'l1': 'otra parada', 'l2': 'ROADTRIP', 'l3': 'día 01'}, {'l1': 'kilómetros', 'l2': 'SIN MAPA', 'l3': 'mini vlog'}], 'dia_vida': [{'l1': 'un día', 'l2': 'EN MI VIDA', 'l3': 'sin filtro'}, {'l1': 'café primero', 'l2': 'RUTINA REAL', 'l3': 'ep. 01'}, {'l1': 'mi semana', 'l2': 'ASÍ TAL CUAL', 'l3': 'vlog'}, {'l1': 'cosas que', 'l2': 'SÍ PASAN', 'l3': 'día 01'}], 'deporte': [{'l1': 'día de', 'l2': 'ENTRENO', 'l3': 'sin excusas'}, {'l1': 'a darle', 'l2': 'DURO HOY', 'l3': 'ep. 01'}, {'l1': 'pulso arriba', 'l2': 'CARRERA', 'l3': 'día 01'}], 'amigos': [{'l1': 'plan con', 'l2': 'MI GENTE', 'l3': 'ep. 01'}, {'l1': 'cero agenda', 'l2': 'PURA RISA', 'l3': 'día 01'}, {'l1': 'malas ideas', 'l2': 'BUEN FIN', 'l3': 'ep. 01'}], 'solo': [{'l1': 'un rato', 'l2': 'CONMIGO', 'l3': 'sin prisa'}, {'l1': 'bajar el', 'l2': 'RUIDO', 'l3': 'ep. 01'}], 'general': [{'l1': 'lo mejor', 'l2': 'DE HOY', 'l3': 'ep. 01'}, {'l1': 'un fin', 'l2': 'DISTINTO', 'l3': 'día 01'}, {'l1': 'sin plan', 'l2': 'SALIÓ BIEN', 'l3': 'ep. 01'}]}, 'sticky_hook': {'underwater': ['cambié las juntas por quedarme bajo el agua todo el día', 'mi terapeuta cobra caro y el mar es gratis', 'si no contesto hoy es porque estoy abajo del agua', 'ojalá todos los lunes empezaran así'], 'montana': ['me dijeron que era caminata tranquila y casi dejo el pulmón', 'a las 5 am me arrepentí, arriba ya no tanto', 'si las piernas no tiemblan bajando, no contó', 'el mejor plan sigue siendo perderse en el cerro', 'subir sufriendo para bajar diciendo que estuvo fácil'], 'camping': ['dormir en el piso nunca se sintió tan bien', 'café quemado con frío de montaña sabe a gloria', 'oler a fogata tres días seguidos vale completamente la pena', 'cero notificaciones y el fuego haciendo todo el trabajo'], 'roadtrip': ['dijimos que íbamos cerca y acabamos tres horas lejos', 'tanque lleno, buena playlist y cero prisa por llegar', 'los mejores planes siempre empiezan en la gasolinera', 'si el viaje dura más que el destino, vamos bien'], 'dia_vida': ['así se ve un día normal cuando por fin sí me organizo', 'entre café, pendientes y tratar de que alcance el día', 'nada glamuroso, nomás sacando el día como se puede', 'mi versión productiva dura exactamente lo que dura el café', 'un martes cualquiera que terminó saliendo mejor de lo esperado'], 'deporte': ['nadie tiene ganas a las 6 am, pero igual se cumple', 'hoy dolió el doble pero la cabeza quedó en cero', 'no siempre hay motivación, pero sí terquedad', 'terminar roto pero con la conciencia tranquila'], 'amigos': ['espero que te gusten las malas ideas porque con esta banda sobran', "cada vez que decimos 'plan tranqui' termina pasando esto", 'cero logística, 100% risa', "si me escuchas decir 'qué puede salir mal', empieza a grabar"], 'solo': ['a veces el mejor plan del fin es no ver a nadie', 'bajarle el volumen a todo aunque sea un par de horas', 'hacer cosas solo te arregla la cabeza más rápido de lo que crees'], 'general': ['mi problema es que creo que todos los días deberían verse así', 'espero que te gusten las malas ideas porque tengo muchas', 'nadie planeó esto y fue lo mejor de la semana', "si me escuchas decir 'ya qué', empieza a grabar"]}, 'story': {'underwater': [['Llegamos temprano', 'el agua helada', 'y nadie quería salir'], ['Cero señal', 'puro azul', 'repetiría mañana']], 'montana': [['Madrugada helada', 'la subida pesada', 'pero mira arriba'], ['Dijimos ruta corta', 'tres horas después', 'valió cada paso']], 'camping': [['Armar todo antes del sol', 'fuego y café', 'noche perfecta'], ['Frío brutal', 'buena fogata', 'dormí mejor que en casa']], 'roadtrip': [['Tanque lleno', 'cero mapa', 'parando donde se antoje'], ['Salimos sin hora', 'kilómetros de plática', 'llegamos de noche']], 'dia_vida': [['Café primero', 'sacar pendientes', 'y cerrar bien el día'], ['Arranqué tarde', 'me puse las pilas', 'al final sí rindió']], 'deporte': [['Cero ganas al inicio', 'apretar dientes', 'qué bien se siente acabar'], ['Calentar rápido', 'subir el ritmo', 'otro día cumplido']], 'amigos': [['Empezó tranquilo', "alguien dijo 'y si...'", 'terminó épico'], ['Sin plan', 'puro desmadre', 'la mejor compañía']], 'solo': [['Salí sin prisa', 'cero ruido', 'regresé como nuevo']], 'general': [['Sin plan', 'todo salió bien', 'repetiría mañana'], ['Empezó normal', 'se puso bueno', 'buen cierre de día']]}, 'approved_by_user': []}

def _load_phrase_bank() -> dict:
    data = None
    if PHRASE_BANK_PATH.exists():
        try:
            data = json.loads(PHRASE_BANK_PATH.read_text(encoding="utf-8"))
        except Exception:
            data = None
    if not isinstance(data, dict) or "montana" not in (data.get("lockup_vlog") or {}) or "dia_vida" not in (data.get("lockup_vlog") or {}):
        approved = list((data or {}).get("approved_by_user") or [])
        migrated = json.loads(json.dumps(_DEFAULT_PHRASE_BANK_V153, ensure_ascii=False))
        migrated["approved_by_user"] = approved
        try:
            PHRASE_BANK_PATH.parent.mkdir(parents=True, exist_ok=True)
            PHRASE_BANK_PATH.write_text(json.dumps(migrated, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        return migrated
    return data

def _save_phrase_bank(data: dict):
    PHRASE_BANK_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False))

def _load_font_file(filename: str, size: int) -> ImageFont.FreeTypeFont:
    cands = [
        str(FONTS_DIR / filename),
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ]
    for fp in cands:
        if os.path.exists(fp) and os.path.getsize(fp) > 8000:
            try:
                return ImageFont.truetype(fp, max(8, int(size)))
            except Exception:
                continue
    return ImageFont.load_default()

def _measure_tracked_text(draw: ImageDraw.ImageDraw, text: str, font, tracking: float = 0.0):
    if not text:
        return 0, 10, 0, 0
    if abs(tracking) < 0.2:
        bb = draw.textbbox((0, 0), text, font=font)
        return bb[2] - bb[0], bb[3] - bb[1], bb[0], bb[1]
    x = 0.0
    min_y, max_y, min_x, max_x = 1e9, -1e9, 1e9, -1e9
    for ch in text:
        bb = draw.textbbox((x, 0), ch, font=font)
        min_x, min_y = min(min_x, bb[0]), min(min_y, bb[1])
        max_x, max_y = max(max_x, bb[2]), max(max_y, bb[3])
        x += draw.textlength(ch, font=font) + tracking
    return int(round(max_x - min_x)), int(round(max_y - min_y)), int(round(min_x)), int(round(min_y))

def _draw_tracked_text(draw: ImageDraw.ImageDraw, pos: tuple, text: str, font, fill, tracking: float = 0.0, shadow_col=None, shadow_off=(0, 0), stroke_w=0, stroke_col=None):
    x0, y0 = pos
    if abs(tracking) < 0.2:
        if shadow_col:
            draw.text((x0 + shadow_off[0], y0 + shadow_off[1]), text, font=font, fill=shadow_col)
        if stroke_w > 0 and stroke_col:
            draw.text((x0, y0), text, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=stroke_col)
        else:
            draw.text((x0, y0), text, font=font, fill=fill)
        return
    x = float(x0)
    for ch in text:
        if shadow_col:
            draw.text((x + shadow_off[0], y0 + shadow_off[1]), ch, font=font, fill=shadow_col)
        if stroke_w > 0 and stroke_col:
            draw.text((x, y0), ch, font=font, fill=fill, stroke_width=stroke_w, stroke_fill=stroke_col)
        else:
            draw.text((x, y0), ch, font=font, fill=fill)
        x += draw.textlength(ch, font=font) + tracking

def _render_lockup_sprite(cfg: dict, W: int, H: int):
    """Renderiza una composicion tipografica INTEGRADA (traslape real + 2 colores independientes) en una sola capa RGBA."""
    lk = (cfg.get("lockup") or cfg.get("style") or "lockup_harmony").strip().lower()
    l1 = (cfg.get("line1") or "").strip()
    l2 = (cfg.get("line2") or "").strip()
    l3 = (cfg.get("line3") or "").strip()
    if not l1 and not l2:
        raw = (cfg.get("text") or "").strip()
        if not raw:
            return None
        parts = [p.strip() for p in re.split(r"\n|\|", raw) if p.strip()]
        l1 = parts[0] if len(parts) > 0 else raw
        l2 = parts[1] if len(parts) > 1 else ""
        l3 = parts[2] if len(parts) > 2 else ""

    scale = max(0.45, min(1.85, float(cfg.get("size", 100) or 100) / 100.0))
    ref_w = min(W, int(H * 0.72)) if W > H else W
    base = int(ref_w * 0.105 * scale)
    col1 = (cfg.get("color") or "").strip()
    col2 = (cfg.get("color2") or "").strip()
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10), (0, 0, 0, 0)))

    if lk == "lockup_harmony":
        t1, t2 = l1.upper(), l2
        f1 = _load_font_file("BigShouldersDisplay-ExtraBold.ttf", int(base * 1.95))
        f2 = _load_font_file("PinyonScript-Regular.ttf", int(base * 0.88))
        c1 = _hex_to_rgba(col1, (255, 244, 184, 255))
        c2 = _hex_to_rgba(col2 or col1, (255, 244, 184, 255))
        w1, h1, ox1, oy1 = _measure_tracked_text(probe, t1, f1, tracking=-base * 0.02)
        w2, h2, ox2, oy2 = _measure_tracked_text(probe, t2, f2)
        overlap = int(h1 * 0.26)
        pad = int(base * 0.45)
        bw = int(round(float((max(w1, w2) + pad * 2 + 1)))) & int(round(float(~1)))
        bh = int(round(float((h1 + max(0, h2 - overlap) + pad * 2 + 1)))) & int(round(float(~1)))
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        _draw_tracked_text(dr, ((bw - w1) // 2 - ox1, pad - oy1), t1, f1, c1, tracking=-base * 0.02, shadow_col=(0, 0, 0, 145), shadow_off=(3, 4))
        if t2:
            _draw_tracked_text(dr, ((bw - w2) // 2 - ox2, pad + h1 - overlap - oy2), t2, f2, c2, shadow_col=(0, 0, 0, 215), shadow_off=(2, 3), stroke_w=1, stroke_col=(0, 0, 0, 130))

    elif lk == "lockup_elegant":
        t1, t2 = l1.upper(), l2
        f1 = _load_font_file("Inter-Black.ttf", int(base * 1.12))
        f2 = _load_font_file("AlexBrush-Regular.ttf", int(base * 1.05))
        c1 = _hex_to_rgba(col1, (255, 243, 174, 255))
        c2 = _hex_to_rgba(col2 or col1, (255, 243, 174, 255))
        w1, h1, ox1, oy1 = _measure_tracked_text(probe, t1, f1, tracking=-base * 0.03)
        w2, h2, ox2, oy2 = _measure_tracked_text(probe, t2, f2)
        overlap = int(h1 * 0.20)
        pad = int(base * 0.48)
        bw = int(round(float((max(w1, w2 + int(w1 * 0.14)) + pad * 2 + 1)))) & int(round(float(~1)))
        bh = int(round(float((h1 + max(0, h2 - overlap) + pad * 2 + 1)))) & int(round(float(~1)))
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        _draw_tracked_text(dr, ((bw - w1) // 2 - ox1, pad - oy1), t1, f1, c1, tracking=-base * 0.03, shadow_col=(0, 0, 0, 130), shadow_off=(2, 3))
        if t2:
            right_edge = (bw + w1) // 2
            x2 = max(pad, right_edge - w2 - int(w1 * 0.04)) - ox2
            _draw_tracked_text(dr, (x2, pad + h1 - overlap - oy2), t2, f2, c2, shadow_col=(0, 0, 0, 175), shadow_off=(2, 3))

    elif lk == "lockup_editorial":
        t1, t2, t3 = l1.lower(), l2.lower(), l3.lower()
        f1 = _load_font_file("Inter-Black.ttf", int(base * 1.15))
        f2 = _load_font_file("InstrumentSerif-Italic.ttf", int(base * 1.22))
        f3 = _load_font_file("Inter-Black.ttf", int(base * 0.34))
        c1 = _hex_to_rgba(col1, (255, 255, 255, 255))
        c2 = _hex_to_rgba(col2 or col1, (255, 255, 255, 255))
        w1, h1, ox1, oy1 = _measure_tracked_text(probe, t1, f1, tracking=-base * 0.065)
        w2, h2, ox2, oy2 = _measure_tracked_text(probe, t2, f2, tracking=-base * 0.02)
        stack_lines = [s.strip() for s in t3.splitlines() if s.strip()] if "\n" in t3 else ([t3] if t3 else [])
        w3, h3 = 0, 0
        for sl in stack_lines:
            sw, sh, _, _ = _measure_tracked_text(probe, sl, f3, tracking=-base * 0.015)
            w3 = max(w3, sw); h3 += sh + max(2, int(base * 0.05))
        gap_x = int(base * 0.28) if stack_lines else 0
        bot_w, bot_h = w2 + gap_x + w3, max(h2, h3)
        overlap = int(h1 * 0.14)
        pad = int(base * 0.42)
        bw = int(round(float((max(w1, bot_w) + pad * 2 + 1)))) & int(round(float(~1)))
        bh = int(round(float((h1 + max(0, bot_h - overlap) + pad * 2 + 1)))) & int(round(float(~1)))
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        left_block = (bw - max(w1, bot_w)) // 2
        _draw_tracked_text(dr, (left_block - ox1, pad - oy1), t1, f1, c1, tracking=-base * 0.065, shadow_col=(0, 0, 0, 145), shadow_off=(2, 3))
        if t2:
            _draw_tracked_text(dr, (left_block - ox2, pad + h1 - overlap - oy2), t2, f2, c2, tracking=-base * 0.02, shadow_col=(0, 0, 0, 145), shadow_off=(2, 3))
        if stack_lines:
            rx = left_block + max(w1, bot_w) - w3
            cy = pad + h1 - int(overlap * 0.3)
            for sl in stack_lines:
                sw, sh, sox, soy = _measure_tracked_text(probe, sl, f3, tracking=-base * 0.015)
                _draw_tracked_text(dr, (rx + (w3 - sw) - sox, cy - soy), sl, f3, c2, tracking=-base * 0.015, shadow_col=(0, 0, 0, 145), shadow_off=(1, 2))
                cy += sh + max(2, int(base * 0.06))

    elif lk == "lockup_blur3":
        t1, t2, t3 = l1.lower(), l2.upper(), l3.lower()
        f1 = _load_font_file("GreatVibes-Regular.ttf", int(base * 0.92))
        f2 = _load_font_file("ArchivoBlack-Regular.ttf", int(base * 1.38))
        f3 = _load_font_file("BarlowCondensed-Bold.ttf", int(base * 0.78))
        c_top = _hex_to_rgba(col1, (254, 240, 110, 255))
        c_mid = _hex_to_rgba(col2 or col1, (254, 240, 110, 255))
        c_red = (196, 30, 58, 240)
        w1, h1, ox1, oy1 = _measure_tracked_text(probe, t1, f1)
        w2, h2, ox2, oy2 = _measure_tracked_text(probe, t2, f2, tracking=base * 0.02)
        w3, h3, ox3, oy3 = _measure_tracked_text(probe, t3, f3, tracking=base * 0.07)
        ov_top = int(h1 * 0.30) if t1 else 0
        gap_bot = int(base * 0.12) if t3 else 0
        pad = int(base * 0.45)
        bw = int(round(float((max(w1, w2, w3) + pad * 2 + 1)))) & int(round(float(~1)))
        bh = int(round(float(((h1 - ov_top if t1 else 0) + h2 + (h3 + gap_bot if t3 else 0) + pad * 2 + 1)))) & int(round(float(~1)))
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        y2_top = pad + (h1 - ov_top if t1 else 0)
        if t2:
            _draw_tracked_text(dr, ((bw - w2) // 2 - ox2, y2_top - oy2), t2, f2, c_mid, tracking=base * 0.02, shadow_col=c_red, shadow_off=(max(3, int(base * 0.055)), max(3, int(base * 0.06))), stroke_w=1, stroke_col=c_red)
        if t3:
            _draw_tracked_text(dr, ((bw - w3) // 2 - ox3, y2_top + h2 + gap_bot - oy3), t3, f3, c_mid, tracking=base * 0.07, shadow_col=c_red, shadow_off=(max(2, int(base * 0.045)), max(2, int(base * 0.05))), stroke_w=1, stroke_col=c_red)
        if t1:
            _draw_tracked_text(dr, ((bw - w1) // 2 - ox1, pad - oy1), t1, f1, c_top, shadow_col=c_red, shadow_off=(max(2, int(base * 0.04)), max(2, int(base * 0.045))), stroke_w=1, stroke_col=c_red)

    else:  # lockup_vlog (GUARDA / este reels)
        t1, t2 = l1.upper(), l2.lower()
        f1 = _load_font_file("Inter-Black.ttf", int(base * 1.02))
        f2 = _load_font_file("DancingScript-Bold.ttf", int(base * 0.90))
        c1 = _hex_to_rgba(col1, (254, 240, 138, 255))
        c2 = _hex_to_rgba(col2, (255, 255, 255, 255))
        w1, h1, ox1, oy1 = _measure_tracked_text(probe, t1, f1, tracking=-base * 0.02)
        w2, h2, ox2, oy2 = _measure_tracked_text(probe, t2, f2)
        overlap = int(h1 * 0.26)
        pad = int(base * 0.45)
        bw = int(round(float((max(w1, w2 + int(base * 0.4)) + pad * 2 + 1)))) & int(round(float(~1)))
        bh = int(round(float((h1 + max(0, h2 - overlap) + pad * 2 + 1)))) & int(round(float(~1)))
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        _draw_tracked_text(dr, ((bw - w1) // 2 - ox1, pad - oy1), t1, f1, c1, tracking=-base * 0.02, shadow_col=(0, 0, 0, 165), shadow_off=(2, 3))
        if t2:
            x2 = min(bw - pad - w2, (bw - w2) // 2 + int(w1 * 0.14)) - ox2
            _draw_tracked_text(dr, (x2, pad + h1 - overlap - oy2), t2, f2, c2, shadow_col=(0, 0, 0, 210), shadow_off=(2, 3))

    return {"im": im, "draw_partial": lambda _n=None: im, "bw": im.width, "bh": im.height, "total_chars": max(1, len(l1) + len(l2) + len(l3))}



def has_vidstab() -> bool:
    global _VIDSTAB_AVAILABLE
    if _VIDSTAB_AVAILABLE is None:
        r = run_cmd(["ffmpeg", "-hide_banner", "-filters"])
        out = (r.stdout or "") + (r.stderr or "")
        _VIDSTAB_AVAILABLE = ("vidstabdetect" in out) and ("vidstabtransform" in out)
    return _VIDSTAB_AVAILABLE

def has_audio_stream(path: Path) -> bool:
    r = run_cmd(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)])
    return bool((r.stdout or "").strip())

def pick_default_text_style(estilo: str) -> str:
    low = (estilo or "").lower()
    if "nostalgia" in low: return "nostalgia_italic"
    if "cine" in low: return "cine_serif"
    if "vlog" in low or "doc" in low: return "daily_gold"
    if "humor" in low: return "retro_dump"
    return "accion_bold"

def _hex_to_rgba(hx: str, default_rgba: tuple) -> tuple:
    s = (hx or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
        except Exception:
            pass
    return default_rgba


# __FONTBOOK_SCANNER_V1__
_SYSTEM_FONTS_CACHE = None
_SYSTEM_FONT_PATHS = {}

_SYS_SUPP_SKIP = (
    "wingdings", "webdings", "zapfdingbats", "symbol", "braille", "emoji",
    "ornaments", "khmer", "lao", "myanmar", "sinhala", "tamil", "telugu",
    "kannada", "malayalam", "gujarati", "gurmukhi", "devanagari", "bengali",
    "oriya", "hebrew", "arabic", "naskh", "farisi", "baghdad", "damascus",
    "mishafi", "sana", "diwan", "kufi", "nadeem", "waseem", "ayuthaya",
    "krungthep", "sathu", "silom", "thonburi", "sukhumvit", "applegothic",
    "applemyungjo", "songti", "stheiti", "kaiti", "pingfang", "hiragino",
    "georgian", "armenian", "cherokee", "euphemia", "plantagenet", "inai",
    "shree", "kohinoor", "galvji", "mukta", "noto", "decotype", "corsiva",
    "al bayan", "al nile", "al tarikh", "beirut", "farah", "geez", "kailasa",
    "kefa", "mshtakan", "muna", "new peninim", "raanana", "stix", "arialhb",
)

def _clean_font_label(stem: str) -> str:
    import re as _re
    s = stem.replace("_", " ").replace("-", " ")
    s = _re.sub(r'([a-z])([A-Z])', r'\1 \2', s)
    s = _re.sub(r'\s+', ' ', s).strip()
    return s or stem

def list_system_fonts(force_refresh: bool = False) -> list:
    global _SYSTEM_FONTS_CACHE, _SYSTEM_FONT_PATHS
    if _SYSTEM_FONTS_CACHE is not None and not force_refresh:
        return _SYSTEM_FONTS_CACHE
    import hashlib as _hashlib
    from pathlib import Path as _Path

    dirs = [
        ("FontBook (Usuario)", 0, _Path.home() / "Library" / "Fonts", False),
        ("FontBook (Mac)", 1, _Path("/Library/Fonts"), False),
        ("macOS", 2, _Path("/System/Library/Fonts/Supplemental"), True),
    ]
    found = []
    paths_map = {}
    seen_labels = set()

    for src_name, prio, root_dir, filter_supp in dirs:
        if not root_dir.exists():
            continue
        try:
            files = sorted(root_dir.rglob("*"), key=lambda x: x.name.lower())
        except Exception:
            continue
        for fp in files:
            try:
                if not fp.is_file():
                    continue
                if fp.name.startswith(".") or fp.name.startswith("_"):
                    continue
                ext = fp.suffix.lower()
                if ext not in {".ttf", ".otf"}:
                    continue
                if fp.stat().st_size < 8000:
                    continue
                low = fp.stem.lower()
                if filter_supp and any(sk in low for sk in _SYS_SUPP_SKIP):
                    continue
                label = _clean_font_label(fp.stem)
                lkey = label.lower()
                if lkey in seen_labels:
                    continue
                seen_labels.add(lkey)
                h = _hashlib.md5(str(fp.resolve()).encode("utf-8")).hexdigest()[:10]
                fid = f"sysfont_{h}"
                paths_map[fid] = fp.resolve()
                found.append({
                    "id": fid,
                    "label": label,
                    "font": f"SysFont_{h}",
                    "file": fp.name,
                    "source": src_name,
                    "priority": prio,
                    "fmt": "opentype" if ext == ".otf" else "truetype",
                    "url": f"/api/fonts/system/{fid}",
                })
            except Exception:
                continue

    found.sort(key=lambda x: (x["priority"], x["label"].lower()))
    _SYSTEM_FONTS_CACHE = found
    _SYSTEM_FONT_PATHS = paths_map
    return found

def resolve_system_font_path(font_id: str):
    fid = (font_id or "").strip()
    if not fid.startswith("sysfont_"):
        return None
    if _SYSTEM_FONTS_CACHE is None:
        list_system_fonts(False)
    p = _SYSTEM_FONT_PATHS.get(fid)
    if p and p.exists():
        return p
    list_system_fonts(True)
    p = _SYSTEM_FONT_PATHS.get(fid)
    return p if (p and p.exists()) else None

def load_font(style: str, size: int) -> ImageFont.FreeTypeFont:
    st_info = next((s for s in TEXT_STYLES if s["id"] == style), None)
    cands = []
    if style and str(style).startswith("sysfont_"):
        _sfp = resolve_system_font_path(style)
        if _sfp:
            cands.append(str(_sfp))
    if st_info and st_info.get("file"):
        cands.append(str(FONTS_DIR / st_info["file"]))
    cands += [
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/HelveticaNeue.ttc",
    ]
    for fp in cands:
        if os.path.exists(fp) and os.path.getsize(fp) > 8000:
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()

def _style_visuals(style: str, base_px: int, color_override: str = ""):
    fill_col = (255, 255, 255, 255)
    stroke_col = (15, 15, 18, 255)
    stroke_w = 0
    upper = False
    shadow_col = (0, 0, 0, 170)
    shadow_mult = 0.055

    if style in ("combo_script", "combo_heavy", "combo_cond"):
        fill_col = (254, 240, 110, 255)       # Amarillo calido exacto "try this / BLUR / effect"
        shadow_col = (196, 30, 58, 238)       # Sombra rojo/carmesi limpia
        stroke_col = (196, 30, 58, 195)
        stroke_w = max(1, int(base_px * 0.018))
        shadow_mult = 0.048
        upper = (style == "combo_heavy")
    elif style == "combo_script_white":
        fill_col = (255, 253, 245, 255)
        shadow_col = (0, 0, 0, 165)
    elif style in ("ig_sans", "ig_sans_soft", "ig_serif", "ig_serif_italic"):
        fill_col = (255, 255, 255, 255)
        shadow_col = (0, 0, 0, 155)
    elif style == "cormorant_italic":
        fill_col = (249, 245, 236, 255)
    elif style == "cormorant_sc":
        fill_col, upper = (234, 217, 177, 255), True
    elif style in ("instrument_serif", "instrument_italic", "playfair_luxe"):
        fill_col = (255, 253, 248, 255)
    elif style == "bodoni_luxe":
        fill_col, upper = (255, 255, 255, 255), True
    elif style == "daily_gold":
        fill_col, upper = (229, 193, 94, 255), True
    elif style == "retro_dump":
        fill_col, stroke_col, stroke_w = (253, 224, 71, 255), (220, 52, 46, 255), max(3, int(base_px * 0.08))
    elif style == "bebas_tall":
        fill_col, upper = (255, 255, 255, 255), True
    elif style == "typewriter_mono":
        fill_col = (248, 244, 230, 255)

    if color_override:
        fill_col = _hex_to_rgba(color_override, fill_col)
    return fill_col, stroke_col, stroke_w, upper, shadow_col, shadow_mult



def render_text_sprite(cfg: dict, W: int, H: int):
    if cfg.get("kind") == "lockup" or str(cfg.get("style", "")).startswith("lockup_") or cfg.get("lockup"):
        return _render_lockup_sprite(cfg, W, H)
    txt = (cfg.get("text") or "").strip()
    if not txt:
        return None
    style = cfg.get("style", "ig_sans")
    size_pct = max(40, min(200, int(cfg.get("size", 100))))
    base_px = int(W * (0.036 + (size_pct / 100.0) * 0.036))
    font = load_font(style, base_px)
    fill_col, stroke_col, stroke_w, upper, shadow_col, shadow_mult = _style_visuals(style, base_px, cfg.get("color", ""))
    if upper:
        txt = txt.upper()

    max_chars = max(10, int(W * 0.82 / max(10, base_px * 0.56)))
    lines = []
    for para in txt.splitlines():
        lines.extend(textwrap.wrap(para, width=max_chars) or [""])
    lines = lines[:5]
    final_txt = "\n".join(lines)
    spacing = int(base_px * 0.22)
    shadow_off = max(2, int(base_px * shadow_mult))

    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10), (0, 0, 0, 0)))
    bbox = probe.multiline_textbbox((0, 0), final_txt, font=font, align="center", spacing=spacing, stroke_width=stroke_w)
    tw, th = max(2, bbox[2] - bbox[0]), max(2, bbox[3] - bbox[1])
    pad = max(24, stroke_w * 2 + shadow_off + 20)
    bw = int(round(float(((tw + pad * 2) + 1)))) & int(round(float(~1)))
    bh = int(round(float(((th + pad * 2) + 1)))) & int(round(float(~1)))

    def draw_partial(char_limit: int = None) -> Image.Image:
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        dr = ImageDraw.Draw(im)
        if char_limit is None:
            tx, ty = pad - bbox[0], pad - bbox[1]
            dr.multiline_text((tx + shadow_off, ty + shadow_off), final_txt, font=font, fill=shadow_col, align="center", spacing=spacing)
            if stroke_w > 0:
                dr.multiline_text((tx, ty), final_txt, font=font, fill=fill_col, align="center", spacing=spacing, stroke_width=stroke_w, stroke_fill=stroke_col)
            else:
                dr.multiline_text((tx, ty), final_txt, font=font, fill=fill_col, align="center", spacing=spacing)
            return im

        rem = max(1, int(char_limit))
        cur_y = pad - bbox[1]
        for ln in lines:
            if rem <= 0:
                break
            full_bb = dr.textbbox((0, 0), ln or " ", font=font, stroke_width=stroke_w)
            full_w = full_bb[2] - full_bb[0]
            line_h = (full_bb[3] - full_bb[1])
            lx = (bw - full_w) / 2.0 - full_bb[0]
            sub = ln[:rem]
            rem -= (len(ln) + 1)
            if sub:
                dr.text((lx + shadow_off, cur_y + shadow_off), sub, font=font, fill=shadow_col)
                if stroke_w > 0:
                    dr.text((lx, cur_y), sub, font=font, fill=fill_col, stroke_width=stroke_w, stroke_fill=stroke_col)
                else:
                    dr.text((lx, cur_y), sub, font=font, fill=fill_col)
            cur_y += line_h + spacing
        return im

    return {"im": draw_partial(None), "draw_partial": draw_partial, "bw": bw, "bh": bh, "total_chars": max(1, len(final_txt))}


def _render_fx_mov(frames_dir: Path, fps: int, out_mov: Path) -> bool:
    run_cmd([
        "ffmpeg", "-y", "-framerate", str(fps),
        "-i", str(frames_dir / "f_%03d.png"),
        "-c:v", "png", "-pix_fmt", "rgba", str(out_mov)
    ])
    return out_mov.exists() and out_mov.stat().st_size > 1000


# __STEP4_PHOTO_OVERLAYS_V1__
def _convert_uploaded_photo_to_png(src_path: Path, dst_png: Path) -> Path:
    """Convierte cualquier foto (JPG/PNG/WebP/HEIC) a PNG limpio con orientación EXIF corregida."""
    from PIL import Image, ImageOps
    try:
        with Image.open(src_path) as im:
            im = ImageOps.exif_transpose(im).convert("RGBA")
            im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            im.save(dst_png, "PNG")
            return dst_png
    except Exception:
        # Fallback nativo de macOS para HEIC/HEIF
        r = subprocess.run(["/usr/bin/sips", "-s", "format", "png", str(src_path), "--out", str(dst_png)], capture_output=True, text=True)
        if r.returncode == 0 and dst_png.exists():
            with Image.open(dst_png) as im:
                im = ImageOps.exif_transpose(im).convert("RGBA")
                im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                im.save(dst_png, "PNG")
            return dst_png
        raise RuntimeError("Formato de imagen no soportado.")


def apply_photo_overlays_to_video(in_mp4: Path, out_mp4: Path, photo_overlays: list, mdir: Path, W: int, H: int, tmp_dir: Path) -> bool:
    """Quema los photo_overlays sobre in_mp4 usando Pillow RGBA + FFmpeg overlay con enable=between(t,start,end)."""
    from PIL import Image, ImageDraw, ImageOps
    if not photo_overlays:
        return False
    valid_layers = []
    ph_dir = mdir / "photo_overlays"
    for idx, ph in enumerate(photo_overlays):
        if not isinstance(ph, dict):
            continue
        fname = str(ph.get("file") or "").strip()
        cand = Path(ph.get("path") or "") if ph.get("path") else (ph_dir / fname)
        if not cand.exists() and fname:
            cand = ph_dir / Path(fname).name
        if not cand.exists():
            continue
        st = max(0.0, float(ph.get("start", 0.0) or 0.0))
        en = max(st + 0.15, float(ph.get("end", st + 3.0) or (st + 3.0)))
        x_pct = max(0.0, min(100.0, float(ph.get("x", 50.0) if ph.get("x") is not None else 50.0)))
        y_pct = max(0.0, min(100.0, float(ph.get("y", 50.0) if ph.get("y") is not None else 50.0)))
        scale_pct = max(8.0, min(120.0, float(ph.get("scale", 42.0) or 42.0)))
        opacity = max(5.0, min(100.0, float(ph.get("opacity", 100.0) if ph.get("opacity") is not None else 100.0))) / 100.0
        radius = max(0, min(120, int(ph.get("radius", 16) or 0)))
        rot = float(ph.get("rotation", 0.0) or 0.0)

        try:
            with Image.open(cand) as im:
                im = ImageOps.exif_transpose(im).convert("RGBA")
                target_w = max(32, int(W * (scale_pct / 100.0)))
                ratio = target_w / float(max(1, im.width))
                target_h = max(32, int(im.height * ratio))
                im = im.resize((target_w, target_h), Image.Resampling.LANCZOS)

                if radius > 0:
                    rad_px = int(min(radius * (W / 540.0), min(target_w, target_h) / 2))
                    mask = Image.new("L", (target_w, target_h), 0)
                    draw = ImageDraw.Draw(mask)
                    draw.rounded_rectangle((0, 0, target_w - 1, target_h - 1), radius=rad_px, fill=255)
                    alpha = im.getchannel("A")
                    im.putalpha(Image.fromarray(np.minimum(np.array(alpha), np.array(mask))))

                if opacity < 0.999:
                    alpha = im.getchannel("A")
                    arr = (np.array(alpha, dtype=np.float32) * opacity).clip(0, 255).astype(np.uint8)
                    im.putalpha(Image.fromarray(arr))

                if abs(rot) > 0.2:
                    # En CSS rotate(deg) gira en sentido horario; Pillow rotate() gira antihorario
                    im = im.rotate(-rot, expand=True, resample=Image.Resampling.BICUBIC)

                sprite = tmp_dir / f"ph_ov_{idx}.png"
                im.save(sprite, "PNG")
                px = int((x_pct / 100.0) * W - im.width / 2.0)
                py = int((y_pct / 100.0) * H - im.height / 2.0)
                valid_layers.append((sprite, px, py, st, en))
        except Exception:
            continue

    if not valid_layers:
        return False

    cmd = ["ffmpeg", "-y", "-i", str(in_mp4)]
    for sp, _, _, _, _ in valid_layers:
        cmd += ["-i", str(sp)]

    fparts = []
    cur = "[0:v]"
    for idx, (_, px, py, st, en) in enumerate(valid_layers):
        inp = f"[{idx + 1}:v]"
        nxt = f"[pv{idx}]" if idx < len(valid_layers) - 1 else "[vout]"
        fparts.append(f"{cur}{inp}overlay=x={px}:y={py}:enable='between(t,{st:.3f},{en:.3f})'{nxt}")
        cur = nxt

    enc = list(VIDEO_ENC_ARGS) if "VIDEO_ENC_ARGS" in globals() else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
    cmd += ["-filter_complex", ";".join(fparts), "-map", "[vout]", "-map", "0:a?", *enc, "-pix_fmt", "yuv420p", "-c:a", "copy", str(out_mp4)]
    run_cmd(cmd)
    return out_mp4.exists() and out_mp4.stat().st_size > 2500

def apply_text_overlays_to_video(cur_vid: Path, overlays: list, W: int, H: int, out_mp4: Path, tmp_dir: Path) -> Path:
    vid_dur = max(0.5, get_dur(cur_vid))
    valid_ovs = []
    for ov in (overlays or []):
        txt = (ov.get("text") or "").strip()
        if not txt:
            continue
        ts = max(0.0, float(ov.get("start", 0.0)))
        te = min(vid_dur, max(ts + 0.25, float(ov.get("end", ts + 3.0))))
        if ts < vid_dur - 0.05 and te > ts + 0.15:
            valid_ovs.append({**ov, "start": round(ts, 3), "end": round(te, 3)})
    if not valid_ovs:
        return cur_vid

    inputs = ["-i", str(cur_vid)]
    fc_parts = []
    cur_lbl = "[0:v]"
    inp_idx = 1

    for idx, ov in enumerate(valid_ovs):
        sp = render_text_sprite(ov, W, H)
        if not sp:
            continue
        im, bw, bh = sp["im"], sp["bw"], sp["bh"]
        cx = int(np.clip(float(ov.get("x", 0.5)), 0.08, 0.92) * W)
        cy = int(np.clip(float(ov.get("y", 0.44)), 0.08, 0.92) * H)
        ox = int(np.clip(cx - bw / 2, 0, max(0, W - bw)))
        oy = int(np.clip(cy - bh / 2, 0, max(0, H - bh)))

        t_s, t_e = ov["start"], ov["end"]
        dur = max(0.2, t_e - t_s)
        fx = (ov.get("fx") or "none").strip().lower()

        hold_png = tmp_dir / f"ov_{idx}_hold.png"
        im.save(hold_png, "PNG")

        if fx in ("pop", "flash", "typewriter"):
            fdir = tmp_dir / f"ov_{idx}_frames"
            fdir.mkdir(exist_ok=True)
            anim_mov = tmp_dir / f"ov_{idx}_anim.mov"
            if fx == "typewriter":
                fps = 15
                anim_dur = min(2.2, max(0.35, dur * 0.72))
                n_fr = max(4, int(round(anim_dur * fps)))
                for fi in range(n_fr):
                    chars = max(1, int(round(((fi + 1) / n_fr) * sp["total_chars"])))
                    sp["draw_partial"](chars).save(fdir / f"f_{fi:03d}.png", "PNG")
                ox_a, oy_a = ox, oy
            else:
                fps = 30
                anim_dur = min(0.38 if fx == "pop" else 0.24, dur * 0.55)
                n_fr = max(4, int(round(anim_dur * fps)))
                cw = int(round(float(((int(bw * 1.46)) + 1)))) & int(round(float(~1)))
                ch = int(round(float(((int(bh * 1.46)) + 1)))) & int(round(float(~1)))
                ox_a = int(np.clip(cx - cw / 2, 0, max(0, W - cw)))
                oy_a = int(np.clip(cy - ch / 2, 0, max(0, H - ch)))
                for fi in range(n_fr):
                    p = (fi + 1) / n_fr
                    if fx == "pop":
                        sc = (0.25 + 0.91 * (1.0 - (1.0 - p / 0.65) ** 2)) if p < 0.65 else (1.16 - 0.16 * ((p - 0.65) / 0.35))
                        al = min(1.0, p * 3.2)
                    else:  # flash zoom slam
                        sc = 1.0 + 0.42 * ((1.0 - p) ** 2)
                        al = min(1.0, p * 4.0)
                    nw, nh = max(2, int(bw * sc)), max(2, int(bh * sc))
                    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
                    if al < 0.99:
                        arr = np.asarray(resized, dtype=np.float32)
                        arr[..., 3] *= al
                        resized = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
                    canvas = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
                    canvas.alpha_composite(resized, ((cw - nw) // 2, (ch - nh) // 2))
                    canvas.save(fdir / f"f_{fi:03d}.png", "PNG")

            if _render_fx_mov(fdir, fps, anim_mov):
                t_mid = min(t_e, round(t_s + anim_dur, 3))
                inputs += ["-i", str(anim_mov)]
                fc_parts.append(f"[{inp_idx}:v]setpts=PTS-STARTPTS+{t_s:.3f}/TB[ov{idx}a]")
                nxt_a = f"[v{idx}a]"
                fc_parts.append(f"{cur_lbl}[ov{idx}a]overlay=x={ox_a}:y={oy_a}:eof_action=pass:enable='between(t,{t_s:.3f},{t_mid:.3f})'{nxt_a}")
                cur_lbl = nxt_a
                inp_idx += 1
                if t_e > t_mid + 0.03:
                    inputs += ["-i", str(hold_png)]
                    nxt_b = f"[v{idx}b]"
                    fc_parts.append(f"{cur_lbl}[{inp_idx}:v]overlay=x={ox}:y={oy}:enable='between(t,{t_mid:.3f},{t_e:.3f})'{nxt_b}")
                    cur_lbl = nxt_b
                    inp_idx += 1
                continue

        if fx in ("fade", "slide_up"):
            d_in = min(0.35, dur * 0.4)
            d_out = min(0.35, dur * 0.4)
            out_st = max(0.0, dur - d_out)
            inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-r", "30", "-i", str(hold_png)]
            fc_parts.append(f"[{inp_idx}:v]format=rgba,fade=t=in:st=0:d={d_in:.3f}:alpha=1,fade=t=out:st={out_st:.3f}:d={d_out:.3f}:alpha=1,setpts=PTS-STARTPTS+{t_s:.3f}/TB[ov{idx}]")
            nxt = f"[v{idx}]"
            if fx == "slide_up":
                y_expr = f"{oy}+if(lt(t-{t_s:.3f},0.38),75*pow(1-(t-{t_s:.3f})/0.38,2),0)"
                fc_parts.append(f"{cur_lbl}[ov{idx}]overlay=x={ox}:y='{y_expr}':eof_action=pass:enable='between(t,{t_s:.3f},{t_e:.3f})'{nxt}")
            else:
                fc_parts.append(f"{cur_lbl}[ov{idx}]overlay=x={ox}:y={oy}:eof_action=pass:enable='between(t,{t_s:.3f},{t_e:.3f})'{nxt}")
            cur_lbl = nxt
            inp_idx += 1
        elif fx == "bounce":
            inputs += ["-i", str(hold_png)]
            nxt = f"[v{idx}]"
            y_expr = f"{oy}-abs(sin((t-{t_s:.3f})*5.5))*22"
            fc_parts.append(f"{cur_lbl}[{inp_idx}:v]overlay=x={ox}:y='{y_expr}':enable='between(t,{t_s:.3f},{t_e:.3f})'{nxt}")
            cur_lbl = nxt
            inp_idx += 1
        else:  # none (seco)
            inputs += ["-i", str(hold_png)]
            nxt = f"[v{idx}]"
            fc_parts.append(f"{cur_lbl}[{inp_idx}:v]overlay=x={ox}:y={oy}:enable='between(t,{t_s:.3f},{t_e:.3f})'{nxt}")
            cur_lbl = nxt
            inp_idx += 1

    if not fc_parts:
        return cur_vid

    cmd = ["ffmpeg", "-y"] + inputs + [
        "-filter_complex", ";".join(fc_parts),
        "-map", cur_lbl, "-map", "0:a:0",
        *VIDEO_ENC_ARGS, "-pix_fmt", "yuv420p",
        "-c:a", "copy", str(out_mp4)
    ]
    run_cmd(cmd)
    return out_mp4 if (out_mp4.exists() and out_mp4.stat().st_size > 1000) else cur_vid

def generate_sfx_wav(sfx_type: str, dur_sec: float, out_wav: Path):
    sr = 44100
    n = max(1, int(sr * max(0.3, dur_sec)))
    sig = np.zeros(n, dtype=np.float32)
    if sfx_type == "shutter":
        rng = np.random.default_rng(7)
        for offset_s, amp in [(0.01, 0.36), (0.055, 0.26)]:
            i0, ln = int(offset_s * sr), min(int(0.022 * sr), n - int(offset_s * sr))
            if ln > 0:
                t = np.linspace(0.0, 1.0, ln, dtype=np.float32)
                sig[i0:i0 + ln] += rng.normal(0.0, 1.0, ln).astype(np.float32) * np.exp(-t * 14.0) * amp
    elif sfx_type == "sub_hit":
        ln = min(int(0.55 * sr), n)
        t = np.linspace(0.0, ln / sr, ln, dtype=np.float32)
        phase = 2.0 * np.pi * np.cumsum(92.0 * np.exp(-t * 2.2) + 34.0) / sr
        sig[:ln] = np.sin(phase) * np.exp(-t * 5.2) * np.minimum(1.0, t / 0.012) * 0.40
    pcm = (np.clip(sig, -0.95, 0.95) * 32767.0).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes(np.repeat(pcm[:, None], 2, axis=1).tobytes())

def atempo_chain(speed_ratio: float) -> str:
    r = max(0.25, min(2.0, float(speed_ratio)))
    parts = []
    while r < 0.5:
        parts.append("atempo=0.5"); r /= 0.5
    parts.append(f"atempo={r:.4f}")
    return ",".join(parts)

def apply_speed_ramp(seg_in: Path, slowmo_val: int, seg_out: Path, tmp_dir: Path) -> Path:
    sv = max(0, min(100, int(slowmo_val)))
    if sv <= 0: return seg_in
    dur = get_dur(seg_in)
    if dur < 0.9: return seg_in
    t1, t2 = round(dur * 0.25, 3), round(dur * 0.75, 3)
    slow_factor = round(1.0 + (sv / 100.0) * 1.4, 3)
    p1, p2, p3 = tmp_dir / f"{seg_out.stem}_r1.mp4", tmp_dir / f"{seg_out.stem}_r2.mp4", tmp_dir / f"{seg_out.stem}_r3.mp4"
    run_cmd(["ffmpeg", "-y", "-i", str(seg_in), "-t", str(t1), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(p1)])
    run_cmd(["ffmpeg", "-y", "-ss", str(t1), "-t", str(round(t2 - t1, 3)), "-i", str(seg_in), "-vf", f"setpts={slow_factor}*PTS", "-af", atempo_chain(1.0 / slow_factor), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(p2)])
    run_cmd(["ffmpeg", "-y", "-ss", str(t2), "-i", str(seg_in), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(p3)])
    parts = [p for p in (p1, p2, p3) if p.exists() and p.stat().st_size > 1000]
    if not parts: return seg_in
    ctxt = tmp_dir / f"{seg_out.stem}_rcat.txt"
    ctxt.write_text("\n".join(f"file '{p.resolve()}'" for p in parts))
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ctxt), "-c", "copy", str(seg_out)])
    for p in parts + [ctxt]: p.unlink(missing_ok=True)
    return seg_out if (seg_out.exists() and seg_out.stat().st_size > 1000) else seg_in

def apply_stabilization(seg_in: Path, stab_val: int, seg_out: Path, tmp_dir: Path) -> Path:
    sv = max(0, min(100, int(stab_val)))
    if sv <= 0: return seg_in
    zoom_pct, smooth = round(sv * 0.10, 2), max(4, int(sv * 0.24))
    if has_vidstab():
        trf = tmp_dir / f"{seg_out.stem}.trf"
        safe_trf = str(trf).replace("\\", "/").replace(":", "\\:")
        run_cmd(["ffmpeg", "-y", "-i", str(seg_in), "-vf", f"vidstabdetect=shakiness=6:accuracy=9:result='{safe_trf}'", "-f", "null", "-"])
        if trf.exists():
            run_cmd(["ffmpeg", "-y", "-i", str(seg_in), "-vf", f"vidstabtransform=input='{safe_trf}':smoothing={smooth}:optzoom=0:zoom={zoom_pct},unsharp=3:3:0.20:3:3:0.0", *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "copy", str(seg_out)])
            trf.unlink(missing_ok=True)
            if seg_out.exists() and seg_out.stat().st_size > 1000: return seg_out
    else:
        run_cmd(["ffmpeg", "-y", "-i", str(seg_in), "-vf", "deshake=rx=16:ry=16:edge=mirror", *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "copy", str(seg_out)])
        if seg_out.exists() and seg_out.stat().st_size > 1000: return seg_out
    return seg_in

def apply_freeze_frame(seg_in: Path, freeze_at: float, freeze_dur: float, sfx_type: str, seg_out: Path, tmp_dir: Path) -> Path:
    dur = get_dur(seg_in)
    if dur < 0.4: return seg_in
    t_f = round(min(max(0.15, float(freeze_at)), max(0.15, dur - 0.15)), 3)
    f_dur = round(max(0.5, min(3.0, float(freeze_dur))), 2)
    frame_png = tmp_dir / f"{seg_out.stem}_frame.png"
    run_cmd(["ffmpeg", "-y", "-ss", str(t_f), "-i", str(seg_in), "-vframes", "1", str(frame_png)])
    if not frame_png.exists(): return seg_in

    sfx_wav = tmp_dir / f"{seg_out.stem}_sfx.wav"
    generate_sfx_wav(sfx_type or "none", f_dur, sfx_wav)
    p1, pf, p2 = tmp_dir / f"{seg_out.stem}_f1.mp4", tmp_dir / f"{seg_out.stem}_ff.mp4", tmp_dir / f"{seg_out.stem}_f2.mp4"
    run_cmd(["ffmpeg", "-y", "-i", str(seg_in), "-t", str(t_f), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(p1)])
    run_cmd(["ffmpeg", "-y", "-loop", "1", "-t", str(f_dur), "-i", str(frame_png), "-i", str(sfx_wav), "-shortest", *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(pf)])
    if round(dur - t_f, 3) >= 0.15:
        run_cmd(["ffmpeg", "-y", "-ss", str(t_f), "-i", str(seg_in), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(p2)])
    parts = [p for p in (p1, pf, p2) if p.exists() and p.stat().st_size > 1000]
    ctxt = tmp_dir / f"{seg_out.stem}_fcat.txt"
    ctxt.write_text("\n".join(f"file '{p.resolve()}'" for p in parts))
    run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ctxt), "-c", "copy", str(seg_out)])
    for p in [frame_png, sfx_wav, ctxt] + parts: p.unlink(missing_ok=True)
    return seg_out if (seg_out.exists() and seg_out.stat().st_size > 1000) else seg_in

def _ensure_text_overlays(item: dict) -> dict:
    if "text_overlays" not in item or not isinstance(item.get("text_overlays"), list):
        old = item.get("text_overlay")
        if isinstance(old, dict) and (old.get("text") or "").strip():
            item["text_overlays"] = [{
                "id": "txt_1",
                "text": old.get("text", ""),
                "style": old.get("style", pick_default_text_style(item.get("estilo", ""))),
                "color": old.get("color", ""),
                "x": float(old.get("x", 0.5)),
                "y": float(old.get("y", 0.44)),
                "size": int(old.get("size", 100)),
                "start": float(old.get("start", 0.5)),
                "end": float(old.get("end", 3.5)),
                "fx": old.get("fx", "pop"),
            }]
        else:
            item["text_overlays"] = []
    if not isinstance(item.get("photo_overlays"), list):
        item["photo_overlays"] = []
    return item

def send_video_to_mesa(pid: str, vid_id: str) -> dict:
    pdir = DATA_DIR / "entregados" / pid
    if not pdir.exists(): raise FileNotFoundError("Proyecto no encontrado en entregados.")
    meta = json.loads((pdir / "meta.json").read_text())
    vid = next((o for o in meta.get("outputs", []) if o.get("id") == vid_id), None)
    if not vid: raise FileNotFoundError("Video no encontrado.")

    mid = f"mesa_{int(time.time())}_{uuid.uuid4().hex[:6]}"
    mdir = MESA_DIR / mid
    (mdir / "clips").mkdir(parents=True, exist_ok=True)
    (mdir / "thumbs").mkdir(parents=True, exist_ok=True)

    src_mp4 = pdir / "outputs" / f"{vid_id}.mp4"
    dst_mp4 = mdir / "render.mp4"
    if src_mp4.exists(): shutil.copy2(str(src_mp4), str(dst_mp4))

    estilo = vid.get("estilo", "")
    is_action_style = any(k in estilo.lower() for k in ["accion", "acción", "epico", "épico"])
    new_edl = []
    for i, c in enumerate(vid.get("edl") or []):
        cc = dict(c)
        orig_p = Path(cc.get("path", ""))
        if orig_p.exists() and str(orig_p.resolve()).startswith(str((DATA_DIR / "entregados").resolve())):
            copied = mdir / "clips" / f"clip_{i}_{orig_p.name}"
            shutil.copy2(str(orig_p), str(copied))
            cc["path"] = str(copied)
        old_thumb = pdir / "outputs" / f"thumb_{vid_id}_{i}.jpg"
        new_thumb = mdir / "thumbs" / f"thumb_{i}.jpg"
        if old_thumb.exists():
            shutil.copy2(str(old_thumb), str(new_thumb))
            cc["thumb_url"] = f"/media/mesa_edicion/{mid}/thumbs/thumb_{i}.jpg?t={int(time.time())}"
        cc.setdefault("crop_x", 0.5); cc.setdefault("manual_rot", 0); cc.setdefault("letterbox", False)
        cc["slowmo"] = 20 if (is_action_style and i == 0) else 0
        cc["stab"] = 0; cc["freeze_enabled"] = False
        cc["freeze_at"] = round(max(0.3, float(cc.get("duration", 2.0)) * 0.65), 2)
        cc["freeze_dur"] = 1.2; cc["freeze_sfx"] = "none"
        new_edl.append(cc)

    rec = recommend_track_for_style(estilo, seed_idx=int(time.time()) % 7)
    item = {
        "id": mid, "source_project": meta.get("name", pid), "titulo": vid.get("titulo") or vid_id,
        "estilo": estilo, "aspect": vid.get("aspect", "9:16"), "duracion": vid.get("duracion", "0s"),
        "created_at": time.time(), "ready": False, "exported_paths": [],
        "url": f"/media/mesa_edicion/{mid}/render.mp4?t={int(time.time())}" if dst_mp4.exists() else "",
        "guion_voiceover": vid.get("guion_voiceover", ""), "opciones_frases": vid.get("opciones_frases") or [],
        "audio_sugerido": vid.get("audio_sugerido", ""), "voiceover_url": "", "voiceover_file": "", "voiceover_transcript": "",
        "music": {
            "id": rec.get("id", ""), "title": rec.get("title", ""), "artist": rec.get("artist", ""),
            "cover": rec.get("cover", ""), "preview_url": rec.get("preview_url", ""),
            "duration_sec": rec.get("duration_sec", 180.0), "start_sec": 0.0, "bpm": 0.0, "enabled": True,
        },
        "audio_mix": {"orig_vol": 30, "vo_vol": 100, "music_vol": 90, "smooth_transitions": ("cine" in estilo.lower() or "nostalgia" in estilo.lower())},
        "text_overlays": [],
        "edl": new_edl,
    }
    (mdir / "mesa.json").write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item

def list_mesa_items() -> list:
    items = []
    if not MESA_DIR.exists(): return items
    for d in MESA_DIR.iterdir():
        mp = d / "mesa.json"
        if d.is_dir() and mp.exists():
            try: items.append(_ensure_text_overlays(json.loads(mp.read_text())))
            except Exception: pass
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return items

def delete_mesa_item(mid: str):
    mdir = MESA_DIR / mid
    if mdir.exists(): shutil.rmtree(mdir, ignore_errors=True)

def _mix_final_audio(cur_vid: Path, out_mp4: Path, orig_vol: float, vo_path: Path, vo_vol: float, music_wav: Path, music_start: float, music_vol: float, has_cam_speech: bool):
    has_vo = bool(vo_path and vo_path.exists() and vo_vol > 0.01)
    has_mus = bool(music_wav and music_wav.exists() and music_vol > 0.01)
    music_start = max(0.0, float(music_start or 0.0))
    if has_mus:
        try:
            _mdur = get_dur(music_wav)
            if _mdur > 2.0 and music_start >= _mdur - 1.5:
                music_start = max(0.0, _mdur - min(15.0, _mdur * 0.5))
        except Exception:
            pass
    if has_vo and has_mus:
        fc = (
            f"[0:a]volume={orig_vol:.3f}[orig];"
            f"[1:a]apad,volume={vo_vol:.3f},asplit=3[vo1][vo2][vo_mix];"
            f"[2:a]atrim=start={music_start:.2f},asetpts=PTS-STARTPTS,volume={music_vol:.3f}[mus];"
            f"[orig][vo1]sidechaincompress=threshold=0.025:ratio=6:attack=35:release=300[orig_d];"
            f"[mus][vo2]sidechaincompress=threshold=0.022:ratio=7:attack=30:release=350[mus_d];"
            f"[orig_d][mus_d][vo_mix]amix=inputs=3:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        run_cmd(["ffmpeg", "-y", "-i", str(cur_vid), "-i", str(vo_path), "-i", str(music_wav), "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out_mp4)])
    elif has_mus:
        if has_cam_speech and orig_vol > 0.05:
            fc = (
                f"[0:a]volume={max(orig_vol, 0.85):.3f},asplit=2[orig_sc][orig_mix];"
                f"[1:a]atrim=start={music_start:.2f},asetpts=PTS-STARTPTS,volume={music_vol:.3f}[mus];"
                f"[mus][orig_sc]sidechaincompress=threshold=0.04:ratio=4.5:attack=40:release=320[mus_d];"
                f"[orig_mix][mus_d]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
            )
        else:
            fc = (
                f"[0:a]volume={orig_vol:.3f}[orig];"
                f"[1:a]atrim=start={music_start:.2f},asetpts=PTS-STARTPTS,volume={music_vol:.3f}[mus];"
                f"[orig][mus]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
            )
        run_cmd(["ffmpeg", "-y", "-i", str(cur_vid), "-i", str(music_wav), "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out_mp4)])
    elif has_vo:
        fc = (
            f"[0:a]volume={orig_vol:.3f}[bg];"
            f"[1:a]apad,volume={vo_vol:.3f},asplit=2[vo_sc][vo_mix];"
            f"[bg][vo_sc]sidechaincompress=threshold=0.025:ratio=6:attack=35:release=320[bg_duck];"
            f"[bg_duck][vo_mix]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        run_cmd(["ffmpeg", "-y", "-i", str(cur_vid), "-i", str(vo_path), "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out_mp4)])
    else:
        run_cmd(["ffmpeg", "-y", "-i", str(cur_vid), "-af", f"volume={orig_vol:.3f}", "-c:v", "copy", "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out_mp4)])

def _compute_clip_stats_quick(src_p: Path, ts: float) -> dict:
    import cv2
    from color_engine import analyze_rgb_stats
    try:
        cap = cv2.VideoCapture(str(src_p))
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, ts) * 1000.0)
            ok, bgr = cap.read()
            cap.release()
            if ok and bgr is not None and bgr.size > 0:
                small = cv2.resize(bgr, (320, 180), interpolation=cv2.INTER_AREA)
                rgb_f = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
                return analyze_rgb_stats(rgb_f)
    except Exception:
        pass
    return {"mean_r": 0.4, "mean_g": 0.4, "mean_b": 0.4, "p10": 0.1, "p50": 0.4, "p90": 0.8, "top_luma": 0.4, "bot_luma": 0.4}

def render_mesa_video(mid: str, updates: dict = None, include_music: bool = True, out_override: Path = None, burn_texts: bool = False) -> dict:
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists(): raise FileNotFoundError("Video no encontrado en Mesa de Edicion.")
    item = _ensure_text_overlays(json.loads(mp.read_text()))

    if updates:
        for k in ["titulo", "guion_voiceover", "audio_mix", "text_overlay", "text_overlays", "photo_overlays", "edl", "music", "jarvis_active", "jarvis_note", "thumbnail"]:
            if k in updates and updates[k] is not None:
                item[k] = updates[k]
    item = _ensure_text_overlays(item)

    asp = item.get("aspect", "9:16")
    W, H = (1080, 1920) if asp == "9:16" else (1920, 1080)
    # __STEP36_SAFE_LUT_DIR_V1__
    import uuid as _uuid_rv
    tmp_dir = mdir / f"tmp_render_{_uuid_rv.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    thumbs_dir = mdir / "thumbs"
    thumbs_dir.mkdir(exist_ok=True)

    edl = item.get("edl") or []
    overlays = item.get("text_overlays") or []
    audio_mix = item.get("audio_mix") or {}
    music_cfg = item.get("music") or {}

    orig_vol = max(0, min(100, int(audio_mix.get("orig_vol", 30)))) / 100.0
    vo_vol = max(0, min(100, int(audio_mix.get("vo_vol", 100)))) / 100.0
    music_vol = max(0, min(100, int(audio_mix.get("music_vol", 90)))) / 100.0
    smooth_tr = bool(audio_mix.get("smooth_transitions", False))

    rendered_segs, updated_edl = [], []
    any_cam_speech = False

    from concurrent.futures import ThreadPoolExecutor as _RV_TPE
    def _render_mesa_cut(args):
        si, cut = args
        src_p = Path(cut.get("path", ""))
        if not src_p.exists():
            return si, None, None, False
        st, du = max(0.0, float(cut.get("start", 0.0))), max(0.35, float(cut.get("duration", 2.0)))
        ent, ori, m_rot = cut.get("entorno", "surface"), cut.get("orientacion", "ok"), int(cut.get("manual_rot", 0)) % 360
        cx, lbox = float(cut.get("crop_x", 0.5)), bool(cut.get("letterbox", False))
        c_preset = (cut.get("color_preset") or "").strip().lower()
        cstats = cut.get("color_stats")
        has_sp = bool(cut.get("has_voice") or cut.get("es_vlog_talking"))

        lut_p = None
        if c_preset != "none":
            if not cstats:
                cstats = _compute_clip_stats_quick(src_p, st + du * 0.5)
            allow_uw = (ent == "underwater") or (c_preset in ("underwater_auto", "ocean_blue_nat", "deep_reef"))
            lut_cand = tmp_dir / f"lut_{si}.cube"
            lut_p = generate_clip_cube_lut(
                cstats, ent, lut_cand, size=17,
                allow_underwater=allow_uw,
                preset_override=(c_preset or None)
            )
            lut_p = _apply_lut_strength(lut_p, cut.get("color_strength", 50))

        vf = build_video_vf(asp, ori, m_rot, cx, lut_p, letterbox=lbox)
        seg_base = tmp_dir / f"seg_{si}_base.mp4"
        if has_audio_stream(src_p):
            cmd = ["ffmpeg", "-y", "-ss", f"{st:.3f}", "-i", str(src_p), "-t", f"{du:.3f}", "-avoid_negative_ts", "make_zero", "-vf", vf, "-r", "30", "-pix_fmt", "yuv420p", *VIDEO_ENC_ARGS, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_base)]
        else:
            cmd = ["ffmpeg", "-y", "-ss", f"{st:.3f}", "-i", str(src_p), "-f", "lavfi", "-t", f"{du:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-map", "0:v:0", "-map", "1:a:0", "-t", f"{du:.3f}", "-shortest", "-avoid_negative_ts", "make_zero", "-vf", vf, "-r", "30", "-pix_fmt", "yuv420p", *VIDEO_ENC_ARGS, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_base)]
        run_cmd(cmd)
        if lut_p:
            Path(lut_p).unlink(missing_ok=True)
        if not seg_base.exists() or seg_base.stat().st_size < 1000:
            return si, None, None, has_sp

        cur_seg = seg_base
        if int(cut.get("stab", 0)) > 0:
            cur_seg = apply_stabilization(cur_seg, int(cut["stab"]), tmp_dir / f"seg_{si}_stab.mp4", tmp_dir)
        if int(cut.get("slowmo", 0)) > 0:
            cur_seg = apply_speed_ramp(cur_seg, int(cut["slowmo"]), tmp_dir / f"seg_{si}_ramp.mp4", tmp_dir)
        if bool(cut.get("freeze_enabled", False)):
            cur_seg = apply_freeze_frame(cur_seg, float(cut.get("freeze_at", du * 0.65)), float(cut.get("freeze_dur", 1.2)), str(cut.get("freeze_sfx", "none")), tmp_dir / f"seg_{si}_frz.mp4", tmp_dir)

        b_tdur = cut.get("beat_target_dur")
        if b_tdur is not None:
            try:
                bt_val = round(float(b_tdur), 3)
                actual_d = get_dur(cur_seg)
                if bt_val >= 0.35 and actual_d > bt_val + 0.03:
                    seg_trim = tmp_dir / f"seg_{si}_btrim.mp4"
                    run_cmd(["ffmpeg", "-y", "-i", str(cur_seg), "-t", f"{bt_val:.3f}", *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(seg_trim)])
                    if seg_trim.exists() and seg_trim.stat().st_size > 1000:
                        cur_seg = seg_trim
            except Exception:
                pass

        th_p = thumbs_dir / f"thumb_{si}.jpg"
        run_cmd(["ffmpeg", "-y", "-ss", "0.35", "-i", str(cur_seg), "-vframes", "1", "-vf", "scale=240:-2", "-q:v", "5", str(th_p)])
        cc = dict(cut)
        cc["color_stats"] = cstats
        cc["thumb_url"] = f"/media/mesa_edicion/{mid}/thumbs/thumb_{si}.jpg?t={int(time.time() * 1000)}"
        return si, cc, {"path": cur_seg, "entorno": ent, "dur": get_dur(cur_seg)}, has_sp

    with _RV_TPE(max_workers=4) as _rv_ex:
        _rv_res = list(_rv_ex.map(_render_mesa_cut, list(enumerate(edl))))
    for _si, _cc, _seg, _hsp in sorted(_rv_res, key=lambda x: x[0]):
        if _hsp:
            any_cam_speech = True
        if _cc is not None and _seg is not None:
            updated_edl.append(_cc)
            rendered_segs.append(_seg)

    if not rendered_segs:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError("No se pudo renderizar ningun clip valido.")

    assembled = tmp_dir / "assembled.mp4"
    segs_to_join = []
    if smooth_tr and len(rendered_segs) >= 2:
        for idx, s in enumerate(rendered_segs):
            sd = s["dur"]
            prev_same = idx > 0 and rendered_segs[idx - 1]["entorno"] == s["entorno"] and sd > 0.7
            next_same = idx < len(rendered_segs) - 1 and rendered_segs[idx + 1]["entorno"] == s["entorno"] and sd > 0.7
            if prev_same or next_same:
                vfs, afs = [], []
                if prev_same: vfs.append("fade=t=in:st=0:d=0.18"); afs.append("afade=t=in:st=0:d=0.18")
                if next_same:
                    out_st = max(0.0, round(sd - 0.18, 3))
                    vfs.append(f"fade=t=out:st={out_st}:d=0.18"); afs.append(f"afade=t=out:st={out_st}:d=0.18")
                fp_out = tmp_dir / f"fade_{idx}.mp4"
                run_cmd(["ffmpeg", "-y", "-i", str(s["path"]), "-vf", ",".join(vfs), "-af", ",".join(afs), *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(fp_out)])
                segs_to_join.append(fp_out if fp_out.exists() else s["path"])
            else:
                segs_to_join.append(s["path"])
    else:
        segs_to_join = [s["path"] for s in rendered_segs]

    # Concat exacto por filter_complex (elimina el desfase AAC de 20-40ms por corte en Beat-Sync)
    if len(segs_to_join) == 1:
        shutil.copy2(str(segs_to_join[0]), str(assembled))
    elif len(segs_to_join) <= 24:
        inp_args, fc_in = [], []
        for idx_j, jp in enumerate(segs_to_join):
            inp_args += ["-i", str(jp)]
            fc_in.append(f"[{idx_j}:v:0][{idx_j}:a:0]")
        fc_concat = "".join(fc_in) + f"concat=n={len(segs_to_join)}:v=1:a=1[vcat][acat]"
        run_cmd(["ffmpeg", "-y"] + inp_args + ["-filter_complex", fc_concat, "-map", "[vcat]", "-map", "[acat]", *VIDEO_ENC_ARGS, "-r", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "44100", "-ac", "2", str(assembled)])

    if not assembled.exists() or assembled.stat().st_size < 1000:
        ctxt = tmp_dir / "concat.txt"
        ctxt.write_text("\n".join(f"file '{p.resolve()}'" for p in segs_to_join))
        run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ctxt), "-c", "copy", str(assembled)])

    if burn_texts and (item.get("photo_overlays") or []):
        _ph_mp4 = tmp_dir / "with_photo_overlays.mp4"
        if apply_photo_overlays_to_video(assembled, _ph_mp4, item.get("photo_overlays") or [], mdir, W, H, tmp_dir):
            assembled = _ph_mp4
    cur_vid = apply_text_overlays_to_video(assembled, overlays, W, H, tmp_dir / "with_texts.mp4", tmp_dir) if burn_texts else assembled

    music_wav = None
    music_enabled = bool(music_cfg.get("title")) and (music_cfg.get("enabled") is not False)
    if include_music and music_enabled and music_vol > 0.01:
        try:
            music_wav = fetch_track_audio_temp(music_cfg["title"], music_cfg.get("artist", ""), tmp_dir, preview_url=music_cfg.get("preview_url", ""))
        except Exception as _me:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise RuntimeError(f"No se pudo aplicar la canción '{music_cfg.get('title')}': {_me}")

    vo_file = item.get("voiceover_file", "")
    vo_path = (mdir / vo_file) if vo_file else None
    final_mp4 = out_override or (mdir / "render.mp4")

    _mix_final_audio(cur_vid, final_mp4, orig_vol, vo_path, vo_vol, music_wav, float(music_cfg.get("start_sec", 0.0)), music_vol if include_music else 0.0, any_cam_speech)
    shutil.rmtree(tmp_dir, ignore_errors=True)
    if not final_mp4.exists(): raise RuntimeError("Error generando render final.")

    if out_override is None:
        item["edl"] = updated_edl
        item["duracion"] = f"{int(round(get_dur(final_mp4)))}s"
        item["url"] = f"/media/mesa_edicion/{mid}/render.mp4?t={int(time.time() * 1000)}"
        item["live_preview_url"] = item["url"]
        item["ready"] = False
        mp.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item


# __LIVE_CLIP_PROXY_V1__
# __FILTER_STRENGTH_V1__
def _apply_lut_strength(lut_path, strength_pct=50):
    """Escala una LUT 3D .cube respecto a la identidad: 50% = original, 0% = sin filtro, 100% = doble fuerza."""
    if not lut_path:
        return None
    try:
        s = float(50 if strength_pct is None else strength_pct)
    except Exception:
        s = 50.0
    s = max(0.0, min(100.0, s))
    if abs(s - 50.0) < 0.5:
        return lut_path
    if s <= 0.5:
        return None
    factor = s / 50.0  # 0..2.0 (50% -> 1.0, 100% -> 2.0)
    lp = Path(lut_path)
    if not lp.exists():
        return lut_path
    lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
    size = 0
    triples = []
    header = []
    for ln in lines:
        st = ln.strip()
        if st.startswith("LUT_3D_SIZE"):
            parts = st.split()
            if len(parts) >= 2 and parts[1].isdigit():
                size = int(parts[1])
            header.append(ln)
            continue
        parts = st.split()
        if len(parts) == 3:
            try:
                triples.append((float(parts[0]), float(parts[1]), float(parts[2])))
                continue
            except Exception:
                pass
        header.append(ln)
    if size < 2 or len(triples) != size * size * size:
        return lut_path
    # Autodetectar orden de ejes (.cube estandar: R varia mas rapido)
    r_fastest = True
    if len(triples) > 1:
        t1 = triples[1]
        if (t1[2] - t1[0]) > 0.05:
            r_fastest = False
    denom = float(size - 1)
    out_lines = list(header)
    for idx, (r, g, b) in enumerate(triples):
        if r_fastest:
            ri = idx % size
            gi = (idx // size) % size
            bi = idx // (size * size)
        else:
            bi = idx % size
            gi = (idx // size) % size
            ri = idx // (size * size)
        r0, g0, b0 = ri / denom, gi / denom, bi / denom
        rn = max(0.0, min(1.0, r0 + (r - r0) * factor))
        gn = max(0.0, min(1.0, g0 + (g - g0) * factor))
        bn = max(0.0, min(1.0, b0 + (b - b0) * factor))
        out_lines.append(f"{rn:.6f} {gn:.6f} {bn:.6f}")
    lp.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    return lut_path

# __STEP62_LIVE_EXACT_V1__
def _clip_proxy_sig(cut: dict, asp: str) -> str:
    import hashlib as _hl62
    payload = {
        "v": "62",
        "asp": str(asp or "9:16"),
        "path": str(cut.get("path") or ""),
        "start": round(float(cut.get("start") or 0.0), 3),
        "duration": round(float(cut.get("duration") or 2.0), 3),
        "entorno": str(cut.get("entorno") or "surface"),
        "orientacion": str(cut.get("orientacion") or "ok"),
        "manual_rot": int(cut.get("manual_rot") or 0) % 360,
        "crop_x": round(float(cut.get("crop_x") if cut.get("crop_x") is not None else 0.5), 3),
        "letterbox": bool(cut.get("letterbox", False)),
        "color_preset": str(cut.get("color_preset") or "").strip().lower(),
        "color_strength": int(cut.get("color_strength") if cut.get("color_strength") is not None else 50),
        "stab": int(cut.get("stab") or 0),
        "slowmo": int(cut.get("slowmo") or 0),
        "freeze_enabled": bool(cut.get("freeze_enabled", False)),
        "freeze_at": round(float(cut.get("freeze_at") or 0.0), 2),
        "freeze_dur": round(float(cut.get("freeze_dur") or 1.2), 2),
        "freeze_sfx": str(cut.get("freeze_sfx") or "none"),
    }
    return _hl62.md5(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]

def render_mesa_live_preview(mid: str, updates: dict = None) -> dict:
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists():
        raise FileNotFoundError("Video no encontrado en Mesa de Edicion.")
    item = _ensure_text_overlays(json.loads(mp.read_text()))
    if updates:
        for k in ["titulo", "guion_voiceover", "audio_mix", "text_overlay", "text_overlays", "photo_overlays", "edl", "music", "thumbnail"]:
            if k in updates and updates[k] is not None:
                item[k] = updates[k]
    item = _ensure_text_overlays(item)

    asp = item.get("aspect", "9:16")
    PW, PH = (540, 960) if asp == "9:16" else (960, 540)
    proxy_cache = mdir / "live_proxy_cache"
    # __STEP34_FAST_MESA_V1__
    import uuid as _uuid_lp
    tmp_dir = mdir / f"tmp_live_{_uuid_lp.uuid4().hex[:8]}"
    proxy_cache.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    edl = item.get("edl") or []
    clip_files = []
    cached_hits = 0

    from concurrent.futures import ThreadPoolExecutor as _TPE
    def _build_proxy_item(args):
        si, cut = args
        _hit = False
        _out = None
        src_p = Path(cut.get("path", ""))
        if not src_p.exists():
            return si, None, False
        sig = _clip_proxy_sig(cut, asp)
        c_mp4 = proxy_cache / f"clip_{sig}.mp4"
        if c_mp4.exists() and c_mp4.stat().st_size > 2000:
            return si, c_mp4, True
        # __STEP68_AUTO_REWIND_CLIP_V1__
        st = max(0.0, float(cut.get("start", 0.0) or 0.0))
        du = max(0.35, float(cut.get("duration", 2.0) or 2.0))
        _src_dur = get_dur(src_p)
        if _src_dur > 0.4:
            cut["_src_dur"] = round(_src_dur, 2)
            if du > _src_dur - 0.04:
                du = max(0.35, round(_src_dur - 0.04, 3))
            if st + du > _src_dur - 0.04:
                st = max(0.0, round(_src_dur - du - 0.04, 3))
            cut["start"] = round(st, 2)
            cut["duration"] = round(du, 2)
        ent = cut.get("entorno", "surface")
        ori = cut.get("orientacion", "ok")
        m_rot = int(cut.get("manual_rot", 0) or 0) % 360
        cx = float(cut.get("crop_x", 0.5) if cut.get("crop_x") is not None else 0.5)
        lbox = bool(cut.get("letterbox", False))
        c_preset = (cut.get("color_preset") or "").strip().lower()
        cstats = cut.get("color_stats")
        lut_p = None
        if c_preset != "none":
            if not cstats:
                cstats = _compute_clip_stats_quick(src_p, st + du * 0.5)
            allow_uw = (ent == "underwater") or (c_preset in ("underwater_auto", "ocean_blue_nat", "deep_reef"))
            _lp_c = tmp_dir / f"w_{si}"
            _lp_c.mkdir(parents=True, exist_ok=True)
            lut_cand = _lp_c / f"lut_{si}.cube"
            try:
                lut_p = generate_clip_cube_lut(cstats, ent, lut_cand, size=9, allow_underwater=allow_uw, preset_override=(c_preset or None))
                lut_p = _apply_lut_strength(lut_p, cut.get("color_strength", 50))
            except Exception:
                lut_p = None
            if lut_p and not Path(lut_p).exists():
                lut_p = None
        vf_parts = []
        if m_rot in (90, 180, 270):
            vf_parts.append({90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}[m_rot])
        else:
            if ori == "upside_down": vf_parts.append("hflip,vflip")
            elif ori == "rot90_cw": vf_parts.append("transpose=1")
            elif ori == "rot90_ccw": vf_parts.append("transpose=2")
        if asp == "9:16":
            if lbox:
                vf_parts.append(f"scale={PW}:{PH}:force_original_aspect_ratio=decrease,pad={PW}:{PH}:(ow-iw)/2:(oh-ih)/2:black")
            else:
                vf_parts.append(f"scale={PW}:{PH}:force_original_aspect_ratio=increase,crop={PW}:{PH}:(iw-{PW})*{cx:.3f}:(ih-{PH})/2")
        else:
            vf_parts.append(f"scale={PW}:{PH}:force_original_aspect_ratio=increase,crop={PW}:{PH}:(iw-{PW})/2:(ih-{PH})/2")
        if lut_p and Path(lut_p).exists():
            safe_lut = str(lut_p).replace("\\", "/").replace(":", "\\:")
            vf_parts.append(f"lut3d=file='{safe_lut}':interp=trilinear")
        vf_str = ",".join(vf_parts)
        seg_base = tmp_dir / f"pseg_{si}_base.mp4"
        enc_fast = ["-c:v", "h264_videotoolbox", "-b:v", "2800k", "-allow_sw", "1"] if True else ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
        # __STEP72_EXACT_TRIM_FFMPEG_V1__
        _fast_ss = max(0.0, st - 1.5)
        _fine_ss = max(0.0, st - _fast_ss)
        _vf_exact = f"trim=start={_fine_ss:.3f}:duration={du:.3f},setpts=PTS-STARTPTS,{vf_str}"
        if has_audio_stream(src_p):
            _af_exact = f"atrim=start={_fine_ss:.3f},asetpts=PTS-STARTPTS,apad,atrim=0:{du:.3f}"
            cmd = ["ffmpeg", "-y", "-ss", f"{_fast_ss:.3f}", "-i", str(src_p), "-vf", _vf_exact, "-af", _af_exact, "-t", f"{du:.3f}", "-r", "24", "-pix_fmt", "yuv420p", *enc_fast, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_base)]
        else:
            cmd = ["ffmpeg", "-y", "-ss", f"{_fast_ss:.3f}", "-i", str(src_p), "-f", "lavfi", "-t", f"{du:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100", "-map", "0:v:0", "-map", "1:a:0", "-vf", _vf_exact, "-t", f"{du:.3f}", "-r", "24", "-pix_fmt", "yuv420p", *enc_fast, "-c:a", "aac", "-ar", "44100", "-ac", "2", "-metadata:s:v:0", "rotate=0", str(seg_base)]
        run_cmd(cmd)
        if lut_p:
            Path(lut_p).unlink(missing_ok=True)
        if not seg_base.exists() or seg_base.stat().st_size < 1000:
            return si, None, False
        # __STEP35_PROXY_ISOLATED_V1__
        c_tmp = tmp_dir / f"w_{si}"
        c_tmp.mkdir(parents=True, exist_ok=True)
        cur_seg = seg_base
        if int(cut.get("stab", 0) or 0) > 0:
            cur_seg = apply_stabilization(cur_seg, int(cut["stab"]), c_tmp / f"pseg_{si}_stab.mp4", c_tmp)
        if int(cut.get("slowmo", 0) or 0) > 0:
            cur_seg = apply_speed_ramp(cur_seg, int(cut["slowmo"]), c_tmp / f"pseg_{si}_ramp.mp4", c_tmp)
        if bool(cut.get("freeze_enabled", False)):
            cur_seg = apply_freeze_frame(cur_seg, float(cut.get("freeze_at", du * 0.65) or du * 0.65), float(cut.get("freeze_dur", 1.2) or 1.2), str(cut.get("freeze_sfx", "none")), c_tmp / f"pseg_{si}_frz.mp4", c_tmp)
        tmp_fin = proxy_cache / f"tmp_{sig}_{si}.mp4"
        shutil.copy2(cur_seg, tmp_fin)
        tmp_fin.replace(c_mp4)
                # __STEP64_CLEAN_PROXY_TRIM_V1__
        try:
            _pdur = get_dur(c_mp4)
            if _pdur > du + 0.08 and int(cut.get('slowmo', 0) or 0) <= 0 and not bool(cut.get('freeze_enabled', False)):
                _ptmp = c_tmp / f"ptrim_{si}.mp4"
                run_cmd([
                    "ffmpeg", "-y", "-i", str(c_mp4), "-t", f"{du:.3f}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "44100", "-ac", "2", "-movflags", "+faststart", str(_ptmp)
                ])
                if _ptmp.exists() and _ptmp.stat().st_size > 1000:
                    _ptmp.replace(c_mp4)
        except Exception:
            pass
        return si, c_mp4, False

    with _TPE(max_workers=4) as _ex:
        _res = list(_ex.map(_build_proxy_item, list(enumerate(edl))))
    for _si, _p, _hit in sorted(_res, key=lambda x: x[0]):
        if _p and Path(_p).exists():
            clip_files.append(_p)
            if _hit:
                cached_hits += 1

    if not clip_files:
        raise RuntimeError("No se pudieron generar clips proxy para la vista previa.")

    concat_list = tmp_dir / "concat_live.txt"
    concat_list.write_text("\n".join(f"file '{p.resolve()}'" for p in clip_files), encoding="utf-8")
    out_mp4 = mdir / "live_preview.mp4"
    tmp_out = tmp_dir / "live_preview_tmp.mp4"
    # __STEP65_CFR_CONCAT_V1__
    _has_fx_cuts = any(
        int(c.get("slowmo", 0) or 0) > 0
        or bool(c.get("freeze_enabled", False))
        or (int(c.get("manual_rot", 0) or 0) % 360) != 0
        for c in edl
    )
    if not _has_fx_cuts:
        r_cat = run_cmd([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c", "copy", "-movflags", "+faststart", str(tmp_out)
        ])
    if not tmp_out.exists() or tmp_out.stat().st_size < 2000:
        run_cmd([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(tmp_out)
        ])
    shutil.move(str(tmp_out), str(out_mp4))
    shutil.rmtree(tmp_dir, ignore_errors=True)

    # __STEP63_PREVIEW_SYNC_V1__
    _clip_durs_live = [round(max(0.1, get_dur(p)), 3) for p in clip_files]
    _expected_dur = sum(_clip_durs_live)
    _actual_dur = get_dur(out_mp4) if out_mp4.exists() else 0.0
    if _expected_dur > 0.2 and abs(_actual_dur - _expected_dur) > 0.18:
        _re_tmp = tmp_dir / "live_cfr.mp4"
        run_cmd([
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-vf", "fps=30,setpts=PTS-STARTPTS",
            "-af", "aresample=async=1:first_pts=0",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(_re_tmp)
        ])
        if _re_tmp.exists() and _re_tmp.stat().st_size > 2000:
            _re_tmp.replace(out_mp4)
            _clip_durs_live = [round(max(0.1, get_dur(p)), 3) for p in clip_files]
    url = f"/media/mesa_edicion/{mid}/live_preview.mp4?t={int(time.time() * 1000)}"
    _clip_durs_live = [round(max(0.1, get_dur(p)), 3) for p in clip_files]
    # __STEP66_SLOWMO_TL_V1__
    _clip_durs_live = [round(max(0.1, get_dur(Path(p))), 3) for p in clip_files]
    _live_total_dur = round(max(0.1, get_dur(out_mp4) if out_mp4.exists() else sum(_clip_durs_live)), 3)
    return {"clip_src_durs": [round(float(c.get("_src_dur") or 0), 2) for c in edl], "clip_starts": [round(float(c.get("start") or 0), 2) for c in edl], "clip_edit_durs": [round(float(c.get("duration") or 2.0), 2) for c in edl], "clip_durs": _clip_durs_live, 
        "preview_url": url,
        "clips_total": len(clip_files),
        "cached_hits": cached_hits,
        "proxy_res": f"{PW}x{PH}",
    }


def sync_mesa_to_beat(mid: str, updates: dict = None, beat_mode: str = None) -> dict:
    """Clava cada corte exactamente en el compas/golpe real de la rola (compensando Slow-Mo y Freeze Frame)."""
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists(): raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp.read_text()))
    if updates:
        for k in ["titulo", "guion_voiceover", "audio_mix", "text_overlay", "text_overlays", "photo_overlays", "edl", "music", "jarvis_active", "jarvis_note", "thumbnail"]:
            if k in updates and updates[k] is not None: item[k] = updates[k]

    music = item.get("music") or {}
    if not music.get("title"): raise RuntimeError("Primero elige una canción para sincronizar al beat.")
    mode = (beat_mode or music.get("beat_mode") or "4beats").strip().lower()
    mode = {"2": "2beats", "4": "4beats", "8": "8beats"}.get(mode, mode)
    if mode not in ("2beats", "4beats", "8beats", "drops"):
        mode = "4beats"

    tmp_dir = mdir / "tmp_beat"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(exist_ok=True)
    try:
        wav = fetch_track_audio_temp(music["title"], music.get("artist", ""), tmp_dir, preview_url=music.get("preview_url", ""))
        bdata = detect_beats_from_audio(wav, start_sec=float(music.get("start_sec", 0.0)), max_dur=110.0)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    beats = bdata.get("beats") or []
    bar_beats = bdata.get("bar_beats") or []
    strong_beats = bdata.get("strong_beats") or []
    bpm = float(bdata.get("bpm") or 120.0)
    beat_sec = float(bdata.get("beat_sec") or (60.0 / max(60.0, bpm)))

    if len(beats) < 4:
        raise RuntimeError("No se detectaron suficientes golpes rítmicos en ese tramo de la canción.")

    # Construir la lista exacta de puntos de corte segun el modo elegido
    if mode == "2beats":
        step = 2
        anchor_idx = beats.index(bar_beats[0]) % 2 if (bar_beats and bar_beats[0] in beats) else 0
        cut_grid = [beats[i] for i in range(anchor_idx, len(beats), step) if beats[i] >= max(0.55, beat_sec * 1.3)]
        mode_lbl = "cada 2 beats"
    elif mode == "8beats":
        base_bars = bar_beats if len(bar_beats) >= 3 else beats[::4]
        cut_grid = [t for t in base_bars[::2] if t >= max(1.8, beat_sec * 3.5)]
        mode_lbl = "cada 8 beats (Cine)"
    elif mode == "drops":
        cut_grid = [t for t in strong_beats if t >= 0.7]
        if len(cut_grid) < 3:
            cut_grid = [t for t in (bar_beats or beats[::4]) if t >= 0.8]
        mode_lbl = "en drops / golpes fuertes"
    else:  # 4beats (1 compas)
        base_bars = bar_beats if len(bar_beats) >= 3 else beats[::4]
        cut_grid = [t for t in base_bars if t >= max(0.85, beat_sec * 1.8)]
        mode_lbl = "cada 4 beats (1 compás)"

    edl = item.get("edl") or []
    # Asegurar que haya suficientes puntos de corte para todos los clips
    while len(cut_grid) < len(edl):
        last_t = cut_grid[-1] if cut_grid else 0.0
        mult = 2 if mode == "2beats" else (8 if mode == "8beats" else 4)
        cut_grid.append(round(last_t + beat_sec * mult, 3))

    prev_t = 0.0
    assigned_durs = []
    for i, c in enumerate(edl):
        # Cuantizar a frames exactos de 30fps
        target_end = round(round(cut_grid[i] * 30.0) / 30.0, 3)
        target_dur = round(max(0.45, target_end - prev_t), 3)

        # Compensar Freeze Frame y Slow-Mo para que el clip RENDERIZADO mida exacto target_dur
        frz_add = float(c.get("freeze_dur", 1.2)) if bool(c.get("freeze_enabled", False)) else 0.0
        eff_target = max(0.45, target_dur - frz_add)
        sv = max(0, min(100, int(c.get("slowmo", 0) or 0)))
        if sv > 0:
            slow_factor = 1.0 + (sv / 100.0) * 1.4
            src_needed = round(eff_target / (0.5 + 0.5 * slow_factor), 3)
        else:
            src_needed = round(eff_target, 3)

        # Verificar que el archivo original alcance para esa duracion (si no, jalar start hacia atras)
        src_p = Path(c.get("path", ""))
        if src_p.exists():
            src_tot = float(get_dur(src_p) or 0.0)
            if src_tot > 0.5:
                st = max(0.0, float(c.get("start", 0.0)))
                if st + src_needed > src_tot - 0.08:
                    st = max(0.0, round(src_tot - src_needed - 0.08, 2))
                    c["start"] = st
                if src_needed > src_tot - 0.1:
                    src_needed = round(max(0.45, src_tot - 0.1), 3)
                    target_dur = round(src_needed + frz_add, 3)

        c["duration"] = round(max(0.4, src_needed), 2)
        c["beat_target_dur"] = target_dur
        assigned_durs.append(target_dur)
        prev_t = round(prev_t + target_dur, 3)

    avg_d = round(sum(assigned_durs) / max(1, len(assigned_durs)), 2)
    music["bpm"] = bpm
    music["beat_mode"] = mode
    music["beat_summary"] = f"Cortes {mode_lbl} (~{avg_d}s)"
    music["enabled"] = True
    item["music"] = music
    item["edl"] = edl
    mp.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return render_mesa_video(mid, include_music=True, burn_texts=False)


def parse_whisper_segments(stdout_text: str) -> list:
    segs, pat = [], re.compile(r"\[(\d+):(\d+):(\d+\.\d+)\s*-->\s*(\d+):(\d+):(\d+\.\d+)\]\s*(.*)")
    for line in (stdout_text or "").splitlines():
        m = pat.search(line.strip())
        if not m: continue
        s = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        e = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + float(m.group(6))
        t = m.group(7).strip()
        if t and e > s + 0.08: segs.append({"idx": len(segs), "start": round(s, 2), "end": round(e, 2), "text": t})
    return segs

def process_mesa_voiceover(mid: str, raw_audio_path: Path, script_text: str = "") -> dict:
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists(): raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp.read_text()))
    tmp_dir = mdir / "tmp_vo"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(exist_ok=True)
    clean_wav = tmp_dir / "clean_full.wav"
    run_cmd(["ffmpeg", "-y", "-i", str(raw_audio_path), "-af", "highpass=f=85,lowpass=f=12500,afftdn=nf=-20,loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "16000", "-ac", "1", str(clean_wav)])
    vo_out, transcript, kept_segs = mdir / "vo_clean.mp3", "", []
    wbin = find_whisper()
    if wbin and MODEL_PATH.exists() and clean_wav.exists():
        r = run_cmd([wbin, "-m", str(MODEL_PATH), "-l", "es", "-f", str(clean_wav)])
        segs = parse_whisper_segments(r.stdout or "")
        if segs:
            keep_indices = [s["idx"] for s in segs]
            try:
                prompt = f"Editor de audio voiceover. Guion referencia: {script_text or item.get('guion_voiceover', '')}\nSegmentos crudos: {json.dumps(segs, ensure_ascii=False)}\nElimina trabas, errores y repeticiones. Deja SOLO la mejor toma final en orden.\nResponde SOLO JSON con clave 'keep_indices' (lista de enteros)."
                res = call_ollama(PLAN_MODEL, [{"role": "user", "content": prompt}], keep_alive="1m", timeout=90)
                cand = [int(i) for i in (res.get("keep_indices") or []) if 0 <= int(i) < len(segs)]
                if cand: keep_indices = sorted(set(cand))
            except Exception: pass
            kept_segs = [segs[i] for i in keep_indices]
            transcript = " ".join(s["text"] for s in kept_segs)
            cut_wavs = []
            for ki, sg in enumerate(kept_segs):
                st = max(0.0, sg["start"] - 0.06)
                du = max(0.15, (sg["end"] - st) + 0.08)
                cw = tmp_dir / f"seg_{ki}.wav"
                run_cmd(["ffmpeg", "-y", "-ss", str(st), "-t", str(du), "-i", str(clean_wav), "-ar", "44100", "-ac", "2", str(cw)])
                if cw.exists() and cw.stat().st_size > 400: cut_wavs.append(cw)
            if cut_wavs:
                ctxt = tmp_dir / "vo_cat.txt"
                ctxt.write_text("\n".join(f"file '{w.resolve()}'" for w in cut_wavs))
                run_cmd(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ctxt), "-af", "silenceremove=stop_periods=-1:stop_duration=0.32:stop_threshold=-38dB,loudnorm=I=-14:TP=-1.5:LRA=9", "-c:a", "libmp3lame", "-b:a", "192k", str(vo_out)])
    if not vo_out.exists() or vo_out.stat().st_size < 500:
        run_cmd(["ffmpeg", "-y", "-i", str(clean_wav if clean_wav.exists() else raw_audio_path), "-af", "silenceremove=stop_periods=-1:stop_duration=0.38:stop_threshold=-38dB,loudnorm=I=-14:TP=-1.5:LRA=9", "-c:a", "libmp3lame", "-b:a", "192k", str(vo_out)])
    shutil.rmtree(tmp_dir, ignore_errors=True)
    item.update({"voiceover_file": "vo_clean.mp3", "voiceover_url": f"/media/mesa_edicion/{mid}/vo_clean.mp3?t={int(time.time() * 1000)}", "voiceover_transcript": transcript})
    if script_text: item["guion_voiceover"] = script_text
    mp.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return {"item": render_mesa_video(mid, include_music=True), "transcript": transcript, "kept_count": len(kept_segs)}

def remove_mesa_voiceover(mid: str) -> dict:
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists(): raise FileNotFoundError("Video no encontrado.")
    item = json.loads(mp.read_text())
    (mdir / "vo_clean.mp3").unlink(missing_ok=True)
    item.update({"voiceover_file": "", "voiceover_url": "", "voiceover_transcript": ""})
    mp.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return render_mesa_video(mid, include_music=True)

def save_mesa_draft(mid: str, updates: dict = None) -> dict:
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists(): raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    if updates:
        for k in ["titulo", "guion_voiceover", "audio_mix", "text_overlay", "text_overlays", "photo_overlays", "edl", "music", "jarvis_active", "jarvis_note", "thumbnail"]:
            if k in updates and updates[k] is not None:
                item[k] = updates[k]
    item = _ensure_text_overlays(item)
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item

def mark_mesa_ready(mid: str, export_mode: str = "with_music", updates: dict = None) -> dict:
    READY_DIR = get_export_dir(create=True)
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists(): raise FileNotFoundError("Video no encontrado.")
    item = save_mesa_draft(mid, updates=updates) if updates else _ensure_text_overlays(json.loads(mp_json.read_text()))
    READY_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_\-]+", "_", item.get("titulo", mid)).strip("_") or mid
    exported = list(item.get("exported_paths") or [])
    if export_mode in ("with_music", "both"):
        dst = READY_DIR / f"{safe}_CON_MUSICA_{mid[-4:]}.mp4"
        render_mesa_video(mid, include_music=True, out_override=dst, burn_texts=True)
        if str(dst) not in exported: exported.append(str(dst))
    if export_mode in ("no_music", "both"):
        dst_no = READY_DIR / f"{safe}_SIN_MUSICA_{mid[-4:]}.mp4"
        render_mesa_video(mid, include_music=False, out_override=dst_no, burn_texts=True)
        if str(dst_no) not in exported: exported.append(str(dst_no))
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    if isinstance(item.get("thumbnail"), dict) and (item["thumbnail"].get("raw_url") or item["thumbnail"].get("overlay")):
        try:
            dst_th = READY_DIR / f"PORTADA_{safe}_{mid[-4:]}.jpg"
            render_mesa_thumbnail(mid, thumb_cfg=item["thumbnail"], out_override=dst_th)
            if dst_th.exists() and str(dst_th) not in exported:
                exported.append(str(dst_th))
        except Exception:
            pass
    item["ready"] = True
    item["exported_paths"] = exported
    _auto_organize_export_dir(EXPORT_DIR if "EXPORT_DIR" in globals() else Path(out_dir if "out_dir" in locals() else "/Volumes/RAYCUE/ContentApp_Exportados"))
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item

def _extract_clip_date_str(edl: list) -> str:
    from datetime import datetime
    meses = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
    for c in (edl or []):
        p = Path(c.get("path", ""))
        if not p.exists(): continue
        try:
            r = run_cmd(["ffprobe", "-v", "error", "-show_entries", "format_tags=creation_time", "-of", "default=nk=1:nw=1", str(p)])
            raw = (r.stdout or "").strip()
            if len(raw) >= 10:
                dt = datetime.fromisoformat(raw[:19].replace("Z", ""))
                return f"{dt.day} {meses[dt.month - 1]} {dt.year}"
        except Exception:
            pass
        try:
            dt = datetime.fromtimestamp(p.stat().st_mtime)
            return f"{dt.day} {meses[dt.month - 1]} {dt.year}"
        except Exception:
            pass
    return ""

JARVIS_TASTE_PATH = DATA_DIR / "jarvis_taste.json"

def _load_jarvis_taste() -> dict:
    if JARVIS_TASTE_PATH.exists():
        try:
            return json.loads(JARVIS_TASTE_PATH.read_text())
        except Exception:
            pass
    return {"ratings": []}

def _save_jarvis_taste(data: dict):
    JARVIS_TASTE_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False))

FONT_COMPLAINT_HINTS = ("fuente", "tipograf", "font", "letra", "horrible", "fea", "culera", "cagada", "asquerosa", "elimina", "quita")

def get_active_text_styles() -> list:
    taste = _load_jarvis_taste()
    deleted = set(taste.get("permanently_deleted_fonts") or [])
    return [s for s in TEXT_STYLES if s["id"] not in deleted]

def ban_font_permanently(style_id: str) -> dict:
    sid = (style_id or "").strip()
    if not sid:
        return {"ok": False, "deleted": []}
    taste = _load_jarvis_taste()
    deleted = list(taste.get("permanently_deleted_fonts") or [])
    if sid not in deleted:
        deleted.append(sid)
    taste["permanently_deleted_fonts"] = deleted
    _save_jarvis_taste(taste)
    return {"ok": True, "deleted": deleted, "text_styles": get_active_text_styles()}

def _recompute_permanent_font_bans(taste: dict) -> list:
    ratings = taste.get("ratings") or []
    one_star_all = {}
    one_star_font_note = {}
    for r in ratings:
        stars = int(r.get("rating", 0) or 0)
        note = (r.get("note") or "").lower()
        is_font_complaint = any(h in note for h in FONT_COMPLAINT_HINTS)
        if stars == 1:
            for s in (r.get("styles") or []):
                if not s or str(s).startswith("lockup_"):
                    continue
                one_star_all[s] = one_star_all.get(s, 0) + 1
                if is_font_complaint:
                    one_star_font_note[s] = one_star_font_note.get(s, 0) + 1

    deleted = set(taste.get("permanently_deleted_fonts") or [])
    newly_deleted = []
    for s, cnt in one_star_all.items():
        if (cnt >= 5 or one_star_font_note.get(s, 0) >= 2) and s not in deleted:
            deleted.add(s)
            newly_deleted.append(s)
    taste["permanently_deleted_fonts"] = sorted(deleted)
    return newly_deleted

def rate_jarvis_proposal(mid: str, rating: int, note: str = "") -> dict:
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists():
        raise FileNotFoundError("Video no encontrado en Mesa.")
    r_val = max(1, min(5, int(rating)))
    clean_note = (note or "").strip()[:200]
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    ovs = item.get("text_overlays") or []

    used_styles = list({(o.get("lockup") or o.get("style") or "") for o in ovs if (o.get("lockup") or o.get("style"))})
    texts_snap = []
    for o in ovs[:4]:
        if o.get("kind") == "lockup":
            texts_snap.append(" / ".join(x for x in [o.get("line1", ""), o.get("line2", ""), o.get("line3", "")] if x))
        elif o.get("text"):
            texts_snap.append(o.get("text"))

    taste = _load_jarvis_taste()
    prop_key = f"{mid}#{int(item.get('jarvis_iteration', 0))}"
    entry = {
        "proposal_key": prop_key, "ts": time.time(),
        "video": item.get("titulo", mid), "estilo": item.get("estilo", ""),
        "direction": item.get("jarvis_direction", ""),
        "rating": r_val, "note": clean_note,
        "styles": used_styles,
        "fx": list({o.get("fx", "") for o in ovs if o.get("fx")}),
        "text_count": len(ovs), "texts": texts_snap,
    }

    ratings = list(taste.get("ratings") or [])
    updated = False
    for idx_r in range(len(ratings) - 1, -1, -1):
        if ratings[idx_r].get("proposal_key") == prop_key:
            ratings[idx_r] = entry
            updated = True
            break
    if not updated:
        ratings.append(entry)
    taste["ratings"] = ratings[-100:]
    newly_deleted = _recompute_permanent_font_bans(taste)
    _save_jarvis_taste(taste)

    # Si califico 4-5 estrellas, guardar tambien en el banco de frases aprobadas
    if r_val >= 4 and texts_snap:
        bank = _load_phrase_bank()
        appr = list(bank.get("approved_by_user") or [])
        appr.append({"ts": time.time(), "rating": r_val, "styles": used_styles, "texts": texts_snap, "note": clean_note})
        bank["approved_by_user"] = appr[-50:]
        _save_phrase_bank(bank)

    total_r = len(taste["ratings"])
    item["jarvis_rating"] = r_val
    item["jarvis_feedback_note"] = clean_note
    item["jarvis_total_ratings"] = total_r
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return {
        "item": item, "total_ratings": total_r,
        "saved_rating": r_val, "saved_note": clean_note,
        "newly_deleted_fonts": newly_deleted,
        "permanently_deleted_fonts": taste.get("permanently_deleted_fonts") or [],
        "text_styles": get_active_text_styles(),
    }



CLEAN_REF_STYLES = ["ig_sans", "ig_serif", "ig_sans_soft", "ig_serif_italic", "instrument_serif", "cormorant_italic", "space_clean"]

def _norm_txt(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())

CRINGE_AI_WORDS = (
    "oculto", "oculta", "abismo", "manto", "susurro", "susurros", "esencia",
    "travesia", "travesía", "latido", "latidos", "refugio", "eterno", "eterna",
    "magico", "mágico", "magica", "mágica", "paraiso", "paraíso", "chapuzon",
    "chapuzón", "brisa", "infinito", "misterio", "hechizo", "encanto",
    "majestuoso", "celestial", "inmensidad", "profundidades", "esplendor",
    "inolvidable", "fascinante", "maravilla", "maravillas", "sumergete",
    "sumérgete", "adentrate", "adéntrate", "descubre", "tesoro", "encantado",
    "ensueno", "ensueño", "sin igual", "el azul", "el silencio del", "capitulo",
    "capítulo", "sendero", "latir", "alma", "sueños", "suenos", "sonando", "soñando",
    "out of office", "fuera de ruta", "fuera de la ruta", "modo vacaciones",
    "desconectar para conectar", "viviendo al maximo", "viviendo al máximo"
)

def _is_cringe_ai_phrase(txt: str) -> bool:
    low = (txt or "").strip().lower()
    if not low:
        return True
    if any(w in low for w in CRINGE_AI_WORDS):
        return True
    # Evitar palabras repetidas pegadas ("en el el", "de de")
    words = re.findall(r"[a-záéíóúñü0-9]+", low)
    for a, b in zip(words, words[1:]):
        if a == b:
            return True
    return False

def _is_bad_project_title(txt: str, source_project: str) -> bool:
    t = (txt or "").strip()
    if len(t) < 2:
        return True
    if _is_cringe_ai_phrase(t):
        return True
    nt = _norm_txt(t)
    np_ = _norm_txt(source_project)
    if np_ and len(np_) >= 3 and (nt == np_ or nt.startswith(np_) or np_ in nt):
        return True
    if nt in {"minivlog", "vlog", "viaje", "travel", "snorkel", "playa", "mar", "video", "reel", "diario"}:
        return True
    if re.fullmatch(r"[a-z]+\s*\d+", t.lower()):
        return True
    return False


def _analyze_taste_memory() -> dict:
    """Convierte jarvis_taste.json en vetos reales, eliminaciones permanentes y favoritos."""
    taste = _load_jarvis_taste()
    ratings = taste.get("ratings") or []
    perm_deleted = set(taste.get("permanently_deleted_fonts") or [])

    style_score, fx_score = {}, {}
    banned_texts = set()
    liked_examples, disliked_notes = [], []

    for r in ratings:
        stars = int(r.get("rating", 0) or 0)
        note = (r.get("note") or "").strip()
        styles = r.get("styles") or []
        fxs = r.get("fx") or []
        texts = r.get("texts") or []

        if stars <= 2:
            for s in styles:
                style_score[s] = style_score.get(s, 0) - (3 - stars) * 2
            for f in fxs:
                fx_score[f] = fx_score.get(f, 0) - 1
            for tx in texts:
                if tx: banned_texts.add(_norm_txt(tx))
            if note:
                disliked_notes.append(f"{stars}★: {note} (estilo: {styles})")
        elif stars >= 4:
            for s in styles:
                style_score[s] = style_score.get(s, 0) + (stars - 2) * 2
            for f in fxs:
                fx_score[f] = fx_score.get(f, 0) + 1
            liked_examples.append({"rating": stars, "styles": styles, "texts": texts[:3], "note": note})
        elif stars == 3 and note:
            disliked_notes.append(f"3★ ajuste: {note}")

    banned_styles = perm_deleted | {s for s, sc in style_score.items() if sc < 0}
    preferred_styles = [s for s, sc in sorted(style_score.items(), key=lambda x: -x[1]) if sc > 0 and s not in perm_deleted]

    allowed_styles = []
    for s in preferred_styles + CLEAN_REF_STYLES:
        if s not in banned_styles and s not in allowed_styles:
            allowed_styles.append(s)
    if not allowed_styles:
        allowed_styles = [s for s in ["ig_sans", "ig_serif"] if s not in perm_deleted] or ["ig_sans"]

    all_lockups = [lp["id"] for lp in LOCKUP_PRESETS]
    allowed_lockups = [lk for lk in all_lockups if style_score.get(lk, 0) >= -3] or all_lockups
    allowed_fx = [f for f in ["fade", "slide_up", "none", "pop"] if fx_score.get(f, 0) >= -1] or ["fade", "none"]

    return {
        "total": len(ratings),
        "allowed_styles": allowed_styles,
        "allowed_lockups": allowed_lockups,
        "banned_styles": sorted(banned_styles),
        "permanently_deleted": sorted(perm_deleted),
        "preferred_styles": preferred_styles,
        "allowed_fx": allowed_fx,
        "banned_texts": banned_texts,
        "liked_examples": liked_examples[-5:],
        "disliked_notes": disliked_notes[-6:],
    }

def _resolve_mesa_tags(item: dict) -> list:
    """Obtiene los tags reales del proyecto original incluso en videos ya pasados a Mesa."""
    tags = list(item.get("tags") or [])
    if tags:
        return tags
    try:
        from engine import DATA_DIR
        cand_pids = [item.get("source_pid"), item.get("project_id"), item.get("pid")]
        for pid in cand_pids:
            if not pid:
                continue
            for st in ("entregados", "en_proceso", "pendientes"):
                mf = DATA_DIR / st / str(pid) / "meta.json"
                if mf.exists():
                    m = json.loads(mf.read_text(encoding="utf-8"))
                    if m.get("tags"):
                        return list(m["tags"])
        src_name = (item.get("source_project") or "").strip().lower()
        if src_name:
            base = DATA_DIR / "entregados"
            if base.exists():
                for d in base.iterdir():
                    mf = d / "meta.json"
                    if mf.exists():
                        try:
                            m = json.loads(mf.read_text(encoding="utf-8"))
                            if (m.get("name") or "").strip().lower() == src_name and m.get("tags"):
                                return list(m["tags"])
                        except Exception:
                            pass
    except Exception:
        pass
    return []

def _tag_buckets_for_phrase_bank(tags: list, entorno_dom: str, has_friends: bool) -> list:
    """Mapea los tags reales a bolsas exactas de phrase_bank.json en orden de prioridad."""
    tset = set(tags or [])
    buckets = []
    def add_b(name):
        if name not in buckets:
            buckets.append(name)

    if tset and {"montana_hike", "rio_cascada", "hot_springs", "cliff_aventura"}:
        add_b("montana")
    if "camping" in tset:
        add_b("camping")
    if tset and {"roadtrip", "viaje_europa", "desierto_cabos"}:
        add_b("roadtrip")
    if tset and {"dia_vida", "ciudad", "comida_cafe", "vinedo_campo"}:
        add_b("dia_vida")
    if tset and {"gym_entreno", "surf_deporte"}:
        add_b("deporte")
    if tset and {"amigos_social", "fiesta_noche", "musica"}:
        add_b("amigos")
    if "solo_reflexivo" in tset:
        add_b("solo")
    if (tset and {"mar_playa", "snorkel"}) or (entorno_dom == "underwater" and not buckets):
        add_b("underwater")
    if has_friends and "amigos" not in buckets and not (tset and {"solo_reflexivo", "dia_vida"}):
        add_b("amigos")
    add_b("general")
    return buckets

def _judge_naturalness(phrase: str, source_project: str, tags: list = None) -> bool:
    """2do pase critico: descarta frases de IA, clichés genéricos o incoherentes con los tags reales."""
    clean = (phrase or "").strip()
    if not clean or _is_bad_project_title(clean, source_project) or _is_cringe_ai_phrase(clean):
        return False
    low = clean.lower()
    tset = set(tags or [])
    if tset:
        from engine import WATER_TAGS, tag_labels_text
        if not (tset and WATER_TAGS) and any(w in low for w in ("bajo el agua", "en el mar", "snorkel", "olas", "playa", "tortuga")):
            return False
        tags_str = tag_labels_text(list(tset))
        tag_ctx = f"Contexto/tags reales del video: {tags_str}. Rechaza si no encaja con ese contexto o usa clichés tipo 'out of office' / 'fuera de la ruta'.\n"
    else:
        tag_ctx = ""
    try:
        j_prompt = (
            f"Evalúa esta frase/título para un Reel de Instagram en español mexicano natural: \"{clean}\"\n"
            f"{tag_ctx}"
            "Rechaza si suena a traducción rara, frase sin sentido, folleto turístico, cursi, artificial o cliché genérico de vacaciones.\n"
            "Aprueba si una persona real escribiría eso tal cual en su Reel/Vlog.\n"
            "Responde SOLO JSON con: naturalidad (1 a 10), suena_real (bool)."
        )
        jr = call_ollama(PLAN_MODEL, [{"role": "user", "content": j_prompt}], keep_alive="1m", timeout=35, temperature=0.2) or {}
        score = int(jr.get("naturalidad", 0) or 0)
        return bool(jr.get("suena_real", False)) and score >= 7
    except Exception:
        return False


def reset_jarvis_taste() -> dict:
    _save_jarvis_taste({"ratings": []})
    return {"ok": True, "total_ratings": 0}

def _fallback_creative_bank(entorno_dom: str, has_friends: bool, mode: str, iteration: int, banned_norms: set, has_turtle: bool = False, prefer_en: bool = False) -> dict:
    """Frases 100% humanas y naturales (como realmente escribe alguien en IG — cero poesia IA)."""
    if mode == "title_3fonts":
        if prefer_en:
            combos = [
                ("Out of office", "out of", "OFFICE", "all day"),
                ("Needed this", "really needed", "THIS", "right now"),
                ("Salt water", "just", "SALT WATER", "and sun"),
                ("No plans", "zero", "PLANS", "best day"),
                ("Good days", "more days", "LIKE THIS", "please"),
            ]
        elif entorno_dom == "underwater":
            combos = [
                ("Cambié el tráfico", "cambié el", "TRÁFICO", "por esto"),
                ("Fuera de oficina", "fuera de", "OFICINA", "todo el día"),
                ("Un rato en el mar", "un rato", "EN EL MAR", "sin prisas"),
                ("Cero pendientes", "modo", "SIN SEÑAL", "por hoy"),
                ("El mejor plan", "el mejor", "PLAN", "de la semana"),
                ("Nos fuimos al agua", "nos fuimos", "AL AGUA", "sin plan"),
                ("Out of office", "out of", "OFFICE", "all day"),
                ("Más días así", "así deberían", "SER", "los lunes"),
            ]
            if has_turtle:
                combos.insert(0, ("Nadar con tortugas", "hoy tocó", "NADAR", "con tortugas"))
        elif has_friends:
            combos = [
                ("Qué buen plan", "qué buen", "PLAN", "con esta gente"),
                ("Cero itinerario", "cero", "ITINERARIO", "todo salió bien"),
                ("Un buen fin", "un fin de", "SEMANA", "que valió todo"),
                ("Cambié el tráfico", "cambié el", "TRÁFICO", "por esto"),
                ("Fuera de oficina", "fuera de", "OFICINA", "con amigos"),
            ]
        else:
            combos = [
                ("Cambié el tráfico", "cambié el", "TRÁFICO", "por esto"),
                ("Fuera de la ciudad", "un fin", "FUERA", "de la ciudad"),
                ("Sin prisa", "un rato", "SIN PRISA", "por acá"),
                ("El mejor plan", "el mejor", "PLAN", "del mes"),
                ("Out of office", "out of", "OFFICE", "all day"),
            ]
        for off in range(len(combos)):
            tit, l1, l2, l3 = combos[(iteration - 1 + off) % len(combos)]
            if _norm_txt(f"{l1}{l2}{l3}") not in banned_norms:
                return {"titulo": tit, "l1": l1, "l2": l2, "l3": l3}
        tit, l1, l2, l3 = combos[(iteration - 1) % len(combos)]
        return {"titulo": tit, "l1": l1, "l2": l2, "l3": l3}

    if mode == "title_clean":
        if prefer_en:
            titles = [
                ("Out of office", "out of office", "zero emails"),
                ("Life lately", "life lately", "more of this"),
                ("Offline today", "offline for the day", ""),
            ]
        elif entorno_dom == "underwater":
            titles = [
                ("Fuera de oficina", "fuera de oficina", "un rato en el mar"),
                ("Cambié los correos", "cambié los correos por esto", ""),
                ("Un rato en el agua", "un rato en el agua", "cero pendientes"),
                ("Así se reinicia", "así se reinicia la semana", ""),
                ("Sin señal hoy", "sin señal por hoy", "y ni falta hace"),
            ]
            if has_turtle:
                titles.insert(0, ("Con tortugas", "hoy tocó nadar con tortugas", ""))
        else:
            titles = [
                ("Fuera de la ciudad", "fuera de la ciudad", "un buen fin"),
                ("Cambié el tráfico", "cambié el tráfico por esto", ""),
                ("Sin itinerario", "un fin sin itinerario", ""),
                ("Hacía falta salir", "salir un rato hace falta", ""),
            ]
        for off in range(len(titles)):
            tit, h1, h2 = titles[(iteration - 1 + off) % len(titles)]
            if _norm_txt(h1) not in banned_norms:
                return {"titulo": tit, "h1": h1, "h2": h2}
        tit, h1, h2 = titles[(iteration - 1) % len(titles)]
        return {"titulo": tit, "h1": h1, "h2": h2}

    if mode == "story":
        stories = [
            ("Plan tranquilo", ["Según yo era plan tranquilo", "nadie trajo itinerario", "nadie sabe qué hora es", "cero pendientes resueltos", "10/10 repetiría mañana"]),
            ("Solo un rato", ["Dije 'solo un rato'", "spoiler: fueron cuatro horas", "se me olvidó el celular", "y honestamente", "hacía demasiada falta"]),
            ("Cero estrategia", ["Plan original: descansar", "lo que realmente pasó:", "nos fuimos sin pensar", "todo salió improvisado", "y fue el mejor día del mes"]),
        ]
        if entorno_dom == "underwater":
            stories.insert(0, ("Correos vs mar", ["Arriba: correos y tráfico", "aquí abajo: puro silencio", "cero notificaciones", "cero prisas", "así deberían ser los lunes"]))
        tit, lines = stories[(iteration - 1) % len(stories)]
        return {"titulo": tit, "lines": lines}

    hooks = [
        ("Todos los días así", "mi problema es que creo que todos los días deberían verse así"),
        ("Malas ideas", "espero que te gusten las malas ideas porque tengo muchas"),
        ("Empieza a grabar", "si me escuchas decir 'ya qué', detenme o empieza a grabar"),
        ("Se fue el día", "dije que solo iba un rato y se me fue el día entero"),
        ("No me busquen", "si me buscan esta semana, mejor no me busquen"),
        ("Cero arrepentimientos", "cambié juntas de Zoom por esto y cero arrepentimientos"),
        ("Mejor sin plan", "nadie trajo plan y salió mejor que cualquier itinerario"),
    ]
    for off in range(len(hooks)):
        t_cand, h_cand = hooks[(iteration - 1 + off) % len(hooks)]
        if _norm_txt(h_cand) not in banned_norms:
            return {"titulo": t_cand, "hook": h_cand}
    t_cand, h_cand = hooks[(iteration - 1) % len(hooks)]
    return {"titulo": t_cand, "hook": h_cand}


def jarvis_auto_edit(mid: str, updates: dict = None) -> dict:
    """Director creativo de TEXTOS solamente (NUNCA toca clips, slow-mo ni encuadre):
    - Videos largos (>18s) o Cine/Vlog: Lockup integrado (1 sola pieza de 3.5s) de tus 5 referencias.
    - Reels cortos (<=18s): Hook divertido real todo el reel, Lockup integrado o Micro-historia.
    - Todas las frases pasan por Juez de Naturalidad + phrase_bank.json."""
    item = save_mesa_draft(mid, updates=updates)
    mdir = MESA_DIR / mid
    edl = item.get("edl") or []
    render_p = mdir / "render.mp4"
    total_dur = get_dur(render_p) if render_p.exists() else sum(float(c.get("duration", 2.0)) for c in edl)
    total_dur = max(3.0, round(float(total_dur or 15.0), 1))

    source_proj = (item.get("source_project") or "").strip()
    estilo_low = (item.get("estilo") or "").lower()
    iteration = int(item.get("jarvis_iteration", 0)) + 1
    prev_hist = list(item.get("jarvis_history") or [])[-10:]
    prev_norms = {_norm_txt(h) for h in prev_hist}

    mem = _analyze_taste_memory()
    bank = _load_phrase_bank()
    allowed_styles = mem["allowed_styles"]
    allowed_lockups = mem["allowed_lockups"]
    banned_norms = mem["banned_texts"] | prev_norms
    from engine import build_tag_tone_guide, tag_labels_text

    proj_tags = _resolve_mesa_tags(item)
    if proj_tags and not item.get("tags"):
        item["tags"] = proj_tags
    tags_str = tag_labels_text(proj_tags) if proj_tags else "General / Cotidiano"
    tone_guide = build_tag_tone_guide(proj_tags)
    avoid_list = [h for h in prev_hist[-6:] if h]
    avoid_str = ("NO repitas ni recicles nada parecido a: " + " | ".join(avoid_list) + "\n") if avoid_list else ""

    cur_t, uw_cnt, social_cnt = 0.0, 0, 0
    has_turtle = False
    clips_brief = []
    for i, c in enumerate(edl):
        d = max(0.4, float(c.get("duration", 2.0)))
        ent = c.get("entorno", "surface")
        desc_c = (c.get("desc") or "")[:90]
        if ent == "underwater" or (c.get("color_preset") or "") in ("underwater_auto", "ocean_blue_nat", "deep_reef"):
            uw_cnt += 1
        if c.get("es_social") or c.get("tipo") == "social":
            social_cnt += 1
        if "tortuga" in desc_c.lower() or "turtle" in desc_c.lower():
            has_turtle = True
        clips_brief.append({"idx": i, "desc": desc_c, "entorno": ent, "tipo": c.get("tipo", "paisaje")})
        cur_t += d

    entorno_dom = "underwater" if uw_cnt >= max(1, len(edl) // 2) else "surface"
    has_friends = social_cnt >= 1
    tag_buckets = _tag_buckets_for_phrase_bank(proj_tags, entorno_dom, has_friends)
    is_cine_or_vlog = any(k in estilo_low for k in ("cine", "vlog", "doc", "youtube", "nostalgia"))
    is_long_video = (total_dur > 18.5) or (is_cine_or_vlog and total_dur > 13.0)

    if is_long_video:
        mode = "story" if (len(edl) >= 5 and iteration % 5 == 0) else "lockup_intro"
    else:
        cycle = ["sticky_hook", "lockup_intro", "story"] if len(edl) >= 4 else ["sticky_hook", "lockup_intro"]
        mode = cycle[(iteration - 1) % len(cycle)]

    chosen_fx = "fade" if mode in ("lockup_intro", "story") else "none"
    if chosen_fx not in mem["allowed_fx"]:
        chosen_fx = mem["allowed_fx"][0]

    intro_start = 0.4
    intro_end = round(min(max(2.6, total_dur * 0.24), 3.9, total_dur - 0.4), 1)
    if intro_end <= intro_start + 1.0:
        intro_end = round(min(total_dur, intro_start + 2.5), 1)

    new_ovs = []
    is_horiz = (item.get("aspect") == "16:9")

    if mode == "lockup_intro":
        chosen_lk = allowed_lockups[(iteration - 1) % len(allowed_lockups)]
        lk_meta = next((p for p in LOCKUP_PRESETS if p["id"] == chosen_lk), LOCKUP_PRESETS[0])
        is_3line = (chosen_lk in ("lockup_blur3", "lockup_editorial"))

        pool_key = "lockup_blur3" if chosen_lk == "lockup_blur3" else "lockup_vlog"
        sub_bank = bank.get(pool_key) or {}
        cands = []
        if entorno_dom == "underwater" and has_turtle:
            cands.extend(sub_bank.get("underwater_turtle") or [])
        for bk in tag_buckets:
            cands.extend(sub_bank.get(bk) or [])
        if not cands:
            cands = [{"l1": "UN DÍA", "l2": "sin filtro", "l3": "ep. 01"}]

        pick = None
        try:
            sample_refs = cands[:3]
            refs_txt = " | ".join(
                f"l1='{x.get('l1','')}' l2='{x.get('l2','')}' l3='{x.get('l3','')}'"
                for x in sample_refs
            )
            p_lk = (
                f"Crea un título corto y ORIGINAL de portada (3.5s al inicio) para un Reel/Vlog en español mexicano.\n"
                f"TAGS REALES DEL PROYECTO: {tags_str}.\n"
                f"TONO OBLIGATORIO SEGÚN TAGS:\n{tone_guide}\n"
                f"{avoid_str}"
                f"PROHIBIDO usar '{source_proj}', clichés gastados ('out of office', 'fuera de ruta', 'fuera de la ruta', 'modo vacaciones') ni cursilerías.\n"
                f"Referencia de formato (NO copies literal, inventa algo fresco acorde a las escenas): {refs_txt}\n"
                f"Escenas reales del video: {json.dumps(clips_brief[:5], ensure_ascii=False)}\n"
                "Responde SOLO JSON con: l1 (1-3 palabras), l2 (1-3 palabras), l3 (0-2 palabras, ej 'ep. 01', '6:00 am' o vacío)."
            )
            r_lk = call_ollama(PLAN_MODEL, [{"role": "user", "content": p_lk}], keep_alive="1m", timeout=45, temperature=0.85) or {}
            cl1 = str(r_lk.get("l1") or "").strip().strip('"')[:22]
            cl2 = str(r_lk.get("l2") or "").strip().strip('"')[:24]
            cl3 = str(r_lk.get("l3") or "").strip().strip('"')[:18]
            joined = f"{cl1} {cl2} {cl3}".strip()
            if cl1 and cl2 and _norm_txt(joined) not in banned_norms and _judge_naturalness(joined, source_proj, tags=proj_tags):
                pick = {"l1": cl1, "l2": cl2, "l3": cl3}
        except Exception:
            pick = None

        if not pick:
            fresh_cands = [
                c for c in cands
                if _norm_txt(f"{c.get('l1','')} {c.get('l2','')} {c.get('l3','')}") not in banned_norms
            ]
            pool_pick = fresh_cands if fresh_cands else cands
            pick = pool_pick[(iteration - 1) % len(pool_pick)]

        l1, l2, l3 = pick.get("l1", "UN DÍA"), pick.get("l2", "sin filtro"), (pick.get("l3", "") if is_3line else "")
        now_ts = int(time.time())
        new_ovs = [{
            "id": f"jarvis_lk_{now_ts}",
            "kind": "lockup",
            "lockup": chosen_lk,
            "style": chosen_lk,
            "line1": l1,
            "line2": l2,
            "line3": l3,
            "text": " · ".join(x for x in [l1, l2, l3] if x),
            "color": "",
            "x": 0.5,
            "y": 0.46,
            "size": 100 if not is_horiz else 92,
            "start": intro_start,
            "end": intro_end,
            "fx": chosen_fx,
        }]
        summary_key = f"{l1} {l2} {l3}".strip()
        mode_label = f"Lockup Integrado ({intro_start}s–{intro_end}s)"
        st_lbl = lk_meta["label"]

    elif mode == "story":
        chosen_style = allowed_styles[(iteration - 1) % len(allowed_styles)]
        sub_st = bank.get("story") or {}
        st_pool = []
        for bk in tag_buckets:
            st_pool.extend(sub_st.get(bk) or [])
        lines = None
        try:
            p_st = (
                f"Escribe una micro-historia de 3 frases MUY cortas (2 a 5 palabras cada una) para 3 cortes consecutivos de un Reel en español mexicano.\n"
                f"TAGS REALES: {tags_str}.\n"
                f"TONO SEGÚN TAGS:\n{tone_guide}\n"
                f"{avoid_str}"
                f"Escenas: {json.dumps(clips_brief[:4], ensure_ascii=False)}\n"
                "PROHIBIDO clichés ('out of office', 'fuera de la ruta', cursilerías).\n"
                "Responde SOLO JSON con clave 'lineas' (lista de 3 strings cortos)."
            )
            r_st = call_ollama(PLAN_MODEL, [{"role": "user", "content": p_st}], keep_alive="1m", timeout=40, temperature=0.85) or {}
            cand_ls = [str(x).strip().strip('"')[:42] for x in (r_st.get("lineas") or []) if str(x).strip()]
            joined_st = " / ".join(cand_ls[:3])
            if len(cand_ls) >= 3 and _norm_txt(joined_st) not in banned_norms and _judge_naturalness(" ".join(cand_ls[:3]), source_proj, tags=proj_tags):
                lines = cand_ls[:3]
        except Exception:
            lines = None
        if not lines:
            fresh_st = [ls for ls in st_pool if _norm_txt(" / ".join(ls[:3])) not in banned_norms]
            use_st = fresh_st if fresh_st else st_pool
            lines = use_st[(iteration - 1) % max(1, len(use_st))] if use_st else ["Sin plan", "todo salió bien", "repetiría mañana"]
        n_use = min(len(lines), len(edl))
        t_acc = 0.0
        for k in range(n_use):
            cd = max(0.5, float(edl[k].get("duration", 2.0)))
            ts = round(t_acc + 0.05, 1)
            te = round(min(total_dur, t_acc + cd - 0.05), 1)
            if te <= ts + 0.25: te = round(min(total_dur, ts + 0.6), 1)
            new_ovs.append({
                "id": f"jarvis_{int(time.time())}_{k}", "text": lines[k], "style": chosen_style,
                "color": "#ffffff", "x": 0.5, "y": 0.48, "size": 80, "start": ts, "end": te, "fx": chosen_fx
            })
            t_acc += cd
        summary_key = " / ".join(lines[:3])
        mode_label = f"Micro-historia ({n_use} cortes)"
        st_lbl = next((s["label"] for s in TEXT_STYLES if s["id"] == chosen_style), chosen_style)

    else:  # sticky_hook (SOLO Reels cortos <= 18s)
        chosen_style = allowed_styles[(iteration - 1) % len(allowed_styles)]
        sub_hk = bank.get("sticky_hook") or {}
        hk_pool = []
        for bk in tag_buckets:
            hk_pool.extend(sub_hk.get(bk) or [])
        hook_txt = None
        try:
            ex_pool = hk_pool[:2] if hk_pool else ["mi problema es que creo que todos los días deberían verse así"]
            p_hk = (
                f"Escribe UNA frase corta y ORIGINAL (6-13 palabras) para un Reel corto en español mexicano (sin hashtags, sin emojis, cero cursilería).\n"
                f"TAGS REALES DEL PROYECTO: {tags_str}.\n"
                f"TONO OBLIGATORIO SEGÚN TAGS:\n{tone_guide}\n"
                f"{avoid_str}"
                f"PROHIBIDO usar 'out of office', 'fuera de ruta', 'fuera de la ruta', 'modo vacaciones' o frases motivacionales baratas.\n"
                f"Escenas reales: {json.dumps(clips_brief[:4], ensure_ascii=False)}\n"
                f"Referencia de vibra (inventa algo diferente y pegado a los tags): {' | '.join(ex_pool)}\n"
                "Responde SOLO JSON con: hook_text."
            )
            r_hk = call_ollama(PLAN_MODEL, [{"role": "user", "content": p_hk}], keep_alive="1m", timeout=45, temperature=0.88) or {}
            cand_h = str(r_hk.get("hook_text") or "").strip().strip('"').strip("'")[:95]
            if cand_h and _norm_txt(cand_h) not in banned_norms and _judge_naturalness(cand_h, source_proj, tags=proj_tags):
                hook_txt = cand_h
        except Exception:
            hook_txt = None
        if not hook_txt:
            fresh_hk = [ch for ch in hk_pool if _norm_txt(ch) not in banned_norms]
            use_hk = fresh_hk if fresh_hk else hk_pool
            hook_txt = use_hk[(iteration - 1) % len(use_hk)] if use_hk else "mi problema es que creo que todos los días deberían verse así"

        new_ovs = [{
            "id": f"jarvis_{int(time.time())}_0", "text": hook_txt, "style": chosen_style,
            "color": "#ffffff", "x": 0.5, "y": 0.46, "size": 76,
            "start": 0.2, "end": round(max(1.5, total_dur - 0.15), 1), "fx": chosen_fx
        }]
        summary_key = hook_txt
        mode_label = "Hook divertido fijo (Reel corto)"
        st_lbl = next((s["label"] for s in TEXT_STYLES if s["id"] == chosen_style), chosen_style)

    del_tag = f", {len(mem['permanently_deleted'])} eliminadas" if mem["permanently_deleted"] else ""
    mem_tag = f" · 🧠 Memoria: {len(mem['banned_styles'])} vetadas{del_tag}, {len(mem['preferred_styles'])} favs" if mem["total"] > 0 else ""

    item["text_overlays"] = new_ovs
    item["jarvis_iteration"] = iteration
    item["jarvis_direction"] = f"{mode_label} ({st_lbl})"
    item["jarvis_rating"] = 0
    item["jarvis_feedback_note"] = ""
    item["jarvis_total_ratings"] = mem["total"]
    item["jarvis_note"] = f"Propuesta #{iteration} · {mode_label} · {st_lbl}{mem_tag}"
    item["jarvis_active"] = True
    prev_hist.append(summary_key)
    item["jarvis_history"] = prev_hist[-12:]
    if new_ovs:
        _th = dict(item.get("thumbnail") or {})
        _th.setdefault("time", 0.5)
        _th["show_title"] = True
        _th["overlay"] = json.loads(json.dumps(new_ovs[0]))
        _th["final_url"] = ""
        item["thumbnail"] = _th
    (mdir / "mesa.json").write_text(json.dumps(item, indent=2, ensure_ascii=False))
    if new_ovs:
        try:
            _rp = mdir / "render.mp4"
            _raw = mdir / "thumb_raw.jpg"
            if _rp.exists() and (not _raw.exists() or _rp.stat().st_mtime > _raw.stat().st_mtime):
                extract_mesa_thumb_frame(mid, float(item["thumbnail"].get("time", 0.5)))
            _res = render_mesa_thumbnail(mid)
            if isinstance(_res, dict) and isinstance(_res.get("thumbnail"), dict):
                item["thumbnail"] = _res["thumbnail"]
        except Exception:
            pass
    return item






# ====== BANCO DE CLIPS DE ENTREGADOS + DETECTOR INTELIGENTE DE SNIPPETS ======
CLIP_VID_EXTS = {".mp4", ".mov", ".m4v"}

def list_delivered_video_projects() -> list:
    base = DATA_DIR / "entregados"
    out = []
    if not base.exists():
        return out
    for d in base.iterdir():
        mp_j = d / "meta.json"
        if not (d.is_dir() and mp_j.exists()):
            continue
        try:
            m = json.loads(mp_j.read_text())
            if m.get("kind") == "video":
                out.append({
                    "id": m.get("id", d.name),
                    "name": m.get("name", d.name),
                    "created_at": m.get("created_at", 0),
                    "outputs_count": len(m.get("outputs") or []),
                })
        except Exception:
            pass
    out.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return out

WILDLIFE_WORDS = (
    "tortuga", "turtle", "pez", "peces", "fish", "mantarraya", "raya", "stingray",
    "tiburon", "tiburón", "shark", "delfin", "delfín", "dolphin", "ballena", "whale",
    "foca", "lobo marino", "sea lion", "pulpo", "octopus", "medusa", "jellyfish",
    "estrella de mar", "cangrejo", "langosta", "caballo", "perro", "gato", "ave",
    "pajaro", "pájaro", "pelicano", "gaviota", "aguila", "venado", "mono", "animal", "fauna"
)

def _wildlife_from_text(txt: str) -> str:
    low = (txt or "").lower()
    for w in WILDLIFE_WORDS:
        if w in low:
            return w
    return ""

def _analyze_clip_highlight(path: Path, thumb_path: Path, existing_info: dict = None, allow_underwater: bool = True) -> dict:
    import cv2
    from color_engine import analyze_rgb_stats, apply_grade_array, choose_auto_preset

    dur = max(0.5, float(get_dur(path) or 0.0))
    if dur <= 8.0: n_samp = 4
    elif dur <= 25.0: n_samp = 7
    elif dur <= 75.0: n_samp = 11
    else: n_samp = 15

    pad_s = 0.8 if dur > 5.0 else 0.15
    pad_e = max(pad_s + 0.4, dur - (0.6 if dur > 5.0 else 0.15))
    ts_list = [round(pad_s + (pad_e - pad_s) * (i / max(1, n_samp - 1)), 2) for i in range(n_samp)]

    samples = []
    cap = cv2.VideoCapture(str(path))
    if cap.isOpened():
        try:
            for ts in ts_list:
                cap.set(cv2.CAP_PROP_POS_MSEC, ts * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None or frame.size == 0: continue
                h, w = frame.shape[:2]
                tw = 320; th = max(2, int(round(h * (tw / max(1, w)))))
                samples.append((ts, cv2.resize(frame, (tw, th), interpolation=cv2.INTER_AREA)))
        finally:
            cap.release()

    if not samples:
        tmp_f = thumb_path.parent / f"tmp_probe_{thumb_path.stem}.jpg"
        for ts in ts_list[::2]:
            run_cmd(["ffmpeg", "-y", "-ss", str(ts), "-i", str(path), "-vframes", "1", "-vf", "scale=320:-2", "-q:v", "5", str(tmp_f)])
            if tmp_f.exists() and tmp_f.stat().st_size > 300:
                img = cv2.imread(str(tmp_f))
                if img is not None: samples.append((ts, img))
        tmp_f.unlink(missing_ok=True)

    default_stats = {"mean_r": 0.4, "mean_g": 0.4, "mean_b": 0.4, "p10": 0.1, "p50": 0.4, "p90": 0.8, "top_luma": 0.4, "bot_luma": 0.4}
    if not samples:
        best_ts = round(min(max(0.5, dur * 0.35), max(0.5, dur - 1.0)), 1)
        ent0 = (existing_info or {}).get("entorno", "surface")
        if not allow_underwater and ent0 == "underwater": ent0 = "surface"
        return {"duration_total": round(dur, 1), "best_ts": best_ts, "good_windows": [best_ts], "entorno": ent0, "color_stats": (existing_info or {}).get("color_stats") or default_stats}

    scored = []
    for ts, bgr in samples:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        bright = float(np.mean(gray))
        sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        hh, ww = gray.shape
        y0, y1 = int(hh * 0.15), max(int(hh * 0.85), int(hh * 0.15) + 2)
        x0, x1 = int(ww * 0.15), max(int(ww * 0.85), int(ww * 0.15) + 2)
        edge_density = float(np.mean(cv2.Canny(gray[y0:y1, x0:x1], 45, 130) > 0)) * 100.0
        rgb_f = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        med_col = np.median(rgb_f.reshape(-1, 3), axis=0)
        bg_diff = float(np.mean(np.abs(rgb_f[y0:y1, x0:x1] - med_col)))
        valid = (20.0 < bright < 245.0 and sharp > 16.0)
        score = min(sharp, 450.0) * 0.32 + edge_density * 14.0 + bg_diff * 520.0
        if not valid: score *= 0.18
        scored.append({"ts": ts, "score": score, "bgr": bgr, "rgb_f": rgb_f})

    scored.sort(key=lambda x: x["score"], reverse=True)
    min_gap = max(3.0, dur * 0.12)
    good_windows = []
    for item in scored:
        if all(abs(item["ts"] - w) >= min_gap for w in good_windows): good_windows.append(round(item["ts"], 1))
        if len(good_windows) >= 3: break
    if not good_windows: good_windows = [round(scored[0]["ts"], 1)]

    best = scored[0]
    stats = (existing_info or {}).get("color_stats") or analyze_rgb_stats(best["rgb_f"])
    ex_ent = (existing_info or {}).get("entorno", "")
    ex_desc = ((existing_info or {}).get("desc") or "").lower()

    if not allow_underwater:
        ent = "sunset" if (ex_ent == "sunset" or (stats["mean_r"] > stats["mean_b"] * 1.22 and stats["p50"] < 0.62)) else "surface"
    else:
        uw_rgb = (
            (stats["mean_b"] > stats["mean_r"] * 1.15 and stats["mean_g"] > stats["mean_r"] * 1.06)
            or (stats["mean_g"] > stats["mean_r"] * 1.18 and stats["mean_b"] > stats["mean_r"] * 1.04)
        )
        uw_desc = any(k in ex_desc for k in ("bajo el agua", "submarin", "snorkel", "arrecife", "coral", "tortuga", "peces", "underwater"))
        if ex_ent == "underwater" or uw_rgb or uw_desc:
            ent = "underwater"
        elif ex_ent == "sunset" or (stats["mean_r"] > stats["mean_b"] * 1.22 and stats["p50"] < 0.62):
            ent = "sunset"
        else:
            ent = "surface"

    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    th_rgb = best["rgb_f"]
    if ent == "underwater":
        try:
            pre = choose_auto_preset(stats, "underwater", allow_underwater=True)
            th_rgb = apply_grade_array(th_rgb, stats, preset=pre, intensity=0.80)
        except Exception:
            pass
    Image.fromarray(np.clip(th_rgb * 255.0, 0, 255).astype(np.uint8)).save(thumb_path, "JPEG", quality=84)
    return {"duration_total": round(dur, 1), "best_ts": good_windows[0], "good_windows": good_windows, "entorno": ent, "color_stats": stats}


def get_delivered_project_clips(pid: str, force_refresh: bool = False) -> dict:
    import hashlib
    from color_engine import tags_allow_underwater
    pdir = DATA_DIR / "entregados" / pid
    mp_j = pdir / "meta.json"
    if not mp_j.exists(): raise FileNotFoundError("Proyecto entregado no encontrado.")
    meta = json.loads(mp_j.read_text())
    allow_uw = tags_allow_underwater(meta.get("tags") or [])
    cat_path = pdir / "clips_catalog.json"
    thumbs_dir = pdir / "clip_thumbs"
    thumbs_dir.mkdir(parents=True, exist_ok=True)

    edl_info = {}
    for out in (meta.get("outputs") or []):
        out_title = out.get("titulo") or out.get("id") or "Video"
        for c in (out.get("edl") or []):
            pstr = str(c.get("path") or "")
            if not pstr: continue
            key = Path(pstr).name.lower()
            entry = edl_info.setdefault(key, {"used_in": [], "cut": c})
            if out_title not in entry["used_in"]: entry["used_in"].append(out_title)

    cached_by_path = {}
    if cat_path.exists() and not force_refresh:
        try:
            for it in (json.loads(cat_path.read_text()).get("clips") or []):
                cached_by_path[it.get("path", "")] = it
        except Exception: pass

    found_paths, seen_p = [], set()
    search_dirs = [pdir / "inputs"] + [Path(sf) for sf in (meta.get("source_folders") or []) if sf and Path(sf).exists()]
    for d in search_dirs:
        if not d.exists(): continue
        for f in sorted(d.rglob("*"), key=lambda x: x.name.lower()):
            if f.is_file() and not f.name.startswith("._") and f.suffix.lower() in CLIP_VID_EXTS:
                rp = str(f.resolve())
                if rp not in seen_p: seen_p.add(rp); found_paths.append(f)
    for info in edl_info.values():
        p = Path(info["cut"].get("path", ""))
        if p.exists() and str(p.resolve()) not in seen_p:
            seen_p.add(str(p.resolve())); found_paths.append(p)

    clips_out, changed = [], False
    for f in found_paths:
        pstr = str(f.resolve())
        st = f.stat()
        sig = f"{st.st_size}_{int(st.st_mtime)}_v2"
        h = hashlib.md5(pstr.encode("utf-8")).hexdigest()[:12]
        th_name = f"th_{h}.jpg"
        th_path = thumbs_dir / th_name
        edl_entry = edl_info.get(f.name.lower())
        existing_cut = edl_entry["cut"] if edl_entry else None
        used_in = edl_entry["used_in"] if edl_entry else []

        prev = cached_by_path.get(pstr)
        if prev and prev.get("sig") == sig and th_path.exists() and th_path.stat().st_size > 400:
            item = dict(prev)
            item["used_in"] = used_in
            if not allow_uw and item.get("entorno") == "underwater": item["entorno"] = "surface"
            if not item.get("wildlife_label"):
                wl = _wildlife_from_text(item.get("desc", ""))
                if wl: item["wildlife_label"] = wl; item["has_wildlife"] = True
            item["thumb_url"] = f"/media/entregados/{pid}/clip_thumbs/{th_name}?v={int(th_path.stat().st_mtime)}"
            clips_out.append(item)
            continue

        info_res = _analyze_clip_highlight(f, th_path, existing_info=existing_cut, allow_underwater=allow_uw)
        best_ts, dur_tot = info_res["best_ts"], info_res["duration_total"]
        rec_dur = round(min(3.0, max(1.2, dur_tot - best_ts)), 1) if dur_tot > 1.5 else round(max(0.5, dur_tot), 1)
        if existing_cut and existing_cut.get("start") is not None:
            es = round(float(existing_cut.get("start", 0.0)), 1)
            if all(abs(es - w) >= 2.5 for w in info_res["good_windows"]): info_res["good_windows"].append(es)

        desc_txt = (existing_cut or {}).get("desc", "")
        wl = (existing_cut or {}).get("animales") or _wildlife_from_text(desc_txt)
        item = {
            "id": h, "file": f.name, "path": pstr, "sig": sig,
            "duration_total": dur_tot, "best_ts": best_ts, "recommended_dur": rec_dur,
            "good_windows": info_res["good_windows"][:3], "entorno": info_res["entorno"],
            "orientacion": (existing_cut or {}).get("orientacion", "ok"),
            "color_stats": info_res["color_stats"],
            "has_voice": bool((existing_cut or {}).get("has_voice", False)),
            "es_vlog_talking": bool((existing_cut or {}).get("es_vlog_talking", False)),
            "desc": desc_txt,
            "has_wildlife": bool(wl), "wildlife_label": wl,
            "used_in": used_in,
            "thumb_url": f"/media/entregados/{pid}/clip_thumbs/{th_name}?v={int(time.time())}" if th_path.exists() else "",
        }
        clips_out.append(item)
        changed = True

    if changed or not cat_path.exists():
        cat_path.write_text(json.dumps({"project_id": pid, "project_name": meta.get("name", pid), "clips": clips_out}, indent=2, ensure_ascii=False))
    return {"project_id": pid, "project_name": meta.get("name", pid), "allow_underwater": allow_uw, "clips": clips_out}

def scan_project_wildlife(pid: str) -> dict:
    """Usa Vision local (qwen2.5vl) sobre las miniaturas de cada clip para etiquetar animales (tortugas, peces, mantarrayas, fauna) y submarinos reales."""
    import base64
    from engine import VISION_MODEL
    from color_engine import tags_allow_underwater

    cat = get_delivered_project_clips(pid, force_refresh=False)
    pdir = DATA_DIR / "entregados" / pid
    meta = json.loads((pdir / "meta.json").read_text())
    allow_uw = tags_allow_underwater(meta.get("tags") or [])
    thumbs_dir = pdir / "clip_thumbs"
    clips = cat.get("clips") or []

    for i, c in enumerate(clips):
        th_p = thumbs_dir / f"th_{c['id']}.jpg"
        if not th_p.exists(): continue
        try:
            b64 = base64.b64encode(th_p.read_bytes()).decode("utf-8")
            prompt = (
                "Mira esta imagen de un video de viaje y responde SOLO JSON con 3 claves:\n"
                "- has_wildlife: true SOLO si se ve claramente un animal (tortuga, pez/peces, mantarraya, tiburon, delfin, lobo marino, ave, perro, caballo, etc.); false si solo hay personas, paisaje o agua vacia.\n"
                "- animal: nombre corto en espanol del animal (ej. 'tortuga', 'peces', 'mantarraya') o '' si no hay.\n"
                + ("- underwater: true si la camara esta sumergida bajo el agua, false si esta afuera." if allow_uw else "- underwater: false")
            )
            res = call_ollama(VISION_MODEL, [{"role": "user", "content": prompt, "images": [b64]}], keep_alive=0 if i == len(clips) - 1 else "1m", timeout=60)
            has_w = bool(res.get("has_wildlife", False))
            an = str(res.get("animal", "") or "").strip().lower()
            if an in {"ninguno", "ninguna", "no", "none", "nada", "false"}: an = ""
            c["has_wildlife"] = has_w and bool(an)
            c["wildlife_label"] = an[:30] if c["has_wildlife"] else ""
            if allow_uw and bool(res.get("underwater", False)):
                c["entorno"] = "underwater"
        except Exception:
            continue

    cat_path = pdir / "clips_catalog.json"
    cat_path.write_text(json.dumps({"project_id": pid, "project_name": meta.get("name", pid), "clips": clips}, indent=2, ensure_ascii=False))
    return {"project_id": pid, "project_name": meta.get("name", pid), "allow_underwater": allow_uw, "clips": clips}

def clear_jarvis_proposal(mid: str) -> dict:
    """Limpia SOLO los textos y el banner de Jarvis sin tocar slow-mo, estabilizacion ni clips."""
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists():
        raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    item["text_overlays"] = []
    item["jarvis_active"] = False
    item["jarvis_note"] = ""
    item["jarvis_rating"] = 0
    item["jarvis_feedback_note"] = ""
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item


def dismiss_jarvis_banner(mid: str) -> dict:
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists():
        raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    item["jarvis_active"] = False
    item["jarvis_note"] = ""
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return item

def extract_mesa_thumb_frame(mid: str, ts: float = 0.5) -> dict:
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists():
        raise FileNotFoundError("Video no encontrado en Mesa.")
    render_p = mdir / "render.mp4"
    if not render_p.exists():
        raise FileNotFoundError("Primero renderiza el video para extraer un frame de portada.")
    dur = max(0.2, float(get_dur(render_p) or 5.0))
    safe_ts = round(max(0.0, min(dur - 0.08, float(ts or 0.0))), 2)
    raw_jpg = mdir / "thumb_raw.jpg"
    run_cmd(["ffmpeg", "-y", "-ss", str(safe_ts), "-i", str(render_p), "-vframes", "1", "-q:v", "2", str(raw_jpg)])
    if not raw_jpg.exists() or raw_jpg.stat().st_size < 1000:
        raise RuntimeError("No se pudo extraer el fotograma en ese segundo.")

    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    th = dict(item.get("thumbnail") or {})
    th["time"] = safe_ts
    th["raw_url"] = f"/media/mesa_edicion/{mid}/thumb_raw.jpg?t={int(time.time() * 1000)}"
    th.setdefault("show_title", True)
    item["thumbnail"] = th
    mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return {"time": safe_ts, "raw_url": th["raw_url"], "thumbnail": th}

def render_mesa_thumbnail(mid: str, thumb_cfg: dict = None, out_override: Path = None) -> dict:
    mdir = MESA_DIR / mid
    mp_json = mdir / "mesa.json"
    if not mp_json.exists():
        raise FileNotFoundError("Video no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp_json.read_text()))
    th = dict(item.get("thumbnail") or {})
    if isinstance(thumb_cfg, dict):
        th.update(thumb_cfg)

    raw_jpg = mdir / "thumb_raw.jpg"
    ts = float(th.get("time", 0.5) or 0.5)
    if not raw_jpg.exists() or th.get("_reextract"):
        extract_mesa_thumb_frame(mid, ts)
        item = _ensure_text_overlays(json.loads(mp_json.read_text()))
        th["raw_url"] = item["thumbnail"]["raw_url"]
        th.pop("_reextract", None)

    base_im = Image.open(raw_jpg).convert("RGBA")
    W, H = base_im.size
    if th.get("show_title", True) and isinstance(th.get("overlay"), dict):
        ov = th["overlay"]
        sp = render_text_sprite(ov, W, H)
        if sp and sp.get("im"):
            im_t = sp["im"]
            cx = int(np.clip(float(ov.get("x", 0.5)), 0.08, 0.92) * W)
            cy = int(np.clip(float(ov.get("y", 0.46)), 0.08, 0.92) * H)
            ox = int(np.clip(cx - im_t.width / 2, 0, max(0, W - im_t.width)))
            oy = int(np.clip(cy - im_t.height / 2, 0, max(0, H - im_t.height)))
            base_im.alpha_composite(im_t, (ox, oy))

    dst = out_override or (mdir / "thumb_final.jpg")
    base_im.convert("RGB").save(dst, "JPEG", quality=95, optimize=True)

    if out_override is None:
        th["final_url"] = f"/media/mesa_edicion/{mid}/thumb_final.jpg?t={int(time.time() * 1000)}"
        item["thumbnail"] = th
        mp_json.write_text(json.dumps(item, indent=2, ensure_ascii=False))
    return {"final_url": th.get("final_url", ""), "thumbnail": th, "path": str(dst)}



# __STEP5_LYRICS_ENGINE_V1__
def _clean_song_query(s: str) -> str:
    s = str(s or "").strip()
    s = re.sub(r"\s*[\(\[](?:feat\.?|ft\.?|official|video|audio|lyric|remaster|live|version|edit|radio|explicit)[^\)\]]*[\)\]]", "", s, flags=re.I)
    s = re.sub(r"\s*-\s*(?:remaster(?:ed)?|live|radio edit|single version|acoustic).*$", "", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _split_lyric_phrase(text: str, start: float, end: float, max_chars: int = 34, max_words: int = 6) -> list:
    txt = re.sub(r"\s+", " ", str(text or "")).strip()
    if not txt or end <= start + 0.12:
        return []
    words = txt.split(" ")
    if len(txt) <= max_chars and len(words) <= max_words:
        return [{"text": txt, "start": round(start, 2), "end": round(end, 2)}]

    chunks, cur = [], []
    for w in words:
        cand = " ".join(cur + [w])
        if cur and (len(cand) > max_chars or len(cur) >= max_words):
            chunks.append(" ".join(cur))
            cur = [w]
        else:
            cur.append(w)
    if cur:
        chunks.append(" ".join(cur))

    total_chars = sum(max(1, len(c)) for c in chunks)
    dur = end - start
    out, acc = [], start
    for i, ch in enumerate(chunks):
        frac = max(1, len(ch)) / float(total_chars)
        seg_end = end if i == len(chunks) - 1 else min(end, acc + dur * frac)
        if seg_end > acc + 0.15:
            out.append({"text": ch, "start": round(acc, 2), "end": round(seg_end, 2)})
        acc = seg_end
    return out


def _parse_lrc_to_lyrics(lrc_text: str, music_start: float, total_dur: float) -> list:
    if not lrc_text:
        return []
    ts_pat = re.compile(r"\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\]")
    raw_lines = []
    for line in lrc_text.splitlines():
        matches = list(ts_pat.finditer(line))
        if not matches:
            continue
        lyric_txt = ts_pat.sub("", line).strip()
        if not lyric_txt or re.fullmatch(r"[\W_♪♫•·\-]+", lyric_txt):
            continue
        for m in matches:
            mins = int(m.group(1))
            secs = int(m.group(2))
            frac_s = m.group(3) or "0"
            ms = int(frac_s.ljust(3, "0")[:3])
            t_sec = mins * 60.0 + secs + (ms / 1000.0)
            raw_lines.append((t_sec, lyric_txt))

    if not raw_lines:
        return []
    raw_lines.sort(key=lambda x: x[0])

    win_start = max(0.0, float(music_start or 0.0))
    win_end = win_start + max(1.0, float(total_dur or 15.0))
    phrases = []
    for i, (t0, txt) in enumerate(raw_lines):
        nxt_t = raw_lines[i + 1][0] if i + 1 < len(raw_lines) else (t0 + 3.5)
        t1 = min(nxt_t, t0 + 5.0)
        if t1 <= t0 + 0.2:
            t1 = t0 + 1.8
        if t1 <= win_start + 0.08 or t0 >= win_end - 0.08:
            continue
        rel_s = max(0.0, t0 - win_start)
        rel_e = min(total_dur, t1 - win_start)
        if rel_e - rel_s < 0.2:
            continue
        phrases.extend(_split_lyric_phrase(txt, rel_s, rel_e))
    return phrases


# __STEP72B_LYRICS_ENGINE_OVERHAUL_V2__
_LYRIC_COMMON_WORDS = {
    "de", "la", "que", "el", "en", "y", "a", "los", "se", "del", "las", "por", "un",
    "para", "con", "no", "una", "su", "al", "lo", "como", "mas", "más", "pero", "sus",
    "me", "te", "mi", "tu", "tú", "si", "sí", "ya", "yo", "es", "son", "todo", "toda",
    "este", "esta", "eso", "esa", "muy", "sin", "sobre", "cuando", "donde", "porque",
    "quiero", "eres", "voy", "fue", "soy", "ti", "ni", "nos", "mis", "tus", "vez",
    "amor", "vida", "noche", "dia", "día", "nada", "solo", "sólo", "bien", "mal",
    "aqui", "aquí", "asi", "así", "tan", "ver", "ser", "hay", "dos", "uno", "tres",
    "hasta", "desde", "entre", "aunque", "nunca", "siempre", "ahora", "tiempo",
    "the", "you", "to", "and", "of", "in", "is", "it", "my", "we", "on", "for", "that",
    "be", "with", "all", "not", "are", "this", "but", "have", "your", "from", "was",
    "just", "so", "like", "know", "love", "don", "dont", "cant", "wanna", "gonna",
    "one", "out", "up", "down", "now", "when", "what", "can", "will", "get", "go",
    "got", "im", "ive", "youre", "they", "them", "she", "he", "her", "his", "our",
    "time", "night", "day", "way", "never", "back", "feel", "baby", "yeah", "oh",
    "eu", "nao", "não", "pra", "com", "uma", "voce", "você", "meu", "minha", "mais",
    "je", "le", "les", "des", "est", "pas", "une", "dans", "pour", "qui", "mon", "toi",
}

_WHISPER_NOISE_RE = re.compile(
    r"(?:whisper_|ggml_|ggml-|metal|blas|main:|system_info:|init:|load_backend:|"
    r"compute_forward|sched_|device|vram|model_load|n_threads|sampling|beam_size|"
    r"compiled\s+['\"]?fa_|embedded metal library|/opt/homebrew/|/usr/local/|"
    r"libggml|\b\d+\.\d+\s*sec\b|\[\d+:\d+:\d+)",
    re.I,
)

def _is_whisper_noise_line(line: str) -> bool:
    s = (line or "").strip()
    if not s or len(s) < 2:
        return True
    if _WHISPER_NOISE_RE.search(s):
        return True
    if re.fullmatch(r"[\W_0-9.:-]+", s):
        return True
    return False

def _norm_ascii(s: str) -> str:
    import unicodedata as _ud
    return _ud.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii").lower().strip()

def _is_gibberish_lyrics(text: str) -> bool:
    if not text or len(text.strip()) < 20:
        return True
    low = text.lower()
    if any(bad in low for bad in (
        "access denied", "edgesuite.net", "enable javascript", "cloudflare",
        "captcha", "403 forbidden", "404 not found", "not for commercial use",
        "just a moment...", "verify you are human",
    )):
        return True
    words = re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ']+", low)
    if len(words) < 6:
        return True
    hits = sum(
        1 for w in words
        if w.strip("'") in _LYRIC_COMMON_WORDS or _norm_ascii(w.strip("'")) in _LYRIC_COMMON_WORDS
    )
    if len(words) >= 10 and (hits / max(1, len(words))) < 0.10:
        return True
    return False

def _fetch_lrclib_best(title: str, artist: str, duration_sec: float = 0.0) -> tuple:
    import requests as _req
    q_title = _clean_song_query(title)
    q_artist = _clean_song_query(artist)
    if not q_title:
        return "", ""
    hdrs = {"User-Agent": "ContentApp/1.5 (macOS desktop editor)"}

    art_variants = []
    if q_artist:
        art_variants.append(q_artist)
        for v in (re.sub(r"[._-]+", " ", q_artist).strip(), re.sub(r"[._-]+", "", q_artist).strip(), _norm_ascii(q_artist)):
            if v and v not in art_variants:
                art_variants.append(v)

    for av in (art_variants or [""]):
        try:
            params = {"track_name": q_title}
            if av:
                params["artist_name"] = av
            r = _req.get("https://lrclib.net/api/get", params=params, headers=hdrs, timeout=7)
            if r.status_code == 200:
                d = r.json()
                if isinstance(d, dict):
                    sy = (d.get("syncedLyrics") or "").strip()
                    pl = (d.get("plainLyrics") or "").strip()
                    if sy and not _is_gibberish_lyrics(sy):
                        return sy, pl
                    if pl and not _is_gibberish_lyrics(pl):
                        return "", pl
        except Exception:
            pass

    t_toks = {w for w in re.findall(r"[a-z0-9]+", _norm_ascii(q_title)) if len(w) >= 2}
    a_flat = re.sub(r"[^a-z0-9]+", "", _norm_ascii(q_artist))
    a_toks = {w for w in re.findall(r"[a-z0-9]+", _norm_ascii(q_artist)) if len(w) >= 2}
    queries = [f"{q_title} {av}" for av in art_variants[:2]] + [q_title]

    best_synced, best_plain, best_score = "", "", -1.0
    for q in queries:
        try:
            r = _req.get("https://lrclib.net/api/search", params={"q": q}, headers=hdrs, timeout=7)
            if r.status_code != 200:
                continue
            arr = r.json()
            if not isinstance(arr, list):
                continue
            for item in arr:
                if not isinstance(item, dict):
                    continue
                tn = _norm_ascii(str(item.get("trackName") or ""))
                an = _norm_ascii(str(item.get("artistName") or ""))
                item_t_toks = {w for w in re.findall(r"[a-z0-9]+", tn) if len(w) >= 2}
                t_ov = len(int(round(float(t_toks))) & int(round(float(item_t_toks)))) / max(1, len(t_toks))
                if t_ov < 0.65:
                    continue
                an_flat = re.sub(r"[^a-z0-9]+", "", an)
                a_match = (not a_flat) or (a_flat in an_flat) or (an_flat in a_flat) or bool(int(round(float(a_toks))) & int(round(float(set(re.findall(r"[a-z0-9]+", an))))))
                if q_artist and not a_match:
                    continue
                sy = (item.get("syncedLyrics") or "").strip()
                pl = (item.get("plainLyrics") or "").strip()
                if sy and _is_gibberish_lyrics(sy):
                    sy = ""
                if pl and _is_gibberish_lyrics(pl):
                    pl = ""
                if not sy and not pl:
                    continue
                sc = t_ov * 10.0 + (5.0 if sy else 1.0)
                if duration_sec and duration_sec > 20 and item.get("duration"):
                    sc -= min(4.0, abs(float(item["duration"]) - float(duration_sec)) / 15.0)
                if sc > best_score:
                    best_score, best_synced, best_plain = sc, sy, pl
            if best_synced:
                break
        except Exception:
            pass
    return best_synced, best_plain

def _fetch_lrclib_synced(title: str, artist: str, duration_sec: float = 0.0) -> str:
    sy, _ = _fetch_lrclib_best(title, artist, duration_sec)
    return sy

# __STEP76_PURE_HTTP_LYRICS_NO_BROWSER_V1__
def _extract_letras_jina_md(md: str, artist: str = "") -> str:
    if not md or "Access Denied" in md:
        return ""
    lines_md = md.splitlines()
    start_i = 0
    for i, ln in enumerate(lines_md):
        if ln.startswith("# "):
            start_i = i + 1
            break
    stop_pat = re.compile(
        r"^(?:Compuesta por:|¿Sabes quién compuso|Más escuchadas de|Vistas|Escuchar en|Traducir al|"
        r"Agregar a la playlist|Playlists relacionadas|Enviar traducción|Los más escuchados|©\s*\d{4}|"
        r"Composição:|Compartilhar|Ouvir na)",
        re.I,
    )
    skip_pat = re.compile(
        r"^(?:!\[|\[.*\]\(https?://|URL Source:|Title:|Markdown Content:|Published Time:|Escuchar|Letra|"
        r"Traducción|Significado|Imprimir|Corregir|Compartir|Enviar|Escucha esta canción|Descarga la app|Ver todos)",
        re.I,
    )
    a_norm = _norm_ascii(artist)
    out = []
    for ln in lines_md[start_i:]:
        s = ln.strip()
        if not s:
            continue
        if stop_pat.search(s):
            if len(out) >= 4:
                break
            continue
        if s.startswith(("#", "*", "-", ">", "|", "[")) or "http://" in s or "https://" in s:
            continue
        if skip_pat.search(s):
            continue
        if not out and a_norm and _norm_ascii(s) == a_norm:
            continue
        out.append(s)
    return "\n".join(out).strip()

def _fetch_letras_com_lyrics(title: str, artist: str, deadline: float = 0.0) -> str:
    import json as _json
    import urllib.parse as _up
    import requests as _req

    q_title = _clean_song_query(title)
    q_artist = _clean_song_query(artist)
    if not q_title:
        return ""
    if not deadline:
        deadline = time.monotonic() + 14.0

    def _rem(cap: float) -> float:
        return max(1.5, min(cap, deadline - time.monotonic()))

    def _tokens(s: str) -> set:
        return {w for w in re.findall(r"[a-z0-9]+", _norm_ascii(s)) if len(w) >= 2}

    def _slug(s: str, keep_dash: bool = True) -> str:
        return re.sub(r"[^a-z0-9]+", "-" if keep_dash else "", _norm_ascii(s)).strip("-")

    t_toks = _tokens(q_title)
    a_flat = re.sub(r"[^a-z0-9]+", "", _norm_ascii(q_artist))
    a_toks = _tokens(q_artist)
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
    }

    cand_urls = []
    def _add_url(u: str):
        u = (u or "").split("#")[0].split("?")[0].strip()
        if not u.endswith("/"):
            u += "/"
        if re.match(r"^https?://(?:www\.)?letras\.(?:com|mus\.br)/[a-z0-9-]+/[a-z0-9-]+/$", u, re.I):
            u = u.replace("http://", "https://")
            u = re.sub(r"://letras\.", "://www.letras.", u)
            if u not in cand_urls:
                cand_urls.append(u)

    def _url_matches(u: str) -> bool:
        parts = [p for p in u.split("/") if p]
        if len(parts) < 4:
            return False
        art_p, song_p = parts[-2].lower(), parts[-1].lower()
        stoks = _tokens(song_p.replace("-", " "))
        t_ov = len(int(round(float(t_toks))) & int(round(float(stoks)))) / max(1, len(t_toks))
        a_ok = (not a_flat) or (a_flat in art_p.replace("-", "")) or (art_p.replace("-", "") in a_flat) or bool(int(round(float(a_toks))) & int(round(float(_tokens(art_p)))))
        return (t_ov >= 0.6 and a_ok) or (t_ov >= 0.85)

    # 1) Solr de Letras.com (rápido, sin navegador)
    artist_dns_list = []
    solr_qs = ([f"{q_title} {a_flat}", a_flat] if a_flat else []) + [q_title]
    for sq in solr_qs:
        if time.monotonic() >= deadline - 2.0:
            break
        try:
            r = _req.get("https://solr.sscdn.co/cc/c2/", params={"q": sq}, headers=hdrs, timeout=_rem(4.0))
            if r.status_code == 200 and r.text:
                m_js = re.search(r"\{[\s\S]*\}", r.text)
                if m_js:
                    docs = ((_json.loads(m_js.group(0)).get("response") or {}).get("docs") or [])
                    for doc in docs:
                        if not isinstance(doc, dict):
                            continue
                        dns = str(doc.get("dns") or "").strip("/")
                        u = str(doc.get("url") or "").strip("/")
                        if dns and a_flat and (a_flat in dns.replace("-", "") or dns.replace("-", "") in a_flat):
                            if dns not in artist_dns_list:
                                artist_dns_list.append(dns)
                        if dns and u:
                            full_u = f"https://www.letras.com/{dns}/{u}/"
                            if _url_matches(full_u):
                                _add_url(full_u)
            if cand_urls:
                break
        except Exception:
            pass

    # 2) Página del artista vía r.jina.ai (100% HTTP interno, sin abrir navegador)
    if not cand_urls and (artist_dns_list or a_flat) and time.monotonic() < deadline - 3.0:
        a_main = q_artist.split(",")[0].split("&")[0].strip() if q_artist else ""
        dns_cands = [d for d in dict.fromkeys([*artist_dns_list, _slug(a_main, False), _slug(a_main, True)]) if d]
        for dns in dns_cands[:1]:
            art_url = f"https://www.letras.com/{dns}/"
            try:
                rj = _req.get(f"https://r.jina.ai/{art_url}", headers={"User-Agent": hdrs["User-Agent"], "X-Return-Format": "markdown"}, timeout=_rem(7.0))
                if rj.status_code == 200 and rj.text:
                    for slug_hit in re.findall(rf"/{re.escape(dns)}/([a-z0-9-]+)/", rj.text, re.I):
                        if slug_hit in ("mais-acessadas", "discografia", "fotos", "videos", "playlists", "biografia"):
                            continue
                        full_u = f"https://www.letras.com/{dns}/{slug_hit}/"
                        if _url_matches(full_u):
                            _add_url(full_u)
            except Exception:
                pass

    # 3) Respaldo buscador DuckDuckGo site:letras.com
    if not cand_urls and time.monotonic() < deadline - 3.0:
        try:
            sq = f"site:letras.com {q_title} {q_artist}".strip()
            rd = _req.get("https://html.duckduckgo.com/html/", params={"q": sq}, headers=hdrs, timeout=_rem(5.0))
            if rd.status_code == 200 and rd.text:
                raw_txt = _up.unquote(rd.text)
                for m_u in re.findall(r"https?://(?:www\.)?letras\.(?:com|mus\.br)/[a-z0-9-]+/[a-z0-9-]+/?", raw_txt, re.I):
                    if _url_matches(m_u):
                        _add_url(m_u)
        except Exception:
            pass

    # 4) Slug directo como último candidato
    if not cand_urls and q_artist:
        a_main = q_artist.split(",")[0].split("&")[0].strip()
        t_slug = _slug(q_title, True)
        for a_slug in dict.fromkeys([*artist_dns_list, _slug(a_main, False), _slug(a_main, True)]):
            if a_slug and t_slug:
                _add_url(f"https://www.letras.com/{a_slug}/{t_slug}/")

    # Descargar letra 100% por HTTP vía r.jina.ai (máx 2 intentos dentro del tiempo límite)
    for url in cand_urls[:2]:
        if time.monotonic() >= deadline - 1.0:
            break
        try:
            rj = _req.get(
                f"https://r.jina.ai/{url}",
                headers={"User-Agent": hdrs["User-Agent"], "X-Return-Format": "markdown"},
                timeout=_rem(8.5),
            )
            if rj.status_code == 200 and rj.text:
                lyr = _extract_letras_jina_md(rj.text, q_artist)
                if lyr and len(lyr.splitlines()) >= 4 and not _is_gibberish_lyrics(lyr):
                    return lyr
        except Exception:
            pass
    return ""

def _fetch_genius_plain_lyrics(title: str, artist: str, deadline: float = 0.0) -> str:
    import html as _html
    import requests as _req
    q_title = _clean_song_query(title)
    q_artist = _clean_song_query(artist)
    if not q_title:
        return ""
    if not deadline:
        deadline = time.monotonic() + 8.0
    rem = max(1.5, min(6.0, deadline - time.monotonic()))
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "es-MX,es;q=0.9,en;q=0.8",
    }
    try:
        r = _req.get("https://genius.com/api/search/song", params={"q": f"{q_title} {q_artist}".strip(), "per_page": 2}, headers=hdrs, timeout=rem)
        if r.status_code != 200:
            return ""
        hits = []
        for sec in ((r.json().get("response") or {}).get("sections") or []):
            hits.extend(sec.get("hits") or [])
        for h in hits[:2]:
            if time.monotonic() >= deadline - 1.0:
                break
            url = ((h.get("result") or {}).get("url") or "").strip()
            if not url.startswith("http"):
                continue
            full_lyr = ""
            rp = _req.get(url, headers=hdrs, timeout=max(1.5, min(5.5, deadline - time.monotonic())))
            if rp.status_code == 200:
                blocks = re.findall(r'<div[^>]+data-lyrics-container="true"[^>]*>([\s\S]*?)</div>', rp.text or "")
                if blocks:
                    parts = []
                    for b in blocks:
                        t = re.sub(r"<br\s*/?>", "\n", b, flags=re.I)
                        t = re.sub(r"<[^>]+>", "", t)
                        parts.append(_html.unescape(t).strip())
                    full_lyr = "\n".join(p for p in parts if p).strip()
            if not full_lyr and time.monotonic() < deadline - 2.0:
                rj = _req.get(f"https://r.jina.ai/{url}", headers={"User-Agent": hdrs["User-Agent"], "X-Return-Format": "markdown"}, timeout=max(1.5, min(7.0, deadline - time.monotonic())))
                if rj.status_code == 200 and rj.text:
                    full_lyr = _extract_letras_jina_md(rj.text, q_artist)
            if len(full_lyr) > 30 and not _is_gibberish_lyrics(full_lyr):
                return full_lyr
    except Exception:
        pass
    return ""

def _fetch_online_plain_lyrics(title: str, artist: str, duration_sec: float = 0.0, skip_lrclib: bool = False) -> tuple:
    import urllib.parse as _up
    import requests as _req
    q_title = _clean_song_query(title)
    q_artist = _clean_song_query(artist)
    if not q_title:
        return "", ""
    hdrs = {"User-Agent": "ContentApp/1.5 (macOS desktop editor)"}
    deadline = time.monotonic() + 18.0

    if not skip_lrclib:
        _, lrc_plain = _fetch_lrclib_best(title, artist, duration_sec)
        if lrc_plain and not _is_gibberish_lyrics(lrc_plain):
            return lrc_plain, "LRCLIB"

    if time.monotonic() < deadline - 2.0:
        lc_lyr = _fetch_letras_com_lyrics(title, artist, deadline=min(deadline, time.monotonic() + 12.0))
        if lc_lyr and not _is_gibberish_lyrics(lc_lyr):
            return lc_lyr, "Letras.com"

    if time.monotonic() < deadline - 2.0:
        try:
            u = f"https://lyrist.vercel.app/api/{_up.quote(q_title)}/{_up.quote(q_artist)}" if q_artist else f"https://lyrist.vercel.app/api/{_up.quote(q_title)}"
            r = _req.get(u, headers=hdrs, timeout=max(1.5, min(5.0, deadline - time.monotonic())))
            if r.status_code == 200:
                lyr = str((r.json() or {}).get("lyrics") or "").strip()
                if lyr and len(lyr) > 30 and not _is_gibberish_lyrics(lyr):
                    return lyr, "Lyrist"
        except Exception:
            pass

    if q_artist and time.monotonic() < deadline - 2.0:
        try:
            u = f"https://api.lyrics.ovh/v1/{_up.quote(q_artist)}/{_up.quote(q_title)}"
            r = _req.get(u, headers=hdrs, timeout=max(1.5, min(5.0, deadline - time.monotonic())))
            if r.status_code == 200:
                lyr = str((r.json() or {}).get("lyrics") or "").strip()
                if lyr and len(lyr) > 30 and not _is_gibberish_lyrics(lyr):
                    return lyr, "Lyrics.ovh"
        except Exception:
            pass

    if time.monotonic() < deadline - 2.0:
        g_lyr = _fetch_genius_plain_lyrics(title, artist, deadline=deadline)
        if g_lyr and not _is_gibberish_lyrics(g_lyr):
            return g_lyr, "Genius"

    return "", ""


# __STEP73_WORD_FORCED_ALIGNMENT_V1__
# __STEP76_DIRECT_AUDIO_FAST_WHISPER_V1__
def _whisper_raw_segments_for_window(music: dict, music_start: float, total_dur: float, mdir: Path) -> list:
    import subprocess as _sub
    import requests as _req
    wbin = find_whisper()
    if not (wbin and MODEL_PATH.exists()):
        return []

    tmp_dir = mdir / "tmp_lyrics"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    w_deadline = time.monotonic() + 30.0
    try:
        src_audio = None
        for cand_key in ("local_path", "path", "file"):
            cv = str(music.get(cand_key) or "").strip()
            if cv and Path(cv).exists() and Path(cv).is_file():
                src_audio = Path(cv)
                break

        title = str(music.get("title") or "").strip()
        artist = str(music.get("artist") or "").strip()
        prev = str(music.get("preview_url") or "").strip()
        tdur = float(music.get("duration_sec") or 0.0)

        # Leer/cachear el MP3 directo desde spotify_engine en proceso (cero auto-llamada HTTP a localhost:8000)
        if not src_audio and title:
            try:
                from spotify_engine import get_or_cache_song_mp3
                mp3_p = get_or_cache_song_mp3(title, artist, preview_url=prev, duration_sec=tdur)
                if mp3_p and Path(mp3_p).exists() and Path(mp3_p).is_file():
                    src_audio = Path(mp3_p)
            except Exception:
                pass

        # Solo si no hubo MP3 local, intentar preview_url externo real (nunca 127.0.0.1:8000)
        if not src_audio:
            for k in ("preview_url", "full_audio_url"):
                u = str(music.get(k) or "").strip()
                if not u.startswith("http") or "127.0.0.1" in u or "localhost" in u:
                    continue
                try:
                    r = _req.get(u, timeout=12)
                    if r.status_code == 200 and len(r.content) > 4000:
                        dl_p = tmp_dir / "track_src.audio"
                        dl_p.write_bytes(r.content)
                        src_audio = dl_p
                        break
                except Exception:
                    continue

        if not src_audio or not src_audio.exists():
            return []

        src_dur = get_dur(src_audio)
        st = max(0.0, float(music_start or 0.0))
        du = max(2.0, min(90.0, float(total_dur or 15.0)))
        if src_dur > 1.0 and st >= src_dur - 0.5:
            st = 0.0
        if src_dur > 1.0 and st + du > src_dur:
            du = max(1.5, src_dur - st)

        has_ojf = False
        extra_flags = []
        try:
            rh = _sub.run([wbin, "--help"], capture_output=True, text=True, timeout=5)
            htxt = (rh.stdout or "") + " " + (rh.stderr or "")
            if "-mc" in htxt or "--max-context" in htxt:
                extra_flags += ["-mc", "32"]
            if "-nth" in htxt or "--no-speech-thold" in htxt:
                extra_flags += ["-nth", "0.95"]
            if "-sow" in htxt or "--split-on-word" in htxt:
                extra_flags += ["-sow"]
            if "-ojf" in htxt or "--output-json-full" in htxt:
                has_ojf = True
        except Exception:
            pass

        bad_pat = re.compile(
            r"^[\(\[\*♪♫].*[\)\]\*♪♫]$|subt[ií]tulos|amara\.org|gracias por ver|^m[uú]sica$",
            re.I,
        )

        def _clean_stutter(text: str) -> str:
            t = re.sub(r"\b(\w+(?:\s+\w+){0,2})(?:\s+\1\b)+", r"\1", text, flags=re.I)
            return re.sub(r"\s{2,}", " ", t).strip()

        def _parse_ojf_words(json_path: Path, offset_s: float) -> list:
            if not json_path.exists():
                return []
            try:
                data = json.loads(json_path.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                return []
            segs_out = []
            for item in (data.get("transcription") or []):
                raw_t = _clean_stutter(str(item.get("text") or "").strip())
                if not raw_t or bad_pat.search(raw_t) or _is_whisper_noise_line(raw_t):
                    continue
                offs = item.get("offsets") or {}
                s0 = max(0.0, min(du, offset_s + float(offs.get("from") or 0) / 1000.0))
                s1 = max(s0 + 0.20, min(du, offset_s + float(offs.get("to") or 0) / 1000.0))
                words = []
                cur_w, cur_s, cur_e = "", None, None
                for tok in (item.get("tokens") or []):
                    tt = str(tok.get("text") or "")
                    if not tt or (tt.startswith("[") and tt.endswith("]")):
                        continue
                    toffs = tok.get("offsets") or {}
                    ts0 = max(0.0, min(du, offset_s + float(toffs.get("from") or 0) / 1000.0))
                    ts1 = max(ts0 + 0.04, min(du, offset_s + float(toffs.get("to") or 0) / 1000.0))
                    if tt.startswith(" ") or not cur_w:
                        if cur_w.strip():
                            cw_clean = re.sub(r"^[^\wáéíóúüñÁÉÍÓÚÜÑ]+|[^\wáéíóúüñÁÉÍÓÚÜÑ]+$", "", cur_w.strip())
                            if cw_clean:
                                words.append({"w": cw_clean, "start": round(cur_s, 3), "end": round(max(cur_s + 0.06, cur_e), 3)})
                        cur_w = tt.lstrip()
                        cur_s, cur_e = ts0, ts1
                    else:
                        cur_w += tt
                        cur_e = max(cur_e or ts1, ts1)
                if cur_w.strip():
                    cw_clean = re.sub(r"^[^\wáéíóúüñÁÉÍÓÚÜÑ]+|[^\wáéíóúüñÁÉÍÓÚÜÑ]+$", "", cur_w.strip())
                    if cw_clean:
                        words.append({"w": cw_clean, "start": round(cur_s, 3), "end": round(max(cur_s + 0.06, cur_e), 3)})
                if not words:
                    wlist = [w for w in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9']+", raw_t) if w]
                    if wlist:
                        step = (s1 - s0) / len(wlist)
                        words = [{"w": w, "start": round(s0 + i * step, 3), "end": round(s0 + (i + 1) * step, 3)} for i, w in enumerate(wlist)]
                segs_out.append({"start": round(s0, 3), "end": round(s1, 3), "text": raw_t, "words": words})
            return segs_out

        def _run_slice(offset_s: float, slice_du: float, tag: str) -> list:
            rem_t = w_deadline - time.monotonic()
            if rem_t < 3.0:
                return []
            wav_p = tmp_dir / f"lyr_{tag}.wav"
            try:
                _sub.run([
                    "ffmpeg", "-y", "-ss", f"{st + offset_s:.2f}", "-t", f"{slice_du:.2f}", "-i", str(src_audio),
                    "-af", "highpass=f=100,lowpass=f=7000,loudnorm=I=-16:TP=-1.5:LRA=11",
                    "-ar", "16000", "-ac", "1", str(wav_p)
                ], capture_output=True, text=True, timeout=min(12.0, rem_t))
            except Exception:
                return []
            if not (wav_p.exists() and wav_p.stat().st_size > 1000):
                return []
            out_pref = tmp_dir / f"wout_{tag}"
            cmd = [wbin, "-m", str(MODEL_PATH), "-l", "auto", *extra_flags]
            if has_ojf:
                cmd += ["-ojf", "-of", str(out_pref)]
            cmd += ["-f", str(wav_p)]
            try:
                rw = _sub.run(cmd, capture_output=True, text=True, timeout=max(5.0, min(22.0, w_deadline - time.monotonic())))
            except Exception:
                return []
            if has_ojf:
                parsed = _parse_ojf_words(Path(str(out_pref) + ".json"), offset_s)
                if parsed:
                    return parsed
            segs = parse_whisper_segments(rw.stdout or "")
            out = []
            for sg in segs:
                t = _clean_stutter(str(sg.get("text") or "").strip())
                if not t or bad_pat.search(t) or _is_whisper_noise_line(t):
                    continue
                s0 = max(0.0, min(du, offset_s + max(0.0, float(sg.get("start") or 0.0))))
                s1 = max(s0 + 0.25, min(du, offset_s + max(0.25, float(sg.get("end") or (float(sg.get("start") or 0.0) + 2.0)))))
                wlist = [w for w in re.findall(r"[a-zA-ZáéíóúüñÁÉÍÓÚÜÑ0-9']+", t) if w]
                step = (s1 - s0) / max(1, len(wlist))
                words = [{"w": w, "start": round(s0 + i * step, 3), "end": round(s0 + (i + 1) * step, 3)} for i, w in enumerate(wlist)]
                out.append({"start": round(s0, 3), "end": round(s1, 3), "text": t, "words": words})
            return out

        all_segs = _run_slice(0.0, du, "full")
        last_end = max((float(x["end"]) for x in all_segs), default=0.0)
        if du >= 10.0 and last_end < du - 3.5 and (w_deadline - time.monotonic()) > 6.0:
            cur = max(0.0, last_end - 0.4)
            idx = 0
            while cur < du - 1.0 and idx < 2 and (w_deadline - time.monotonic()) > 5.0:
                win = min(12.0, du - cur)
                for sg in _run_slice(cur, win, f"w{idx:02d}"):
                    if not any(abs(sg["start"] - ex["start"]) <= 1.8 and _norm_ascii(sg["text"]) == _norm_ascii(ex["text"]) for ex in all_segs):
                        all_segs.append(sg)
                cur += 10.5
                idx += 1
            all_segs.sort(key=lambda x: (x["start"], x["end"]))
        return all_segs
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _align_plain_lyrics_to_window(plain_text: str, music_start: float, total_dur: float, track_dur: float = 0.0, whisper_segs: list = None) -> list:
    """Alineación forzada palabra por palabra (DP) de la letra oficial contra los timestamps reales de voz."""
    from difflib import SequenceMatcher
    if not plain_text:
        return []
    raw_lines = []
    for ln in plain_text.splitlines():
        s = re.sub(r"\[[^\]]*\]", "", ln).strip()
        if not s or len(s) < 2 or re.fullmatch(r"[\W_♪♫•·\-]+", s):
            continue
        if re.match(r"^paroles de la chanson", s, re.I):
            continue
        raw_lines.append(s)
    if not raw_lines:
        return []

    st = max(0.0, float(music_start or 0.0))
    du = max(2.0, min(180.0, float(total_dur or 15.0)))
    n = len(raw_lines)
    est_track = float(track_dur or 0.0)
    if est_track < 30.0:
        est_track = max(120.0, n * 3.2)

    # Extraer secuencia plana de palabras con timestamp real desde whisper_segs
    w_timed = []
    for sg in (whisper_segs or []):
        if isinstance(sg.get("words"), list) and sg["words"]:
            for wd in sg["words"]:
                nw = _norm_ascii(str(wd.get("w") or ""))
                nw = re.sub(r"[^a-z0-9]+", "", nw)
                if nw:
                    w_timed.append((float(wd["start"]), float(wd["end"]), nw))
        else:
            txt = str(sg.get("text") or "").strip()
            wl = [re.sub(r"[^a-z0-9]+", "", _norm_ascii(w)) for w in txt.split()]
            wl = [w for w in wl if w]
            if wl:
                s0, s1 = float(sg.get("start") or 0.0), float(sg.get("end") or 0.5)
                step = max(0.08, (s1 - s0) / len(wl))
                for idx_w, nw in enumerate(wl):
                    w_timed.append((s0 + idx_w * step, s0 + (idx_w + 1) * step, nw))
    w_timed.sort(key=lambda x: x[0])

    if len(w_timed) >= 3:
        w_words_only = [x[2] for x in w_timed]
        w_str = " ".join(w_words_only)
        w_set = set(w_words_only)
        n_w = len(w_words_only)

        line_words = []
        for ln in raw_lines:
            lw = [re.sub(r"[^a-z0-9]+", "", _norm_ascii(w)) for w in ln.split()]
            line_words.append([w for w in lw if w])

        # Paso A: encontrar la ventana exacta de líneas oficiales cantadas en el audio
        exp_pos = min(1.0, max(0.0, st / max(30.0, est_track)))
        best_score, best_slice = -1.0, None
        for i in range(n):
            acc_words = []
            for j in range(i, min(n, i + 18)):
                acc_words.extend(line_words[j])
                m_cnt = len(acc_words)
                if m_cnt < max(2, int(n_w * 0.45)):
                    continue
                if m_cnt > max(14, int(n_w * 1.85)):
                    break
                cand_str = " ".join(acc_words)
                sm = SequenceMatcher(None, w_str, cand_str).ratio()
                c_set = set(acc_words)
                jac = len(int(round(float(w_set))) & int(round(float(c_set)))) / max(1, len(w_set | c_set))
                pos_prior = 1.0 - abs((i / max(1, n)) - exp_pos)
                score = sm * 0.62 + jac * 0.32 + pos_prior * 0.06
                if score > best_score:
                    best_score = score
                    best_slice = (i, j + 1)

        if best_slice and best_score >= 0.22:
            sel_lines = raw_lines[best_slice[0]:best_slice[1]]
            # Paso B: Alineación DP palabra-a-palabra entre sel_lines (O) y w_timed (W)
            O = []  # (line_local_idx, raw_token, norm_token)
            for li, ln in enumerate(sel_lines):
                for tok in ln.split():
                    nt = re.sub(r"[^a-z0-9]+", "", _norm_ascii(tok))
                    O.append((li, tok, nt))

            M, N = len(O), len(w_timed)
            if M > 0 and N > 0:
                gap_o = -0.20
                gap_w = -0.15
                dp = [[0.0] * (N + 1) for _ in range(M + 1)]
                bt = [[0] * (N + 1) for _ in range(M + 1)]
                for i in range(1, M + 1):
                    dp[i][0] = dp[i - 1][0] + gap_o
                    bt[i][0] = 1
                for j in range(1, N + 1):
                    dp[0][j] = dp[0][j - 1] + gap_w
                    bt[0][j] = 2

                for i in range(1, M + 1):
                    ow = O[i - 1][2]
                    for j in range(1, N + 1):
                        ww = w_timed[j - 1][2]
                        if not ow:
                            sim = -0.35
                        elif ow == ww:
                            sim = 1.0
                        else:
                            r = SequenceMatcher(None, ow, ww).ratio()
                            sim = r if r >= 0.52 else -0.45
                        v_diag = dp[i - 1][j - 1] + sim
                        v_up = dp[i - 1][j] + gap_o
                        v_left = dp[i][j - 1] + gap_w
                        if v_diag >= v_up and v_diag >= v_left:
                            dp[i][j] = v_diag
                            bt[i][j] = 0
                        elif v_up >= v_left:
                            dp[i][j] = v_up
                            bt[i][j] = 1
                        else:
                            dp[i][j] = v_left
                            bt[i][j] = 2

                anchors = [None] * M
                i, j = M, N
                while i > 0 and j > 0:
                    mv = bt[i][j]
                    if mv == 0:
                        ow, ww = O[i - 1][2], w_timed[j - 1][2]
                        if ow and (ow == ww or SequenceMatcher(None, ow, ww).ratio() >= 0.52):
                            anchors[i - 1] = (w_timed[j - 1][0], w_timed[j - 1][1])
                        i -= 1; j -= 1
                    elif mv == 1:
                        i -= 1
                    else:
                        j -= 1

                # Calcular ritmo real cantado (segundos/palabra) desde anclas
                anchor_idxs = [k for k, v in enumerate(anchors) if v is not None]
                if len(anchor_idxs) >= 2:
                    rates = []
                    for a_k, b_k in zip(anchor_idxs, anchor_idxs[1:]):
                        dt_ab = anchors[b_k][0] - anchors[a_k][0]
                        dw_ab = b_k - a_k
                        if 0.08 * dw_ab <= dt_ab <= 1.1 * dw_ab:
                            rates.append(dt_ab / dw_ab)
                    med_rate = sorted(rates)[len(rates) // 2] if rates else 0.34
                else:
                    med_rate = 0.34
                med_rate = max(0.18, min(0.65, med_rate))

                # Rellenar palabras no ancladas sin cruzar pausas instrumentales grandes
                times = list(anchors)
                if anchor_idxs:
                    first_a = anchor_idxs[0]
                    for k in range(first_a - 1, -1, -1):
                        t1_est = times[k + 1][0]
                        t0_est = max(0.0, t1_est - med_rate)
                        times[k] = (t0_est, max(t0_est + 0.08, t1_est))
                    last_a = anchor_idxs[-1]
                    for k in range(last_a + 1, M):
                        t0_est = times[k - 1][1]
                        t1_est = min(du, t0_est + med_rate)
                        times[k] = (min(du, t0_est), min(du, max(t0_est + 0.08, t1_est)))
                    for a_k, b_k in zip(anchor_idxs, anchor_idxs[1:]):
                        gap_cnt = b_k - a_k - 1
                        if gap_cnt <= 0:
                            continue
                        t_left = times[a_k][1]
                        t_right = times[b_k][0]
                        avail = max(0.05, t_right - t_left)
                        # Si hay pausa instrumental larga entre dos líneas, mantener cada palabra pegada a su línea
                        if avail > gap_cnt * med_rate * 2.4:
                            line_a = O[a_k][0]
                            for off in range(1, gap_cnt + 1):
                                idx_m = a_k + off
                                if O[idx_m][0] == line_a:
                                    s0 = min(t_right, t_left + (off - 1) * med_rate)
                                    times[idx_m] = (s0, min(t_right, s0 + med_rate))
                                else:
                                    rem = gap_cnt - off + 1
                                    s0 = max(t_left, t_right - rem * med_rate)
                                    times[idx_m] = (s0, min(t_right, s0 + med_rate))
                        else:
                            step = avail / gap_cnt
                            for off in range(1, gap_cnt + 1):
                                s0 = t_left + (off - 1) * step
                                times[a_k + off] = (s0, s0 + step)

                    # Reconstruir frases por línea usando tiempos exactos de sus palabras
                    phrases = []
                    by_line = {}
                    for idx_m, (li, raw_tok, _) in enumerate(O):
                        by_line.setdefault(li, []).append((raw_tok, times[idx_m], anchors[idx_m] is not None))

                    line_items = []
                    for li in sorted(by_line.keys()):
                        w_pack = by_line[li]
                        l_start = max(0.0, float(w_pack[0][1][0]))
                        l_end = min(du, float(w_pack[-1][1][1]) + 0.12)
                        if l_start >= du - 0.15 or l_end <= 0.10 or (l_end - l_start) < 0.18:
                            continue
                        line_items.append((w_pack, l_start, l_end))

                    for idx_li, (w_pack, l_start, l_end) in enumerate(line_items):
                        if idx_li + 1 < len(line_items):
                            nxt_s = line_items[idx_li + 1][1]
                            if l_end > nxt_s - 0.04:
                                l_end = max(l_start + 0.20, nxt_s - 0.04)
                        # Dividir líneas largas usando los timestamps reales de cada mitad
                        if len(w_pack) > 6:
                            mid = len(w_pack) // 2
                            p1_txt = " ".join(x[0] for x in w_pack[:mid]).strip()
                            p2_txt = " ".join(x[0] for x in w_pack[mid:]).strip()
                            t_mid = max(l_start + 0.25, min(l_end - 0.25, float(w_pack[mid][1][0])))
                            phrases.append({"text": p1_txt, "start": round(l_start, 2), "end": round(max(l_start + 0.25, t_mid - 0.03), 2)})
                            phrases.append({"text": p2_txt, "start": round(t_mid, 2), "end": round(max(t_mid + 0.25, l_end), 2)})
                        else:
                            full_txt = " ".join(x[0] for x in w_pack).strip()
                            phrases.append({"text": full_txt, "start": round(l_start, 2), "end": round(max(l_start + 0.25, l_end), 2)})
                    if phrases:
                        return phrases

    # Respaldo proporcional si Whisper no detectó suficientes palabras
    i0 = max(0, min(n - 1, int((st / est_track) * n)))
    span_lines = max(2, min(n - i0, int(round((du / est_track) * n)) + 1))
    picked = raw_lines[i0:i0 + span_lines] or raw_lines[:min(n, 6)]
    weights = [max(4, len(ln)) for ln in picked]
    tot_w = sum(weights)
    cur_t = 0.0
    phrases = []
    for ln, wt_val in zip(picked, weights):
        s0 = round(cur_t, 2)
        s1 = round(min(du, cur_t + max(0.35, du * (wt_val / tot_w))), 2)
        cur_t = s1
        phrases.extend(_split_lyric_phrase(ln, s0, s1))
    return phrases


def _whisper_lyrics_from_audio(music: dict, music_start: float, total_dur: float, mdir: Path) -> list:
    segs = _whisper_raw_segments_for_window(music, music_start, total_dur, mdir)
    phrases = []
    for sg in segs:
        t = str(sg.get("text") or "").strip()
        if not t or _is_whisper_noise_line(t):
            continue
        phrases.extend(_split_lyric_phrase(t, float(sg["start"]), float(sg["end"])))
    return phrases

def generate_mesa_lyrics(mid: str, payload: dict = None) -> dict:
    payload = payload or {}
    mdir = MESA_DIR / mid
    mp = mdir / "mesa.json"
    if not mp.exists():
        raise FileNotFoundError("Proyecto no encontrado en Mesa.")
    item = _ensure_text_overlays(json.loads(mp.read_text(encoding="utf-8")))

    music = payload.get("music") or item.get("music") or {}
    if not isinstance(music, dict) or not (music.get("title") or music.get("full_audio_url") or music.get("preview_url")):
        raise ValueError("Primero elige una canción en '🎵 Música, Spotify y Audio'.")

    edl = payload.get("edl") or item.get("edl") or []
    total_dur = float(payload.get("total_dur") or 0.0)
    if total_dur < 1.0 and edl:
        total_dur = sum(max(0.35, float(c.get("duration") or 2.0)) for c in edl)
    if total_dur < 1.0:
        total_dur = 15.0
    total_dur = max(2.0, min(180.0, total_dur))

    music_start = max(0.0, float(music.get("start_sec") or 0.0))
    # __STEP82_LYRICS_SOURCE_ROUTING__
    req_source = str(payload.get('source') or payload.get('provider') or payload.get('mode') or 'auto').strip().lower()
    if req_source not in ('auto', 'spotify', 'web', 'whisper'):
        req_source = 'auto'
    title = str(music.get("title") or "").strip()
    artist = str(music.get("artist") or "").strip()
    track_dur = float(music.get("duration_sec") or 0.0)

    phrases, source, trace = [], "", []
    lrc_plain_cached = ""

    # Motor 1: LRCLIB (una sola consulta devuelve synced + plain)
    if title:
        lrc_synced, lrc_plain_cached = _fetch_lrclib_best(title, artist, track_dur)
        if lrc_synced:
            phrases = _parse_lrc_to_lyrics(lrc_synced, music_start, total_dur)
            if phrases:
                trace.append("1. LRCLIB sincronizado: OK")
                source = "Letra sincronizada oficial (LRCLIB) [1. OK]"
            else:
                trace.append("1. LRCLIB sincronizado: sin letra en este tramo")
        else:
            trace.append("1. LRCLIB sincronizado: no encontrada")
    else:
        trace.append("1. LRCLIB sincronizado: sin título")

    # Motor 2: Letra oficial en línea (100% HTTP interno) + alineación real al audio
    w_segs_cached = None
    if req_source in ('auto', 'spotify'):
        if not phrases and title:
            if lrc_plain_cached and not _is_gibberish_lyrics(lrc_plain_cached):
                plain_lyr, prov_name = lrc_plain_cached, "LRCLIB"
            else:
                plain_lyr, prov_name = _fetch_online_plain_lyrics(title, artist, track_dur, skip_lrclib=True)
            if plain_lyr:
                w_segs_cached = _whisper_raw_segments_for_window(music, music_start, total_dur, mdir)
                phrases = _align_plain_lyrics_to_window(plain_lyr, music_start, total_dur, track_dur, whisper_segs=w_segs_cached)
                if phrases:
                    align_tag = "alineada al audio" if w_segs_cached else "estimación de tramo"
                    trace.append(f"2. En línea ({prov_name}): OK ({align_tag})")
                    source = f"Letra oficial ({prov_name} · {align_tag}) [{' -> '.join(trace)}]"
                else:
                    trace.append(f"2. En línea ({prov_name}): sin frases útiles")
            else:
                trace.append("2. En línea (Letras.com/Lyrist/Lyrics.ovh/Genius): no encontrada")

    # Motor 3: Whisper local únicamente como último recurso
    if req_source in ('auto', 'web'):
        if not phrases:
            if w_segs_cached is None:
                w_segs_cached = _whisper_raw_segments_for_window(music, music_start, total_dur, mdir)
            for sg in (w_segs_cached or []):
                t = str(sg.get("text") or "").strip()
                if t and not _is_whisper_noise_line(t):
                    phrases.extend(_split_lyric_phrase(t, float(sg["start"]), float(sg["end"])))
            if phrases:
                trace.append("3. Whisper local: OK")
                source = f"Whisper local [{' -> '.join(trace)}]"
            else:
                trace.append("3. Whisper local: sin voz detectada")

    if not phrases:
        raise ValueError(f"No se detectó letra cantada en este tramo ({' -> '.join(trace)}). Prueba mover el inicio de la canción en Música.")

    style = str(payload.get("style") or "ig_sans")
    color = str(payload.get("color") or "#FDE047")
    now_ms = int(time.time() * 1000)

    lyric_ovs = []
    for idx, ph in enumerate(phrases):
        lyric_ovs.append({
            "id": f"lyr_{now_ms}_{idx}",
            "text": ph["text"],
            "style": style,
            "color": color,
            "x": 0.5,
            "y": 0.74,
            "size": 88,
            "start": round(float(ph["start"]), 2),
            "end": round(max(float(ph["start"]) + 0.25, float(ph["end"])), 2),
            "fx": "pop",
            "is_lyric": True,
        })

    cur_ovs = payload.get("text_overlays") if isinstance(payload.get("text_overlays"), list) else (item.get("text_overlays") or [])
    base_ovs = [o for o in cur_ovs if not (isinstance(o, dict) and o.get("is_lyric"))]
    item["text_overlays"] = base_ovs + lyric_ovs
    mp.write_text(json.dumps(item, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "ok": True,
        "source": source,
        "trace": trace,
        "count": len(lyric_ovs),
        "lyrics": lyric_ovs,
        "text_overlays": item["text_overlays"],
    }



# __STEP83_EXPORT_QUALITY_AND_FLOAT_GUARD__
def _s83_safe_int(v, default=0):
    try:
        return int(round(float(v)))
    except Exception:
        return int(default)


# __STEP85_AUTO_ORGANIZE_EXPORTS_BY_PROJECT_V1__
def _auto_organize_export_dir(export_root: Path):
    """
    Revisa la carpeta de exportaciones (ej. ContentApp_Exportados).
    Si detecta archivos de más de 1 proyecto distinto en la raíz, agrupa
    automáticamente cada video junto con su thumbnail (y derivados) dentro
    de una subcarpeta con el nombre del proyecto.
    """
    import re as _re
    import shutil as _sh
    from pathlib import Path as _P

    try:
        root = _P(export_root)
        if not root.exists() or not root.is_dir():
            return
        media_exts = {".mp4", ".mov", ".mkv", ".jpg", ".jpeg", ".png", ".webp"}
        files = [f for f in root.iterdir() if f.is_file() and f.suffix.lower() in media_exts and not f.name.startswith(".")]
        if len(files) < 2:
            return

        def _proj_key(name: str) -> str:
            stem = _P(name).stem
            # Quitar sufijos comunes de thumbnail / versión / exportación para agrupar video + portada juntos
            stem = _re.sub(r"(_thumb|_thumbnail|_portada|_cover|_preview|_final|_v\d+|_export|_ig|_tiktok|_yt|_sin_musica|_con_musica)+$", "", stem, flags=_re.I)
            return stem.strip(" _-") or "Proyecto"

        groups = {}
        for f in files:
            k = _proj_key(f.name)
            groups.setdefault(k, []).append(f)

        # Solo empezar a meter en carpetas cuando ya hay más de 1 proyecto/video distinto en la raíz
        # (o si ya existe alguna subcarpeta de proyecto previa)
        has_existing_folders = any(d.is_dir() and not d.name.startswith(".") for d in root.iterdir())
        if len(groups) > 1 or has_existing_folders:
            for k, flist in groups.items():
                target_dir = root / k
                target_dir.mkdir(parents=True, exist_ok=True)
                for f in flist:
                    dst = target_dir / f.name
                    if f.resolve() != dst.resolve():
                        if dst.exists():
                            dst = target_dir / f"{f.stem}_{int(time.time())}{f.suffix}"
                        _sh.move(str(f), str(dst))
    except Exception:
        pass

