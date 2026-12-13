#!/usr/bin/env python3
"""Genera un YouTube Short original de "reto visual: encuentra el diferente".

Uso: python3 make_short.py --episode 1 --out /ruta/salida_dir
Escribe video.mp4 y meta.json (título, descripción) en el directorio de salida.
Todo (imagen y sonido) se genera aquí: sin material de terceros.
"""
import argparse
import json
import math
import os
import random
import subprocess
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
SR = 44100
LEVEL_SECONDS = 8          # cuenta atrás por nivel
REVEAL_SECONDS = 2.2       # solución
INTRO_SECONDS = 1.6        # gancho sobre el nivel 1 (cuenta dentro del nivel 1)
OUTRO_SECONDS = 3.0

HERE = os.path.dirname(os.path.abspath(__file__))


def find_font(names):
    import glob
    for name in names:
        hits = (glob.glob(os.path.join(HERE, "fonts", name))
                + glob.glob(f"/usr/share/fonts/**/{name}", recursive=True))
        if hits:
            return hits[0]
    raise SystemExit(f"Falta la fuente: {names}")


F_GRID = find_font(["DejaVuSans-Bold.ttf"])
F_TITLE = find_font(["Anton-Regular.ttf", "DejaVuSans-Bold.ttf"])
F_BOLD = find_font(["Inter-Black.otf", "Inter-Black.ttf", "DejaVuSans-Bold.ttf"])
F_EMOJI = find_font(["NotoColorEmoji.ttf"])

LETTER_PAIRS = [("O", "Q"), ("E", "F"), ("P", "R"), ("C", "G"), ("V", "Y"), ("M", "N"),
                ("U", "V"), ("K", "X"), ("T", "Y"), ("H", "N"), ("b", "d"), ("p", "q"),
                ("n", "h"), ("u", "v"), ("W", "VV")]
NUMBER_PAIRS = [("8", "3"), ("6", "9"), ("5", "S"), ("0", "O"), ("1", "7"), ("8", "B"),
                ("2", "Z"), ("4", "A"), ("86", "68"), ("88", "83"), ("16", "19"), ("71", "17")]
EMOJI_PAIRS = [("😀", "😃"), ("🙂", "🙃"), ("😐", "😑"), ("😁", "😆"), ("🌕", "🌝"),
               ("🕐", "🕑"), ("😺", "😸"), ("😴", "😪"), ("😗", "😙"), ("🙈", "🙊"),
               ("😄", "😆"), ("😚", "😙"), ("😮", "😯"), ("🕒", "🕓"), ("😶", "😐")]

PALETTES = [  # (fondo arriba, fondo abajo, acento, color de casillas)
    ((18, 10, 48), (88, 20, 120), (255, 214, 0), (255, 255, 255)),
    ((5, 30, 45), (0, 110, 130), (255, 90, 95), (255, 255, 255)),
    ((40, 8, 18), (140, 25, 60), (0, 230, 255), (255, 255, 255)),
    ((10, 25, 10), (30, 110, 60), (255, 200, 40), (255, 255, 255)),
    ((20, 20, 30), (60, 60, 90), (120, 255, 120), (255, 255, 255)),
]

HOOKS = ["¿LLEGAS AL NIVEL 3?", "SOLO TIENES 8 SEGUNDOS", "NO PARPADEES",
         "¿TU VISTA AGUANTA 3 NIVELES?", "PONTE A PRUEBA"]
TITLES = ["¿Encuentras el diferente en 8 segundos? 👀 Reto visual #{n}",
          "Solo los más rápidos lo encuentran 👀 Reto visual #{n}",
          "¿Llegas al nivel 3? 🧠 Reto visual #{n}",
          "Pon a prueba tu vista 👀 Encuentra el intruso #{n}",
          "¿Lo encuentras antes de que acabe el tiempo? ⏱️ Reto #{n}"]


# ---------------------------------------------------------------- utilidades de dibujo
def font(path, size):
    return ImageFont.truetype(path, size)


def gradient_bg(top, bottom):
    t = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    top = np.array(top, np.float32)
    bottom = np.array(bottom, np.float32)
    col = (top * (1 - t) + bottom * t)                    # H x 3
    img = np.repeat(col[:, None, :], W, axis=1)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xx - W / 2) / W) ** 2 + ((yy - H / 2) / H) ** 2)
    vign = np.clip(1.15 - d * 0.9, 0.55, 1.0)[..., None]
    return np.clip(img * vign, 0, 255).astype(np.uint8)


def text_center(draw, cx, cy, txt, fnt, fill, stroke=0, stroke_fill=(0, 0, 0)):
    bbox = draw.textbbox((0, 0), txt, font=fnt, stroke_width=stroke)
    w, h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((cx - w / 2 - bbox[0], cy - h / 2 - bbox[1]), txt, font=fnt, fill=fill,
              stroke_width=stroke, stroke_fill=stroke_fill)


