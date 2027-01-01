# -*- coding: utf-8 -*-
"""pipeline.py - HOW a photo is rendered, in the professional order (photo-studio plugin).

  1 development  the JPEG (a RAW is never opened); noise reduction on the untouched
                 pixels; straighten + crop; white balance
  2 tone         Warmth, Tint, exposure, Brightness, Contrast, Highlights, Shadows, Whites, Blacks
  3 colour       Vibrance, Saturation, sky
  4 look         Natural (light sharpening only) or a darktable style (looks/darktable, versioned)
  then           Strength: blend of the look with the same photo without the look (iPhone filter intensity)

What each photo gets (which corrections, how much) is decided in plan.py; this file only executes.
"""
import io, math, os, shutil, subprocess, tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageFile, ImageOps
ImageFile.LOAD_TRUNCATED_IMAGES = True   # a file missing its last bytes (WhatsApp) still renders whole

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass

RECIPE = "v8-darktable"
srgb_profile = ImageCms.createProfile("sRGB")
srgb_icc_bytes = ImageCms.ImageCmsProfile(srgb_profile).tobytes()


# ---------------------------------------------------------------- basics
def to_srgb(im):
    icc = im.info.get("icc_profile")
    if not icc:
        return im
    try:
        return ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), srgb_profile, outputMode="RGB")
    except Exception:
        return im


def smoothstep(x, e0, e1):
    t = np.clip((x - e0) / (e1 - e0 + 1e-6), 0, 1)
    return t * t * (3 - 2 * t)


def is_document(a):
    mx, mn = a.max(axis=2), a.min(axis=2)
    return np.where(mx > 1e-6, (mx - mn) / (mx + 1e-6), 0).mean() < 0.10


def filmic_highlight(arr, knee=0.90, ceiling=0.99, rate=2.2):
    x = np.clip((arr - knee) / max(1e-6, 1 - knee), 0, None)
    return np.where(arr <= knee, arr, knee + (ceiling - knee) * (1 - np.exp(-rate * x)))


def levels(arr, low=1.0, high=99.5, strength=0.35):
    """Black and white points set on brightness, the same stretch for R, G and B: colour balance is white balance's
    job (v6 stretched each channel on its own, which tinted greys and shifted skin by up to 7 degrees)."""
    y = arr @ np.array([0.299, 0.587, 0.114], np.float32)
    lo, hi = np.percentile(y, [low, high])
    if hi - lo < 1e-3:
        return arr
    return np.clip(arr * (1 - strength) + np.clip((arr - lo) / (hi - lo), 0, 1) * strength, 0, 1)


# ---------------------------------------------------------------- looks (darktable)
def sharpen_f(arr, radius=0.8, percent=20, threshold=4 / 255, protect_below=0.10):
    """A light unsharp mask on brightness only (added equally to R, G, B: no colour fringes), never in deep shadow.
    Phones already sharpen their JPEGs, so this only restores what resizing softens: stronger sharpening
    reads as harsh and crisp on faces."""
    y = (arr * np.array([0.299, 0.587, 0.114], np.float32)).sum(axis=2)
    d = y - cv2.GaussianBlur(y, (0, 0), radius)
    d = np.where(np.abs(d) > threshold, d, 0) * (percent / 100.0) * smoothstep(y, 0.02, protect_below)
    return np.clip(arr + d[..., None], 0, 1)


def natural(arr, ev=None, colour=None):
    """Natural, the default. A phone JPEG is already developed by the phone: tone, colour and sharpening are
    done. Natural keeps it as it is: only the automatic corrections (white balance, noise, sky) and the user's
    own sliders, then the light
    sharpening that resizing needs. No curve, no stretched black and white points, no colour change."""
    a = ev(arr) if ev else arr
    a = colour(a) if colour else a
    return sharpen_f(a)


