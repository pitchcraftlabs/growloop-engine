"""Pitchcraft Labs brand renderer — feed posts, carousels and reel frames.

Matches the brand kit in F:\\WORK\\PitchcraftLabs\\brand:
dark purple gradient + dot grid, Poppins headings with one coloured highlight,
monospace pill tags, logo header with page counter, site/handle footer.
"""

from __future__ import annotations

import glob
import math
import os
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")

W, H = 1080, 1350          # feed 4:5
RW, RH = 1080, 1920        # reels 9:16
M = 80                     # side margin

BG = (14, 10, 36)
WHITE = (255, 255, 255)
LAVENDER = (196, 180, 245)
MUTED = (169, 155, 216)
ACCENTS = {
    "amber": (255, 185, 46),
    "pink": (255, 87, 125),
    "violet": (124, 76, 255),
    "green": (46, 232, 163),
    "lavender": (196, 176, 255),
}
SITE = "pitchcraftlabs.github.io"
HANDLE = "@pitchcraftlabs"
BRAND = "Pitchcraft Labs"

APPS = {
    "sparkchain": {"name": "Spark Chain", "meta": "Puzzle game", "status": "COMING SOON", "accent": "pink"},
    "hillrush": {"name": "Hill Rush", "meta": "Racing · Physics", "status": "COMING SOON", "accent": "amber"},
    "kriya": {"name": "KRIYA", "meta": "Productivity · Voice", "status": "COMING SOON", "accent": "violet"},
    "maarutankaria": {"name": "Maaru Tankaria", "meta": "Social · Community", "status": "LIVE ON GOOGLE PLAY",
                      "accent": "green"},
}


# ---------------- fonts ----------------

def _mono_path(bold: bool) -> str:
    want = "Bold" if bold else "Regular"
    for pat in (f"/usr/share/fonts/**/JetBrainsMono-{want}.ttf", "/usr/share/fonts/**/JetBrainsMono*.ttf"):
        hits = sorted(glob.glob(pat, recursive=True))
        if hits:
            return hits[0]
    return os.path.join(ASSETS, "fonts", "DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf")


@lru_cache(maxsize=256)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    files = {
        "bold": "Poppins-Bold.ttf",
        "medium": "Poppins-Medium.ttf",
        "regular": "Poppins-Regular.ttf",
        "symbol": "DejaVuSans-Bold.ttf",
    }
    if kind in ("mono", "monobold"):
        return ImageFont.truetype(_mono_path(kind == "monobold"), size)
    return ImageFont.truetype(os.path.join(ASSETS, "fonts", files[kind]), size)


def accent(name: str | None, default: str = "amber") -> tuple[int, int, int]:
    return ACCENTS.get((name or default).lower(), ACCENTS[default])


# ---------------- background ----------------

@lru_cache(maxsize=4)
def _background(w: int, h: int, variant: int) -> Image.Image:
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    img = np.zeros((h, w, 3), np.float32) + np.array(BG, np.float32)

    def glow(cx, cy, r, color, strength):
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / r
        a = np.clip(1 - d, 0, 1) ** 1.6 * strength
        return a[..., None] * (np.array(color, np.float32) - img)

    if variant == 1:  # warmer (poll / engagement)
        img += glow(w * 0.05, h * 0.12, w * 1.0, (92, 34, 70), 0.85)
        img += glow(w * 1.0, h * 0.92, w * 0.75, (110, 70, 40), 0.45)
    else:
        img += glow(w * 0.15, -h * 0.02, w * 1.05, (74, 44, 160), 0.95)
        img += glow(w * 0.98, h * 0.88, w * 0.8, (96, 34, 70), 0.75)
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")

    dots = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(dots)
    step = 54
    for y in range(27, h, step):
        for x in range(27, w, step):
            d.ellipse([x - 1.6, y - 1.6, x + 1.6, y + 1.6], fill=(255, 255, 255, 26))
    out = Image.alpha_composite(out.convert("RGBA"), dots)
    return out


def background(w: int = W, h: int = H, variant: int = 0) -> Image.Image:
    return _background(w, h, variant).copy()


# ---------------- primitives ----------------

def text_w(f: ImageFont.FreeTypeFont, s: str) -> float:
    return f.getlength(s)


TRACK = -0.028  # Poppins headings in the brand kit are set slightly tight


def tracked_w(f: ImageFont.FreeTypeFont, s: str) -> float:
    if not s:
        return 0.0
    return f.getlength(s) + TRACK * f.size * (len(s) - 1)