def fit_font(path, txt, max_w, start):
    size = start
    while size > 20:
        f = font(path, size)
        b = f.getbbox(txt)
        if b[2] - b[0] <= max_w:
            return f
        size -= 4
    return font(path, size)


_emoji_cache = {}


def emoji_img(ch, size):
    key = (ch, size)
    if key not in _emoji_cache:
        f = font(F_EMOJI, 109)
        canvas = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        d = ImageDraw.Draw(canvas)
        d.text((80, 80), ch, font=f, embedded_color=True, anchor="mm")
        bb = canvas.getbbox() or (0, 0, 160, 160)
        canvas = canvas.crop(bb)
        s = size / max(canvas.size)
        canvas = canvas.resize((max(1, int(canvas.width * s)), max(1, int(canvas.height * s))),
                               Image.LANCZOS)
        _emoji_cache[key] = canvas
    return _emoji_cache[key]


# ---------------------------------------------------------------- niveles
GRID_TOP, GRID_BOTTOM = 470, 1470


def level_layout(level):
    return {1: (7, 10), 2: (8, 12), 3: (9, 13)}[level]


def draw_level_base(bg, pal, level, kind, pair, odd_rc, hook=None):
    img = Image.fromarray(bg.copy())
    d = ImageDraw.Draw(img)
    accent, cellc = pal[2], pal[3]
    # cabecera
    pill_f = font(F_BOLD, 38)
    label = f"NIVEL {level}/3"
    bb = d.textbbox((0, 0), label, font=pill_f)
    pw = bb[2] - bb[0] + 70
    d.rounded_rectangle((W / 2 - pw / 2, 120, W / 2 + pw / 2, 190), radius=35, fill=accent)
    text_center(d, W / 2, 155, label, pill_f, (15, 15, 25))
    what = {"letra": "LA LETRA", "numero": "EL NÚMERO", "emoji": "EL EMOJI"}[kind]
    text_center(d, W / 2, 275, "ENCUENTRA", font(F_TITLE, 110), (255, 255, 255), 6)
    text_center(d, W / 2, 385, f"{what} DIFERENTE", fit_font(F_TITLE, f"{what} DIFERENTE", 980, 96),
                accent, 6)
    # rejilla
    cols, rows = level_layout(level)
    gw, gh = 920, GRID_BOTTOM - GRID_TOP
    cw, ch = gw / cols, gh / rows
    x0 = (W - gw) / 2
    panel = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle((x0 - 20, GRID_TOP - 20, x0 + gw + 20, GRID_BOTTOM + 20), radius=40,
                         fill=(0, 0, 0, 110))
    img = Image.alpha_composite(img.convert("RGBA"), panel)
    d = ImageDraw.Draw(img)
    common, odd = pair
    centers = {}
    if kind == "emoji":
        esz = int(min(cw, ch) * 0.78)
        for r in range(rows):
            for c in range(cols):
                ch_ = odd if (r, c) == odd_rc else common
                e = emoji_img(ch_, esz)
                cx, cy = x0 + cw * (c + 0.5), GRID_TOP + ch * (r + 0.5)
                img.alpha_composite(e, (int(cx - e.width / 2), int(cy - e.height / 2)))
                centers[(r, c)] = (cx, cy)
    else:
        longest = max(common, odd, key=len)
        gf = fit_font(F_GRID, longest, cw * 0.86, int(min(cw, ch) * 0.82))
        for r in range(rows):
            for c in range(cols):
                ch_ = odd if (r, c) == odd_rc else common
                cx, cy = x0 + cw * (c + 0.5), GRID_TOP + ch * (r + 0.5)
                # centrado con la caja del carácter común para que el intruso no "salte"
                bb = d.textbbox((0, 0), common, font=gf)
                w_, h_ = bb[2] - bb[0], bb[3] - bb[1]
                bb2 = d.textbbox((0, 0), ch_, font=gf)
                w2 = bb2[2] - bb2[0]
                d.text((cx - w2 / 2 - bb2[0], cy - h_ / 2 - bb[1]), ch_, font=gf, fill=cellc)
                centers[(r, c)] = (cx, cy)
    out = np.array(img.convert("RGB"))
    hook_img = None
    if hook:
        hi = img.convert("RGB").copy()
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rectangle((0, 760, W, 1160), fill=(0, 0, 0, 200))
        hi = Image.alpha_composite(hi.convert("RGBA"), ov)
        hd = ImageDraw.Draw(hi)
        text_center(hd, W / 2, 900, hook, fit_font(F_TITLE, hook, 980, 120), accent, 6)
        text_center(hd, W / 2, 1050, "3 NIVELES · 8 SEGUNDOS", font(F_BOLD, 52), (255, 255, 255), 3)
        hook_img = np.array(hi.convert("RGB"))
    return out, hook_img, centers[odd_rc], (cw, ch)