# The colour looks are darktable styles (looks/darktable, versioned in looks/LOOKS.md). darktable-cli applies
# the style to the photo after the fixes and the user's sliders; Natural never goes through it. Without
# darktable only Natural is offered.
DT_STYLES = {"classic_chrome": "Photo Studio - Classic chrome", "nostalgic_neg": "Photo Studio - Nostalgic neg",
             "hicontrast_bw": "Photo Studio - Hi-contrast BW"}
NO_GRAIN = {"hicontrast_bw": "Photo Studio - Hi-contrast BW - no grain"}   # photos that already have noise
OLD_LOOKS = {"cinematic": "natural", "classic_negative": "nostalgic_neg"}  # looks v2 ids in older choices
DT_CFG = Path(os.environ.get("PS_DT_CFG") or Path(__file__).resolve().parent.parent / "looks" / "darktable" / "cfg")
_DT = []


def dt_cli():
    """darktable-cli on this machine, or None."""
    if not _DT:
        c = os.environ.get("PS_DARKTABLE") or shutil.which("darktable-cli")
        for w in (r"C:\Program Files\darktable\bin\darktable-cli.exe",):
            if not c and Path(w).exists():
                c = w
        _DT.append(c if c and (DT_CFG / "data.db").exists() else None)
    return _DT[0]


def dt_style(arr, look_id, noisy=False):
    """Float RGB (0..1) through one darktable style; float RGB back, same size. None when darktable fails."""
    cli = dt_cli()
    if not cli:
        return None
    with tempfile.TemporaryDirectory(prefix="ps_dt_") as td:
        td = Path(td)
        shutil.copytree(DT_CFG, td / "cfg")             # one config per call: darktable locks its library
        Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8)).save(td / "in.png")
        h, w = arr.shape[:2]
        r = subprocess.run([cli, str(td / "in.png"), str(td / "out.png"), "--width", str(w), "--height", str(h),
                            "--style", (NO_GRAIN.get(look_id) if noisy else None) or DT_STYLES[look_id], "--core", "--configdir", str(td / "cfg"),
                            "--library", ":memory:"], capture_output=True, text=True, timeout=300)
        if r.returncode or not (td / "out.png").exists():
            return None
        out = Image.open(td / "out.png").convert("RGB")
        if out.size != (w, h):
            out = out.resize((w, h), Image.LANCZOS)
        return np.asarray(out).astype(np.float32) / 255.0


def _dt_look(arr, ev=None, colour=None):              # placeholder: render() sends these looks to darktable
    raise RuntimeError("a darktable look renders through render()")


LOOKS = {
    "natural": ("Natural", "Your photo as it is: only the fixes and your sliders", natural),
    "classic_chrome": ("Classic chrome", "Documentary colour held back, firm shadows", _dt_look),
    "nostalgic_neg": ("Nostalgic neg", "Amber highlights, soft shadows, gentle colour", _dt_look),
    "hicontrast_bw": ("Hi-contrast B&W", "Deep blacks, fine grain", _dt_look),
}


def available_looks():
    """The looks this machine can render: Natural always, the darktable looks when darktable is installed."""
    return [k for k in LOOKS if k not in DT_STYLES or dt_cli()]



# ---------------------------------------------------------------- stage hooks
def denoise(im, noise):
    """Old-phone noise: non-local means on lightness (keeps 20% of the original texture), a soft blur on
    colour (chroma speckle is the ugly part). Strength follows the noise the cull measured."""
    a = np.asarray(im)
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
    L, A, B = cv2.split(lab)
    h = float(np.clip((noise - 0.02) * 75, 2.5, 6.0))
    L2 = cv2.addWeighted(cv2.fastNlMeansDenoising(L, None, h, 5, 13), 0.8, L, 0.2, 0)
    sg = max(1.5, a.shape[1] / 1600)
    out = cv2.merge([L2, cv2.GaussianBlur(A, (0, 0), sg), cv2.GaussianBlur(B, (0, 0), sg)])
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_LAB2RGB)), round(h, 1)