def draw_tracked(d: ImageDraw.ImageDraw, x: float, y: float, s: str, f, fill) -> None:
    for ch in s:
        d.text((x, y), ch, font=f, fill=fill, anchor="la")
        x += f.getlength(ch) + TRACK * f.size


def draw_label(d: ImageDraw.ImageDraw, xy, s: str, f, fill, anchor: str = "la") -> None:
    """Text that may contain arrows/symbols Poppins lacks (→ ★ ♥ ✓)."""
    sym = font("symbol", int(f.size * 0.9))
    parts, cur = [], ""
    for ch in s:
        if ch in "→★♥✓":
            if cur:
                parts.append((cur, f))
            parts.append((ch, sym))
            cur = ""
        else:
            cur += ch
    if cur:
        parts.append((cur, f))
    total = sum(pf.getlength(t) for t, pf in parts)
    x, y = xy
    if anchor[0] == "m":
        x -= total / 2
    elif anchor[0] == "r":
        x -= total
    for t, pf in parts:
        d.text((x, y), t, font=pf, fill=fill, anchor="l" + anchor[1])
        x += pf.getlength(t)


def overlay(img: Image.Image) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    return layer, ImageDraw.Draw(layer)


def logo(size: int) -> Image.Image:
    return Image.open(os.path.join(ASSETS, "logo.png")).convert("RGBA").resize((size, size), Image.LANCZOS)


def app_icon(key: str, size: int) -> Image.Image | None:
    p = os.path.join(ASSETS, "apps", f"{key}.png")
    if not os.path.exists(p):
        return None
    return Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)


def paste_icon(img: Image.Image, icon: Image.Image, x: int, y: int, shadow: bool = True) -> None:
    if shadow:
        sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle(
            [x + 8, y + 18, x + icon.width + 8, y + icon.height + 22], int(icon.width * 0.22), fill=(10, 6, 24, 200))
        img.alpha_composite(sh)
    img.alpha_composite(icon, (x, y))
    border = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        [x, y, x + icon.width - 1, y + icon.height - 1], int(icon.width * 0.22), outline=(255, 255, 255, 40), width=3)
    img.alpha_composite(border)


def header(img: Image.Image, right: str = "", top: int = 76) -> None:
    img.alpha_composite(logo(64), (M, top))
    d = ImageDraw.Draw(img)
    d.text((M + 80, top + 32), BRAND, font=font("bold", 31), fill=WHITE, anchor="lm")
    if right:
        d.text((img.width - M, top + 32), right, font=font("mono", 27), fill=MUTED, anchor="rm")


def footer(img: Image.Image, y: int | None = None) -> None:
    y = y if y is not None else img.height - 114
    layer, d = overlay(img)
    d.line([M, y, img.width - M, y], fill=(255, 255, 255, 38), width=2)
    img.alpha_composite(layer)
    d = ImageDraw.Draw(img)
    f = font("mono", 27)
    d.text((M, y + 40), SITE, font=f, fill=MUTED, anchor="lm")
    d.text((img.width - M, y + 40), HANDLE, font=f, fill=MUTED, anchor="rm")