def digit_sprites(accent):
    sprites = {}
    f = font(F_TITLE, 120)
    for n in range(0, LEVEL_SECONDS + 1):
        im = Image.new("RGBA", (260, 170), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        col = (255, 70, 70) if n <= 3 else (255, 255, 255)
        text_center(d, 130, 85, str(n), f, col, 6)
        sprites[n] = np.array(im)
    return sprites


def paste_rgba(dst, rgba, x, y):
    h, w = rgba.shape[:2]
    a = rgba[..., 3:4].astype(np.uint16)
    roi = dst[y:y + h, x:x + w]
    roi[:] = ((rgba[..., :3].astype(np.uint16) * a + roi.astype(np.uint16) * (255 - a)) // 255
              ).astype(np.uint8)


def outro_frame(bg, pal, n):
    img = Image.fromarray(bg.copy())
    d = ImageDraw.Draw(img)
    accent = pal[2]
    text_center(d, W / 2, 640, "¿EN QUÉ NIVEL", font(F_TITLE, 130), (255, 255, 255), 7)
    text_center(d, W / 2, 790, "FALLASTE?", font(F_TITLE, 150), accent, 7)
    text_center(d, W / 2, 960, "Escríbelo en los comentarios", font(F_BOLD, 54), (255, 255, 255), 3)
    d.rounded_rectangle((170, 1180, 910, 1320), radius=70, fill=(230, 30, 40))
    text_center(d, W / 2, 1250, "SUSCRÍBETE", font(F_TITLE, 84), (255, 255, 255))
    text_center(d, W / 2, 1400, "Nuevo reto cada día", font(F_BOLD, 52), accent, 3)
    return np.array(img)


# ---------------------------------------------------------------- audio
def synth_audio(total_s, events):
    n = int(total_s * SR)
    out = np.zeros(n, np.float32)
    t_all = np.arange(n) / SR
    # base rítmica suave: bombo 110 bpm + pad
    beat = 60 / 110
    kick_len = int(0.18 * SR)
    kt = np.arange(kick_len) / SR
    kick = np.sin(2 * np.pi * (55 + 90 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 14) * 0.55
    k = 0.0
    while k < total_s - OUTRO_SECONDS * 0.2:
        i = int(k * SR)
        seg = kick[: max(0, min(kick_len, n - i))]
        out[i:i + len(seg)] += seg
        k += beat
    pad = (np.sin(2 * np.pi * 110 * t_all) + 0.5 * np.sin(2 * np.pi * 164.8 * t_all)
           + 0.4 * np.sin(2 * np.pi * 220.5 * t_all)) * 0.035
    out += pad * (0.6 + 0.4 * np.sin(2 * np.pi * t_all / 4))

    def add(sig, at):
        i = int(at * SR)
        if i >= n:
            return
        seg = sig[: n - i]
        out[i:i + len(seg)] += seg

    for kind, at in events:
        if kind == "tick":
            L = int(0.05 * SR); tt = np.arange(L) / SR
            add(np.sin(2 * np.pi * 1800 * tt) * np.exp(-tt * 90) * 0.35, at)
        elif kind == "tick_hi":
            L = int(0.07 * SR); tt = np.arange(L) / SR
            add(np.sin(2 * np.pi * 2400 * tt) * np.exp(-tt * 60) * 0.5, at)
        elif kind == "ding":
            L = int(1.2 * SR); tt = np.arange(L) / SR
            sig = sum(np.sin(2 * np.pi * f * tt) * a for f, a in ((1046.5, .5), (1318.5, .35), (1568, .3)))
            add(sig * np.exp(-tt * 3.5) * 0.45, at)
        elif kind == "whoosh":
            L = int(0.45 * SR); tt = np.arange(L) / SR
            noise = np.random.default_rng(int(at * 100)).standard_normal(L).astype(np.float32)
            noise = np.convolve(noise, np.ones(12) / 12, mode="same")
            env = np.sin(np.pi * tt / tt[-1]) ** 2
            add(noise * env * 0.25, at)
    out /= max(1.0, np.abs(out).max() / 0.9)
    stereo = np.stack([out, out], axis=1)
    return (stereo * 32767).astype(np.int16)


# ---------------------------------------------------------------- vídeo
def build(episode, out_dir):
    rng = random.Random(episode * 7919 + 13)
    pal = PALETTES[episode % len(PALETTES)]
    bg = gradient_bg(pal[0], pal[1])
    kinds = ["letra", "numero", "emoji"]
    pools = {"letra": LETTER_PAIRS, "numero": NUMBER_PAIRS, "emoji": EMOJI_PAIRS}
    hook = HOOKS[episode % len(HOOKS)]
    digits = digit_sprites(pal[2])

    levels = []
    for lv, kind in enumerate(kinds, start=1):
        pair = rng.choice(pools[kind])
        if rng.random() < 0.5 and kind != "emoji":
            pair = (pair[1], pair[0]) if len(pair[1]) == len(pair[0]) else pair
        cols, rows = level_layout(lv)
        # evita bordes para que el intruso no sea trivial
        odd_rc = (rng.randrange(1, rows - 1), rng.randrange(1, cols - 1))
        base, hook_img, center, cell = draw_level_base(bg, pal, lv, kind, pair, odd_rc,
                                                       hook if lv == 1 else None)
        levels.append(dict(base=base, hook=hook_img, center=center, cell=cell))

    outro = outro_frame(bg, pal, episode)
    level_len = LEVEL_SECONDS + REVEAL_SECONDS
    total = level_len * 3 + OUTRO_SECONDS
    nframes = int(round(total * FPS))

    events = []
    for i in range(3):
        t0 = i * level_len
        events.append(("whoosh", t0))
        for s in range(LEVEL_SECONDS):
            events.append(("tick_hi" if LEVEL_SECONDS - s <= 3 else "tick", t0 + s))
        events.append(("ding", t0 + LEVEL_SECONDS))
    events.append(("whoosh", 3 * level_len))

    os.makedirs(out_dir, exist_ok=True)
    wav_path = os.path.join(out_dir, "audio.wav")
    audio = synth_audio(total, events)
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(SR)
        wf.writeframes(audio.tobytes())

    title = TITLES[episode % len(TITLES)].format(n=episode)
    mp4_path = os.path.join(out_dir, "video.mp4")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav_path,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", mp4_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    bar_y0, bar_y1, bar_x0, bar_x1 = 1510, 1536, 110, W - 110
    for f in range(nframes):
        t = f / FPS
        li = int(t // level_len)
        if li >= 3:
            frame = outro.copy()
            # pulso del botón suscríbete
            p = 0.5 + 0.5 * math.sin((t - 3 * level_len) * 6)
            cv2.rectangle(frame, (170 - int(8 * p), 1180 - int(8 * p)),
                          (910 + int(8 * p), 1320 + int(8 * p)), (255, 255, 255), 4, cv2.LINE_AA)
            proc.stdin.write(frame.tobytes())
            continue
        lv = levels[li]
        lt = t - li * level_len
        if li == 0 and lt < INTRO_SECONDS and lv["hook"] is not None:
            frame = lv["hook"].copy()
        else:
            frame = lv["base"].copy()
        if lt < LEVEL_SECONDS:
            remaining = LEVEL_SECONDS - lt
            frac = remaining / LEVEL_SECONDS
            cv2.rectangle(frame, (bar_x0, bar_y0), (bar_x1, bar_y1), (255, 255, 255), -1, cv2.LINE_AA)
            col = (255, 70, 70) if remaining <= 3 else pal[2]
            cv2.rectangle(frame, (bar_x0, bar_y0), (bar_x0 + int((bar_x1 - bar_x0) * frac), bar_y1),
                          col, -1, cv2.LINE_AA)
            paste_rgba(frame, digits[int(math.ceil(remaining))], W // 2 - 130, 1548)
        else:
            rt = lt - LEVEL_SECONDS
            cx, cy = lv["center"]
            rad = int(max(lv["cell"]) * 0.62 + 10 * math.sin(rt * 10))
            dark = (frame * 0.45).astype(np.uint8)
            mask = np.zeros((H, W), np.uint8)
            cv2.circle(mask, (int(cx), int(cy)), rad, 255, -1, cv2.LINE_AA)
            frame = np.where(mask[..., None] > 0, frame, dark)
            cv2.circle(frame, (int(cx), int(cy)), rad, (255, 40, 40), 12, cv2.LINE_AA)
            img = Image.fromarray(frame)
            d = ImageDraw.Draw(img)
            text_center(d, W / 2, 1590, "¡AQUÍ ESTABA!", font(F_TITLE, 100), pal[2], 6)
            frame = np.array(img)
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    proc.wait()
    os.remove(wav_path)
    if proc.returncode != 0:
        raise SystemExit("ffmpeg falló")

    meta = {
        "episode": episode,
        "title": title,
        "file": os.path.basename(mp4_path),
        "description": ("Reto visual diario: encuentra la letra, el número y el emoji diferentes "
                        "antes de que acabe el tiempo. ¿En qué nivel fallaste? Déjalo en los "
                        "comentarios y suscríbete para no perderte el siguiente reto.\n\n"
                        "#shorts #retovisual #acertijos #encuentraeldiferente"),
    }
    with open(os.path.join(out_dir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)
    return mp4_path, meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", type=int, required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    path, meta = build(a.episode, a.out)
    print(json.dumps(meta, ensure_ascii=False))