def apply_wb(arr, adj):
    """Stage 1.3 white balance: shift the colour cast (LAB a/b) before any tone or colour work. Float in, float out."""
    if not adj or "da" not in adj:
        return arr
    lab = cv2.cvtColor(np.ascontiguousarray(arr, np.float32), cv2.COLOR_RGB2LAB)
    lab[..., 1] += adj["da"]
    lab[..., 2] += adj["db"]
    return np.clip(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), 0, 1)


def ev_hook(ev):
    """Stage 2.3 exposure, applied after black/white points and highlight recovery: scale linear light,
    then roll the top off with the same filmic shoulder so nothing new clips."""
    if not ev:
        return None
    def f(arr):
        lin = np.clip(arr, 0, 1) ** 2.2 * (2 ** ev)
        return np.clip(filmic_highlight(lin, knee=0.80, ceiling=0.995), 0, 1) ** (1 / 2.2)
    return f


ADJ_KEYS = ("bright", "contrast", "hi", "sh", "whites", "blacks", "warmth", "tint", "vib", "sat")
# The page's sliders, -100..100; "amt" = look strength 0..100. 0.10, a photographer's develop set: Light (Brightness,
# Contrast, Highlights, Shadows, Whites, Blacks) and Colour (Warmth, Tint, Vibrance). Saturation is kept only for
# older decision files. All global curves: nothing here looks at neighbouring pixels, so none of them can make a
# halo (the sky lesson, 0.6.2), and the page's live preview runs exactly the same maths.


def user_adjust(c):
    """The photo's own sliders from the review page, normalised: {} when nothing is changed."""
    if not c:
        return {}
    out = {k: int(c.get(k, 0)) for k in ADJ_KEYS if int(c.get(k, 0) or 0)}
    if int(c.get("amt", 100)) < 100:
        out["amt"] = max(0, int(c["amt"]))
    return out


def warmth_fn(w):
    """Warmth: red up, blue down; +100 = +-10%. Applied at the start of the tone stage (see render)."""
    k = w / 100.0 * 0.10
    return lambda arr: np.clip(arr * np.array([1 + k, 1.0, 1 - k], np.float32), 0, 1)


def tint_fn(v):
    """Tint: + magenta, - green (green down / up, +-8%), next to Warmth at the start of the tone stage."""
    k = v / 100.0 * 0.08
    return lambda arr: np.clip(arr * np.array([1.0, 1 - k, 1.0], np.float32), 0, 1)


def whites_fn(v):
    """Whites: sets the white point. + pushes the brightest tones up to pure white, - pulls white down to a soft
    grey-white; midtones untouched. +-100 = +-0.15 at white."""
    k = v / 100.0 * 0.15
    return lambda arr: np.clip(arr + k * smoothstep(np.clip(arr, 0, 1), 0.55, 1.0), 0, 1)


def blacks_fn(v):
    """Blacks: sets the black point. - deepens the darkest tones down to pure black, + lifts black to a faded grey.
    +-100 = +-0.12 at black."""
    k = v / 100.0 * 0.12
    return lambda arr: np.clip(arr + k * (1 - smoothstep(np.clip(arr, 0, 1), 0.0, 0.45)), 0, 1)


def vib_fn(v):
    """Vibrance: + strengthens muted colours more than strong ones (skin and already-vivid colour barely move),
    - softens all colour evenly (-100 = black and white)."""
    k = v / 100.0
    def f(arr):
        mx, mn = arr.max(axis=2, keepdims=True), arr.min(axis=2, keepdims=True)
        sat = (mx - mn) / np.maximum(mx, 1e-6)
        m = 1 + k * (1 - sat) if k > 0 else 1 + k
        y = (arr * np.array([0.299, 0.587, 0.114], np.float32)).sum(axis=2, keepdims=True)
        return np.clip(y + (arr - y) * m, 0, 1)
    return f


def bright_fn(b):
    """Brightness: the midtones only (a gamma), black and white stay put; +100 = gamma 0.62."""
    g = 2 ** (-b / 100.0 * 0.7)
    return lambda arr: np.clip(arr, 0, 1) ** g