def pill(img: Image.Image, x: int, y: int, text: str, color: str = "amber", dot: bool = False, size: int = 25) -> int:
    """Rounded monospace tag. Returns right edge x."""
    c = accent(color)
    f = font("monobold", size)
    label = text.upper()
    tw = text_w(f, label)
    pad = 22
    dot_w = 26 if dot else 0
    h = size + 23
    layer, d = overlay(img)
    bg = tuple(int(v * 0.17 + BG[i] * 0.83) for i, v in enumerate(c))
    d.rounded_rectangle([x, y, x + tw + pad * 2 + dot_w, y + h], h // 2, fill=bg + (235,), outline=c + (110,), width=2)
    img.alpha_composite(layer)
    d = ImageDraw.Draw(img)
    if dot:
        d.ellipse([x + pad, y + h / 2 - 6, x + pad + 12, y + h / 2 + 6], fill=c)
    d.text((x + pad + dot_w, y + h / 2), label, font=f, fill=c, anchor="lm")
    return int(x + tw + pad * 2 + dot_w)


def glass(img: Image.Image, box, radius: int = 28, alpha: int = 20, outline: int = 30) -> None:
    layer, d = overlay(img)
    d.rounded_rectangle(box, radius, fill=(255, 255, 255, alpha), outline=(255, 255, 255, outline), width=2)
    img.alpha_composite(layer)


# ---------------- rich headline ----------------

def _wrap(words: list[tuple[str, tuple]], f, max_w: float, wf=None) -> list[list[tuple[str, tuple]]]:
    wf = wf or text_w
    lines, cur, cur_w = [], [], 0.0
    space = text_w(f, " ")
    for w, c in words:
        ww = wf(f, w)
        if cur and cur_w + space + ww > max_w:
            lines.append(cur)
            cur, cur_w = [], 0.0
        cur_w += (space if cur else 0) + ww
        cur.append((w, c))
    if cur:
        lines.append(cur)
    return lines


def headline(img: Image.Image, x: int, y: int, text: str, highlight: str = "", color: str = "amber",
             size: int = 96, max_w: int | None = None, max_lines: int = 5, min_size: int = 48,
             highlight_newline: bool = True, align: str = "left") -> int:
    """White headline + coloured highlight (on its own line by default). Auto-shrinks. Returns bottom y."""
    max_w = max_w or img.width - 2 * M
    hc = accent(color)
    words = [(w, WHITE) for w in text.split()]
    hwords = [(w, hc) for w in highlight.split()]
    while True:
        f = font("bold", size)
        if highlight_newline and hwords and words:
            lines = _wrap(words, f, max_w, tracked_w) + _wrap(hwords, f, max_w, tracked_w)
        else:
            lines = _wrap(words + hwords, f, max_w, tracked_w)
        if not lines:
            return y
        widest = max((sum(tracked_w(f, w) for w, _ in ln) + text_w(f, " ") * 0.8 * (len(ln) - 1)) for ln in lines)
        if (len(lines) <= max_lines and widest <= max_w) or size <= min_size:
            break
        size -= 4
    lh = int(size * 1.13)
    d = ImageDraw.Draw(img)
    space = text_w(f, " ") * 0.8
    for i, ln in enumerate(lines):
        lw = sum(tracked_w(f, w) for w, _ in ln) + space * (len(ln) - 1)
        cx = x if align == "left" else x + (max_w - lw) / 2
        for w, c in ln:
            draw_tracked(d, cx, y + i * lh, w, f, c)
            cx += tracked_w(f, w) + space
    return y + len(lines) * lh


def paragraph(img: Image.Image, x: int, y: int, text: str, size: int = 40, color=LAVENDER, kind: str = "regular",
              max_w: int | None = None, line: float = 1.42, max_lines: int = 6, align: str = "left") -> int:
    max_w = max_w or img.width - 2 * M
    while True:
        f = font(kind, size)
        lines = []
        for para in text.split("\n"):
            lines += [" ".join(w for w, _ in ln) for ln in _wrap([(w, color) for w in para.split()], f, max_w)] or [""]
        if len(lines) <= max_lines or size <= 26:
            break
        size -= 2
    d = ImageDraw.Draw(img)
    lh = int(size * line)
    for i, ln in enumerate(lines):
        if align == "center":
            d.text((x + max_w / 2, y + i * lh), ln, font=f, fill=color, anchor="ma")
        else:
            d.text((x, y + i * lh), ln, font=f, fill=color, anchor="la")
    return y + len(lines) * lh


def check_circle(img: Image.Image, cx: int, cy: int, color: str, r: int = 20, glyph: str = "✓") -> None:
    c = accent(color)
    layer, d = overlay(img)
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c + (45,))
    img.alpha_composite(layer)
    ImageDraw.Draw(img).text((cx, cy + 1), glyph, font=font("symbol", int(r * 1.05)), fill=c, anchor="mm")