def contrast_fn(k):
    """Contrast: an S curve around mid grey; negative flattens."""
    t = k / 100.0 * 0.5
    def f(arr):
        x = np.clip(arr, 0, 1)
        return np.clip(x + t * (x * x * (3 - 2 * x) - x), 0, 1)
    return f


def _bump(x, lo, hi):
    u = np.clip((x - lo) / (hi - lo), 0, 1)
    return 4 * u * (1 - u)


def hi_fn(t):
    """Highlights: bends the bright tones (0.4..1) down or up; pure white and black stay where they are, so a
    blown area never turns grey. +-100 = +-0.12 at the middle of the range, always monotonic."""
    k = t / 100.0 * 0.12
    return lambda arr: np.clip(arr + k * _bump(np.clip(arr, 0, 1), 0.4, 1.0), 0, 1)


def sh_fn(t):
    """Shadows: the same for the dark tones (0..0.6): + opens them (a dark sweater, hair), - deepens."""
    k = t / 100.0 * 0.12
    return lambda arr: np.clip(arr + k * _bump(np.clip(arr, 0, 1), 0.0, 0.6), 0, 1)


def sat_fn(v):
    """Saturation (stage 3): distance from grey, +-100 = x2 / black and white."""
    k = 1 + v / 100.0
    def f(arr):
        y = (arr * np.array([0.299, 0.587, 0.114], np.float32)).sum(axis=2, keepdims=True)
        return np.clip(y + (arr - y) * k, 0, 1)
    return f


TONE = (("warmth", warmth_fn), ("tint", tint_fn), ("bright", bright_fn), ("contrast", contrast_fn), ("hi", hi_fn),
        ("sh", sh_fn), ("whites", whites_fn), ("blacks", blacks_fn))
WB_N = 2                                   # Warmth and Tint run before the automatic exposure, the rest after it
COLOUR = (("vib", vib_fn), ("sat", sat_fn))


def user_px(arr, c):
    """All the sliders on an image in one go, in the page's preview order. The review page runs the same
    maths in JavaScript (keep both in step); the self-check compares them."""
    c = user_adjust(c)
    for k, fn in TONE + COLOUR:
        if c.get(k):
            arr = fn(c[k])(arr)
    return arr


def sky_mask(im, px=512):
    """Sky: blue or bright-overcast, smooth, connected to the top edge. Feathered, 0..1 at px size."""
    sm = im.copy()
    sm.thumbnail((px, px))
    a = np.asarray(sm).astype(np.float32) / 255
    hsv = cv2.cvtColor(a, cv2.COLOR_RGB2HSV)
    h, s_, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    g = a.mean(axis=2)
    tex = np.sqrt(np.clip(cv2.blur(g * g, (7, 7)) - cv2.blur(g, (7, 7)) ** 2, 0, None))
    cand = (((h > 185) & (h < 255) & (s_ > 0.10) & (v > 0.40)) | ((v > 0.78) & (s_ < 0.16))) & (tex < 0.035)
    n, lab = cv2.connectedComponents(cand.astype(np.uint8))
    top = set(np.unique(lab[: max(2, lab.shape[0] // 25)])) - {0}
    m = np.isin(lab, list(top)).astype(np.float32)
    rows = np.linspace(1, 0, m.shape[0])[:, None]
    m *= np.clip(rows * 1.6, 0, 1)                       # sky lives in the upper part of the frame
    m *= 1 - smoothstep(v, 0.93, 0.985)                  # clipped white has no sky to deepen: it would turn flat grey
    return guided_feather(g, cv2.GaussianBlur(m, (0, 0), 1.5), r=max(4, m.shape[1] // 60))


def guided_feather(guide, mask, r, eps=1e-3):
    """Edge-aware feathering (guided filter, He et al.): the mask follows the outline of whatever stands
    against the sky instead of spilling over it. A plain blur left a bright halo around heads and hair."""
    box = lambda x: cv2.boxFilter(x, -1, (2 * r + 1, 2 * r + 1))
    mg, mm = box(guide), box(mask)
    a = (box(guide * mask) - mg * mm) / (box(guide * guide) - mg * mg + eps)
    b = mm - a * mg
    return np.clip(box(a) * guide + box(b), 0, 1).astype(np.float32)


SKY_EV = -0.5      # graduated sky: at most -0.5 EV, on bright sky only


def sky_hook(im, on, mono=False):
    """Stage 3 local adjustment, like a graduated filter but following the sky's real outline:
    up to -0.5 EV on bright sky (dark skies are left alone, no mud), a little more colour on blue sky.
    The mask is measured on the straightened, white-balanced image the look receives."""
    if not on:
        return None
    ms = sky_mask(im)
    def f(arr):
        h, w = arr.shape[:2]
        lum = arr.mean(axis=2, keepdims=True)
        m = cv2.resize(ms, (w, h), interpolation=cv2.INTER_LINEAR)       # refined at this size on the photo
        m = guided_feather(lum[..., 0].astype(np.float32), m, r=max(2, w // 300))[..., None]   # itself: no halo
        m = m * smoothstep(lum, 0.45, 0.85)
        lin = np.clip(arr, 0, 1) ** 2.2
        out = (lin * (1 - m * (1 - 2 ** SKY_EV))) ** (1 / 2.2)
        if not mono:
            grey = out.mean(axis=2, keepdims=True)
            out = grey + (out - grey) * (1 + 0.15 * m)
        return np.clip(out, 0, 1)
    return f


def _chain(*fs):
    fs = [f for f in fs if f]
    if not fs:
        return None
    def g(arr):
        for f in fs:
            arr = f(arr)
        return arr
    return g



# ---------------------------------------------------------------- straighten
def largest_inner_rect(w, h, angle_deg):
    """Largest axis-aligned rectangle inside a w x h image rotated by angle (no black corners)."""
    a = math.radians(abs(angle_deg))
    if w <= 0 or h <= 0:
        return 0, 0
    long_, short = max(w, h), min(w, h)
    sin_a, cos_a = math.sin(a), math.cos(a)
    if short <= 2.0 * sin_a * cos_a * long_ or abs(sin_a - cos_a) < 1e-10:
        x = 0.5 * short
        wr, hr = (x / sin_a, x / cos_a) if w >= h else (x / cos_a, x / sin_a)
    else:
        cos_2a = cos_a * cos_a - sin_a * sin_a
        wr, hr = (w * cos_a - h * sin_a) / cos_2a, (h * cos_a - w * sin_a) / cos_2a
    return int(wr), int(hr)


def vertical_tilt(im):
    """Camera roll measured on near-vertical lines (building edges, poles), same sign convention as the
    cull's horizon tilt (positive = content rotated counter-clockwise). Returns (angle, total length) or (None, 0)."""
    import cv2
    g = np.asarray(im.convert("L"))
    s = 1024 / max(g.shape)
    g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else g
    v = float(np.median(g))
    edges = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), int(max(10, 0.66 * v)), int(min(255, 1.33 * v + 30)))
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=40, minLineLength=int(0.08 * g.shape[0]), maxLineGap=6)
    if lines is None:
        return None, 0.0
    angs, lens = [], []
    for x1, y1, x2, y2 in lines[:, 0]:
        a = math.degrees(math.atan2(x2 - x1, y1 - y2))     # 0 = vertical; positive = top leans right
        a = a - 180 if a > 90 else a + 180 if a < -90 else a
        if abs(a) < 12:
            angs.append(a)
            lens.append(math.hypot(x2 - x1, y2 - y1))
    if sum(lens) < 0.2 * g.shape[0]:
        return None, float(sum(lens))
    order = np.argsort(angs)
    cum = np.cumsum(np.array(lens)[order])
    med = float(np.array(angs)[order][np.searchsorted(cum, cum[-1] / 2)])
    return round(-med, 2), float(sum(lens)) / g.shape[0]   # length in image heights


def roll_angle(im, horizon_tilt):
    """Decide how much to rotate. Verticals veto a 'horizon' that is really a slope in the scene."""
    v, vlen = vertical_tilt(im)
    if v is None:
        return horizon_tilt, "horizon"
    if abs(v) < 0.5:                          # posts / walls are plumb: the 'horizon' is a slope in the scene
        return None, "buildings already upright, the slope is in the scene"
    if vlen < 0.6:                            # too few verticals to trust either way
        return horizon_tilt, "horizon"
    if abs(v - horizon_tilt) <= 1.5:
        return round((v + horizon_tilt) / 2, 2), "horizon and verticals agree"
    if v * horizon_tilt > 0:                  # same direction: take the smaller, safer correction
        return (v if abs(v) < abs(horizon_tilt) else horizon_tilt), "horizon and verticals, conservative"
    return None, "horizon and verticals disagree"


def straighten(im, tilt):
    rot = im.rotate(-tilt, resample=Image.BICUBIC, expand=True)
    cw, ch = largest_inner_rect(im.width, im.height, tilt)
    x0, y0 = (rot.width - cw) // 2, (rot.height - ch) // 2
    return rot.crop((x0, y0, x0 + cw, y0 + ch))



# ---------------------------------------------------------------- files
RAW_EXT = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2"}


EDITED_SUFFIX = "_e"          # a finished photo is IMG_0402_e.jpg, so it is never mistaken for an original
STUDIO_TAG = "photo-studio"   # ...and carries EXIF Software "photo-studio <version>", which survives a rename


def outrel(rel):
    """Delivered files are JPEG named <name>_e.jpg (HEIC and PNG included)."""
    p = Path(rel)
    stem = p.stem if p.stem.endswith(EDITED_SUFFIX) else p.stem + EDITED_SUFFIX
    return str(p.with_name(stem + ".jpg"))


def own_name(name, rel, used):
    """name, or IMG_1_HEIC_e.jpg when another photo of the shoot already has IMG_1_e.jpg. used: names taken, lower case."""
    p, k = Path(name), 1
    base, tail = (p.stem[:-len(EDITED_SUFFIX)], EDITED_SUFFIX) if p.stem.endswith(EDITED_SUFFIX) else (p.stem, "")
    while name.lower() in used:
        name = str(p.with_name("%s_%s%s%s%s" % (base, Path(rel).suffix[1:].upper(), k if k > 1 else "", tail, p.suffix)))
        k += 1
    used.add(name.lower())
    return name


def is_studio_edit(p, exif=None):
    """True for a photo Photo Studio already finished: the _e name, the EXIF Software tag, or (before 0.14) the
    exact sRGB profile Photo Studio embeds (phones embed Display P3, cameras none)."""
    p = Path(p)
    if p.stem.lower().endswith(EDITED_SUFFIX):
        return True
    try:
        if str((exif or {}).get(0x0131) or "").startswith(STUDIO_TAG):
            return True
        with Image.open(p) as im:
            return im.format == "JPEG" and im.info.get("icc_profile") == srgb_icc_bytes
    except Exception:
        return False



def load(p):
    if Path(p).suffix.lower() in RAW_EXT:
        raise ValueError("RAW file without a JPEG: Photo Studio works on JPEGs")
    im = Image.open(p)
    exif = im.getexif()
    im = to_srgb(im)
    im = ImageOps.exif_transpose(im).convert("RGB")
    if exif is not None and len(exif):
        exif[0x0112] = 1                       # pixels are upright now
    return im, exif


def save(im, path, exif, version="", gps=True):
    kw = {"quality": 92, "icc_profile": srgb_icc_bytes}
    exif = exif if exif is not None else Image.Exif()
    exif[0x0131] = (STUDIO_TAG + " " + version).strip()     # Software: marks the file as finished by Photo Studio
    if not gps and 0x8825 in exif:                          # no place in the finished photo
        del exif[0x8825]
    kw["exif"] = exif.tobytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", **kw)



# ---------------------------------------------------------------- the one entry point
def crop_box(w, h, ar, focus=None):
    """Crop to an aspect ratio ("4:5", "1:1", "3:2", "16:9"; turned for portrait photos), as large as possible,
    placed on the subject: the face (focus, 0..1) centred across and a little above the middle. The page draws
    the same frame. Or {"ar", "b": [x, y, w, h]}, the frame as the user moved and sized it (fractions)."""
    if isinstance(ar, dict):                           # the frame the user moved and sized on the page
        if ar.get("b"):
            x, y, bw, bh = (min(max(float(v), 0.0), 1.0) for v in ar["b"])
            x0, y0 = int(round(x * w)), int(round(y * h))
            return x0, y0, min(w, x0 + max(1, int(round(bw * w)))), min(h, y0 + max(1, int(round(bh * h))))
        ar = ar.get("ar")
    if not ar or ar in ("orig", "free"):
        return None
    a, b = (float(x) for x in ar.split(":"))
    r = max(a, b) / min(a, b) if w >= h else min(a, b) / max(a, b)   # the frame follows the photo: 4:5 is tall on a
                                                                    # portrait photo, 5:4 on a landscape one
    cw, ch = (w, w / r) if w / h < r else (h * r, h)
    fx, fy = focus or (0.5, 0.5)
    x0 = min(max(fx * w - cw / 2, 0), w - cw)
    y0 = min(max(fy * h - ch * 0.42, 0), h - ch)
    return int(round(x0)), int(round(y0)), int(round(x0 + cw)), int(round(y0 + ch))


def render(im, look_id, adj=None, tilt=None, colour=None, crop=None, focus=None):
    """Render one photo. adj = the automatic corrections plan.py chose:
    dn (noise strength), ev, da/db (white balance shift, LAB), sky (bool). tilt = straighten angle.
    colour = the photo's own sliders from the review page (ADJ_KEYS, -100..100) and
    amt, the look's strength (0 = the photo with only the corrections and sliders, 100 = the full look).
    crop = an aspect ratio from the page (crop_box), placed on focus (the main face, 0..1).
    Float from the first stage to the last; rounded to 8-bit once, here, at the end."""
    adj, c = adj or {}, user_adjust(colour)
    look_id = OLD_LOOKS.get(look_id, look_id)
    mono = look_id == "hicontrast_bw"
    if adj.get("dn"):                                   # 1 development: noise first, on untouched pixels
        im, _ = denoise(im, adj["noise"])
    if tilt:                                            # 1.2 geometry
        im = straighten(im, tilt)
    box = crop_box(im.width, im.height, crop, focus)
    if box:
        im = im.crop(box)
    arr = np.asarray(im).astype(np.float32) / 255.0
    if not mono:                                        # 1.3 white balance
        arr = apply_wb(arr, adj)
    # 2 tone: Warmth first, then exposure and the sliders (the look sets black and white points inside).
    tone = _chain(*[fn(c[k]) if c.get(k) and not mono else None for k, fn in TONE[:WB_N]],
                  ev_hook(adj.get("ev")), *[fn(c[k]) if c.get(k) else None for k, fn in TONE[WB_N:]])
    sky = sky_hook(Image.fromarray((np.clip(arr, 0, 1) * 255 + 0.5).astype(np.uint8)), adj.get("sky"), mono)
    col = _chain(*[fn(c[k]) if c.get(k) and not mono else None for k, fn in COLOUR], sky)    # 3 colour
    if look_id in DT_STYLES:                            # 4 the look: darktable on the fixed photo
        base0 = col(tone(arr) if tone else arr) if col else (tone(arr) if tone else arr)
        out = dt_style(base0, look_id, noisy=bool(adj.get("dn")))
        if out is None:
            raise RuntimeError("darktable could not render the look %r (is darktable installed?)" % look_id)
    else:
        out = LOOKS[look_id][2](arr, ev=tone, colour=col)
    amt = c.get("amt", 100) / 100.0
    if amt < 1:
        base = col(tone(arr) if tone else arr) if col else (tone(arr) if tone else arr)
        if mono:
            base = np.repeat(base.mean(axis=2, keepdims=True), 3, axis=2)
        out = base * (1 - amt) + out * amt
    return Image.fromarray((np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8))