def feature_rows(img: Image.Image, y: int, items: list[str], color: str, row_h: int = 76, gap: int = 16,
                 size: int = 34) -> int:
    for it in items:
        glass(img, [M, y, img.width - M, y + row_h], 26, 14, 26)
        check_circle(img, M + 44, y + row_h // 2, color)
        f = font("regular", size)
        s = it
        while text_w(f, s) > img.width - 2 * M - 120 and len(s) > 4:
            s = s[:-2].rstrip() + "…"
        ImageDraw.Draw(img).text((M + 82, y + row_h // 2), s, font=f, fill=WHITE, anchor="lm")
        y += row_h + gap
    return y


def number_chips(img: Image.Image, x: int, y: int, n: int) -> None:
    order = ["violet", "pink", "amber", "green", "lavender"]
    for i in range(min(n, 7)):
        c = accent(order[i % len(order)])
        chip = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
        cd = ImageDraw.Draw(chip)
        cd.rounded_rectangle([4, 4, 96, 96], 22, fill=c)
        cd.text((50, 52), str(i + 1), font=font("bold", 44), fill=BG, anchor="mm")
        chip = chip.rotate([6, -3, 0, 2, -5, 4, -2][i], resample=Image.BICUBIC, expand=False)
        img.alpha_composite(chip, (x + i * 120, y))


def finish(img: Image.Image, path: str) -> str:
    img.convert("RGB").save(path, "JPEG", quality=92, optimize=True, progressive=True)
    return path


# ---------------- templates: feed ----------------

def carousel(spec: dict, out_prefix: str) -> list[str]:
    """spec: tag, tag_color, title, highlight, highlight_color, subtitle, slides[{label,title,body,tip_label,tip}],
    cta{tag,title,highlight,highlight_color,app,items[]}"""
    slides = spec.get("slides", [])[:8]
    total = len(slides) + 2
    paths = []

    # cover
    img = background()
    header(img, f"1 / {total}")
    pill(img, M, 250, spec.get("tag", "SAVE THIS"), spec.get("tag_color", "amber"))
    yb = headline(img, M, 330, spec.get("title", ""), spec.get("highlight", ""), spec.get("highlight_color", "amber"),
                  size=98, max_lines=5)
    if spec.get("subtitle"):
        yb = paragraph(img, M, yb + 70, spec["subtitle"], size=40, max_lines=2)
    if len(slides) <= 7 and yb < 860:
        number_chips(img, M - 4, max(yb + 60, 880), len(slides))
    draw_label(ImageDraw.Draw(img), (M, 1118), "Swipe →", font("bold", 36), WHITE, "lm")
    footer(img)
    paths.append(finish(img, f"{out_prefix}-01.jpg"))

    # items
    for i, s in enumerate(slides, start=1):
        img = background()
        header(img, f"{i + 1} / {total}")
        num = f"{i:02d}"
        layer, d = overlay(img)
        d.text((M + 10, 240), num, font=font("bold", 380), fill=(124, 76, 255, 46), anchor="la")
        img.alpha_composite(layer)
        pill(img, M, 250, s.get("label", f"TIP {i}"), "violet")
        yb = headline(img, M, 600, s.get("title", ""), "", "violet", size=84, max_lines=3, min_size=52)
        layer, d = overlay(img)
        d.rounded_rectangle([M, yb + 30, M + 140, yb + 40], 5, fill=ACCENTS["violet"] + (255,))
        img.alpha_composite(layer)
        yb = paragraph(img, M, yb + 80, s.get("body", ""), size=42, max_lines=4)
        if s.get("tip"):
            top = max(yb + 50, 975)
            glass(img, [M, top, W - M, top + 210], 34, 18, 34)
            ImageDraw.Draw(img).text((M + 44, top + 52), (s.get("tip_label") or "TRY IT").upper(),
                                     font=font("monobold", 27), fill=ACCENTS["violet"], anchor="lm")
            paragraph(img, M + 44, top + 82, s["tip"], size=35, color=WHITE, max_w=W - 2 * M - 88, max_lines=2,
                      line=1.35)
        footer(img)
        paths.append(finish(img, f"{out_prefix}-{i + 1:02d}.jpg"))

    # cta
    cta = spec.get("cta", {})
    img = background()
    header(img, f"{total} / {total}")
    pill(img, M, 250, cta.get("tag", "YOUR TURN"), "amber")
    yb = headline(img, M, 330, cta.get("title", "Found this useful?"), cta.get("highlight", ""),
                  cta.get("highlight_color", "pink"), size=96, max_lines=3)
    app = cta.get("app")
    if app in APPS and (ic := app_icon(app, 250)):
        a = APPS[app]
        top = yb + 20
        paste_icon(img, ic, M, top)
        d = ImageDraw.Draw(img)
        d.text((M + 300, top + 60), a["name"], font=font("bold", 50), fill=WHITE, anchor="lm")
        d.text((M + 300, top + 122), f"{a['meta']}  ·  {a['status'].lower()}", font=font("mono", 28), fill=MUTED,
               anchor="lm")
        pill(img, M + 300, top + 168, "JOIN THE BETA · LINK IN BIO" if "SOON" in a["status"] else "FREE ON GOOGLE PLAY",
             "amber")
        yb = top + 300
    items = cta.get("items") or ["Save this post for later", "Send it to a friend", f"Follow {HANDLE} for more"]
    y = max(yb + 40, 860)
    glyphs = ["★", "♥", "✓"]
    for k, it in enumerate(items[:3]):
        check_circle(img, M + 40, y + 34, "amber", r=34, glyph=glyphs[k % 3])
        paragraph(img, M + 100, y + 10, it, size=37, color=WHITE, max_lines=1, max_w=W - 2 * M - 110)
        y += 100
    footer(img)
    paths.append(finish(img, f"{out_prefix}-{total:02d}.jpg"))
    return paths


def spotlight(spec: dict, out_path: str) -> str:
    """Single app post: app, title, highlight, features[], link_text."""
    key = spec.get("app", "sparkchain")
    a = APPS.get(key, APPS["sparkchain"])
    col = spec.get("highlight_color") or a["accent"]
    img = background()
    header(img, spec.get("counter", ""))
    if ic := app_icon(key, 280):
        paste_icon(img, ic, M, 230)
    pill(img, 400, 250, a["status"], "green" if "LIVE" in a["status"] else "amber", dot=True)
    d = ImageDraw.Draw(img)
    name_f = font("bold", 86 if len(a["name"]) < 12 else 70)
    d.text((400, 330), a["name"], font=name_f, fill=WHITE, anchor="la")
    d.text((402, 330 + int(name_f.size * 1.2) + 18), a["meta"], font=font("mono", 28), fill=MUTED, anchor="lm")
    yb = headline(img, M, 585, spec.get("title", ""), spec.get("highlight", ""), col, size=62, max_lines=3,
                  min_size=44)
    yb = feature_rows(img, max(yb + 60, 790), spec.get("features", [])[:4], col, row_h=76, gap=16)
    link = spec.get("link_text") or ("Join the beta · link in bio →" if "SOON" in a["status"]
                                     else "Download free on Google Play →")
    draw_label(ImageDraw.Draw(img), (M, min(yb + 30, 1170)), link, font("bold", 34), accent(col), "la")
    footer(img)
    return finish(img, out_path)


def question(spec: dict, out_path: str) -> str:
    """Engagement post: tag, title, highlight, options[{label, sub, app?}] (2), footer_line."""
    img = background(variant=1)
    header(img, "POLL")
    pill(img, M, 250, spec.get("tag", "YOU DECIDE"), "green")
    yb = headline(img, M, 330, spec.get("title", ""), spec.get("highlight", ""), spec.get("highlight_color", "amber"),
                  size=86, max_lines=2, min_size=50, highlight_newline=False)
    opts = (spec.get("options") or [])[:2]
    colors = ["pink", "amber"]
    top = min(max(yb + 20, 540), 560)
    cw = (W - 2 * M - 20) // 2
    for i, o in enumerate(opts):
        x0 = M + i * (cw + 20)
        glass(img, [x0, top, x0 + cw, top + 560], 34, 12, 30)
        ic = app_icon(o.get("app", ""), 260) if o.get("app") else None
        d = ImageDraw.Draw(img)
        if ic:
            paste_icon(img, ic, x0 + (cw - 260) // 2, top + 60)
        else:
            d.text((x0 + cw / 2, top + 190), o.get("emoji_letter", "AB"[i]), font=font("bold", 200),
                   fill=accent(colors[i]), anchor="mm")
        d = ImageDraw.Draw(img)
        name = o.get("label", "")
        nf = font("bold", 50)
        while text_w(nf, name) > cw - 40 and nf.size > 30:
            nf = font("bold", nf.size - 4)
        d.text((x0 + cw / 2, top + 400), name, font=nf, fill=WHITE, anchor="mm")
        d.text((x0 + cw / 2, top + 455), o.get("sub", ""), font=font("mono", 27), fill=MUTED, anchor="mm")
        bf = font("bold", 32)
        bt = f"Comment {'AB'[i]}"
        bw = text_w(bf, bt) + 56
        layer, ld = overlay(img)
        ld.rounded_rectangle([x0 + cw / 2 - bw / 2, top + 488, x0 + cw / 2 + bw / 2, top + 540], 26,
                             fill=accent(colors[i]) + (255,))
        img.alpha_composite(layer)
        ImageDraw.Draw(img).text((x0 + cw / 2, top + 514), bt, font=bf, fill=BG, anchor="mm")
    draw_label(ImageDraw.Draw(img), (W / 2, 1168), spec.get("footer_line", "Vote in the comments. We're listening."),
               font("bold", 37), WHITE, "mm")
    footer(img)
    return finish(img, out_path)


def tip_post(spec: dict, out_path: str) -> str:
    """Single text post: tag, title, highlight, subtitle, points[]."""
    img = background()
    header(img, spec.get("counter", ""))
    pill(img, M, 250, spec.get("tag", "QUICK TIP"), spec.get("tag_color", "amber"))
    yb = headline(img, M, 330, spec.get("title", ""), spec.get("highlight", ""), spec.get("highlight_color", "amber"),
                  size=92, max_lines=4, min_size=56)
    if spec.get("subtitle"):
        yb = paragraph(img, M, yb + 40, spec["subtitle"], size=38, max_lines=3)
    if spec.get("points"):
        feature_rows(img, max(yb + 50, 760), spec["points"][:4], spec.get("highlight_color", "amber"))
    footer(img)
    return finish(img, out_path)


# ---------------- reel frames ----------------

def reel_base(scene_count: int) -> Image.Image:
    img = background(RW, RH)
    header(img, "", top=110)
    footer(img, RH - 190)
    return img


def reel_scene_layer(scene: dict, index: int, total: int) -> Image.Image:
    """Transparent layer with one scene's content (text block centred vertically)."""
    layer = Image.new("RGBA", (RW, RH), (0, 0, 0, 0))
    y = 700
    if scene.get("tag"):
        pill(layer, M, y - 110, scene["tag"], scene.get("tag_color", "amber"))
    if scene.get("app") in APPS and (ic := app_icon(scene["app"], 300)):
        paste_icon(layer, ic, M, y - 30)
        y += 330
    yb = headline(layer, M, y, scene.get("text", ""), scene.get("highlight", ""), scene.get("color", "amber"),
                  size=104, max_lines=6, min_size=60)
    if scene.get("sub"):
        paragraph(layer, M, yb + 40, scene["sub"], size=44, max_lines=4)
    # progress bar
    d = ImageDraw.Draw(layer)
    bw = (RW - 2 * M - (total - 1) * 12) / total
    for k in range(total):
        x0 = M + k * (bw + 12)
        d.rounded_rectangle([x0, RH - 270, x0 + bw, RH - 262], 4,
                            fill=(ACCENTS["amber"] + (255,)) if k <= index else (255, 255, 255, 50))
    return layer


def _demo() -> None:  # python3 engine/brand.py  -> renders samples into /tmp/brand_demo
    out = "/tmp/brand_demo"
    os.makedirs(out, exist_ok=True)
    carousel({
        "tag": "SAVE THIS", "title": "5 tricks that make you better at", "highlight": "puzzle games.",
        "subtitle": "Works in almost any puzzle game.",
        "slides": [{"label": "TRICK 1", "title": "Start from the end",
                    "body": "Look at the piece that must go LAST. Then work backwards to your first move.",
                    "tip_label": "TRY IT", "tip": "In a chain puzzle, find the piece nothing else can reach."}],
        "cta": {"tag": "PRACTICE TIME", "title": "Try all 5 in", "highlight": "Spark Chain.", "app": "sparkchain",
                "items": ["Save this post for later", "Send it to a puzzle friend", "Follow @pitchcraftlabs for more"]},
    }, f"{out}/car")
    spotlight({"app": "sparkchain", "title": "One tap.", "highlight": "Endless chain reactions.",
               "features": ["Hundreds of hand-tuned levels, 8 worlds", "Mirrors, portals & star bombs",
                            "Leaderboards with Google Play Games", "Plays offline, no account needed"]},
              f"{out}/spot.jpg")
    question({"title": "Which game should", "highlight": "launch first?",
              "options": [{"label": "Spark Chain", "sub": "Puzzle", "app": "sparkchain"},
                          {"label": "Hill Rush", "sub": "Racing", "app": "hillrush"}]}, f"{out}/poll.jpg")
    base = reel_base(3)
    base.alpha_composite(reel_scene_layer({"tag": "DID YOU KNOW", "text": "Most players quit a level in",
                                           "highlight": "the first 10 seconds.", "sub": "Here's why."}, 0, 4))
    finish(base, f"{out}/reel.jpg")
    print("demo written to", out)


if __name__ == "__main__":
    _demo()
