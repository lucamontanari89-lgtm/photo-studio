#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cull_assist.py - the Cull step (photo-studio plugin): measure every photo, group them, build the Cull page.

It organises a cull, it never decides one: every check is a hint shown next to the photo, and the person
looking makes the call.

  scan       index a folder by capture time and measure each photo:
               not judged   screenshots, documents, photos with no camera data
               technical    blur, motion blur, shake risk, focus behind the face, noise, exposure,
                            blown highlights, accidental frames, a finger over the lens
               rule 1       crooked horizon, haze
               rule 2       eyes closed or half closed, a face cut by the frame, expression
               rule 3       the sun's height from time and place, golden and blue hour, harsh light
               rule 4       chapters, scenes (same subject, any framing), bursts, duplicates, edited copies
             writes index.json, report.csv, summary.txt, contact sheets and the Cull page.
  recommend  merge recommendations (the assistant's rec.json, or the scan's own picks) into the page.

JPEG only: a RAW file travels with the JPEG of the same name and is never opened.
Model files are downloaded once into <work>/models (or --models).
"""
import argparse, csv, re, datetime as dt, hashlib, io, json, math, shutil, sys, urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coach
import pipeline as PL
import studio as S_
__version__ = S_.VERSION
import cv2
from PIL import Image, ImageDraw, ImageFile, ImageFont, ImageOps
ImageFile.LOAD_TRUNCATED_IMAGES = True   # forwarded photos often lack the last bytes; the picture is whole

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pillow_heif = None

RAW_EXT = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2"}
IMG_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff"}
SIDE_EXT = {".xmp", ".aae"}
CLIP_EXT = {".mov", ".mp4"}        # a Live Photo's clip has its photo's name and travels with it; other videos stay put
MEDIA_EXT = RAW_EXT | IMG_EXT

# Starting thresholds, calibrated on test images only. Re-calibrate on the pilot folder.
T = dict(blur=0.002, soft=0.005, peak_blur=0.008, peak_soft=0.014, motion_aniso=0.72, noise=0.035, finger=0.06,
         blown=0.06, clipped=0.25, under_mean=0.20, under_p999=0.65, over_mean=0.78, over_p1=0.25,
         tilt_min=0.8, tilt_max=8.0, haze_dark=0.38, haze_contrast=0.11,
         ear_closed_abs=0.08, ear_closed_rel=0.45, ear_half_rel=0.65, blink_closed=0.55, blink_half=0.35, ear_shut=0.10,
         yaw_away=0.65, yaw_eyes=0.7,
         eye_blur=0.20, eye_soft=0.32,   # eye sharpness at full resolution (iris located), calibrated on the D: batch
         face_min=0.04, focus_ratio=0.06, doc_sat=0.10, bw_sat=0.025, entropy_accident=3.0,
         hard_light=0.5, harsh_elev=40, golden_elev=10, gps_jump_km=1.0,
         scene_sim=0.62, burst_ham=10, burst_sec=20, copy_ham=4)

URLS = {
    "face_landmarker.task": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
    "yunet_n_640_640.onnx": "https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/master/onnx/yunet_n_640_640.onnx",
    "mobilenetv2-12.onnx": "https://media.githubusercontent.com/media/onnx/models/main/validated/vision/classification/mobilenet/model/mobilenetv2-12.onnx",
    "synset.txt": "https://raw.githubusercontent.com/onnx/models/main/validated/vision/classification/synset.txt",
}

SHA256 = {
    "face_landmarker.task": "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    "mobilenetv2-12.onnx": "c0c3f76d93fa3fd6580652a45618618a220fced18babf65774ed169de0432ad5",
    "synset.txt": "acf75ef0abe89694b19056e0796401068b459c457baa30335f240c7692857355",
    "yunet_n_640_640.onnx": "25a606a145a5b6d7271ae138fbd00eba91dad8b83222ae3f2c7ecd0f4a7b0e31",
}

FLAGS = {  # code: (group, severity 2=strong 1=check 0=info, meaning)
    "SCREENSHOT": ("skip", 0, "screenshot / PNG - not photography, never judged"),
    "DOCUMENT": ("skip", 0, "photographed document - never judged"),
    "NO_EXIF": ("skip", 0, "no camera EXIF: scan, heirloom or forwarded copy - check before judging"),
    "UNREADABLE": ("skip", 0, "file could not be decoded"),
    "STUDIO_EDITED": ("skip", 0, "already finished by Photo Studio (_e name, EXIF tag or its colour profile)"),
    "BLUR": ("tech", 2, "out of focus across the whole frame"),
    "SOFT": ("tech", 1, "slightly soft"),
    "MOTION?": ("tech", 1, "directional blur: motion or shake (could be intentional)"),
    "SHAKE_RISK": ("tech", 0, "shutter slower than 1/focal length handheld"),
    "FOCUS_BEHIND": ("tech", 1, "main face soft while something else is sharp"),
    "NOISE": ("tech", 1, "visible noise / grain"),
    "UNDER": ("tech", 1, "underexposed (no real highlights)"),
    "OVER": ("tech", 1, "overexposed (no real shadows)"),
    "BLOWN": ("tech", 1, "large blown-out highlight area"),
    "CLIPPED": ("tech", 1, "large crushed-black area"),
    "ACCIDENT": ("tech", 2, "accidental frame (almost no content)"),
    "FINGER?": ("tech", 1, "dark/skin blurred blob in a corner - finger over lens?"),
    "TILT": ("r1", 1, "crooked horizon"),
    "HAZE": ("r1", 1, "hazy, low-contrast"),
    "EYES_CLOSED": ("r2", 2, "main subject's eyes closed"),
    "EYES_HALF": ("r2", 1, "main subject's eyes half closed"),
    "FACE_CUT": ("r2", 1, "face cut by the frame edge"),
    "HARSH": ("r3", 1, "sun high and hard shadows measured on the image"),
    "HARSH?": ("r3", 1, "hard shadows measured, no reliable time/place"),
    "DUP_EXACT": ("r4", 2, "identical file exists elsewhere in the scan"),
    "DUP_COPY": ("r4", 1, "same picture (re-saved/forwarded copy) exists elsewhere"),
    "EDITED_PAIR": ("r4", 0, "iPhone edited copy (IMG_E....) of another file"),
}
TAGS = {"GOLDEN": "golden hour", "BLUE": "blue hour", "NIGHT": "night", "SOFT_LIGHT": "sun high but light soft (shade/overcast)",
        "INDOOR": "indoor / no sky", "LOWKEY": "dark on purpose (low key)", "HIGHKEY": "bright on purpose (high key)",
        "BW": "black and white", "LOOKING_AWAY": "subject not facing camera", "LANDSCAPE": "landscape", "PEOPLE": "people",
        "FOOD": "food"}

LANDSCAPE_WORDS = ("alp", "valley", "lakeside", "seashore", "cliff", "promontory", "sandbar", "volcano", "geyser",
                   "breakwater", "dam", "pier", "boathouse", "coral reef", "dock", "beacon", "castle", "monastery",
                   "church", "palace", "bell cote", "suspension bridge", "viaduct", "steel arch bridge", "fountain")
FOOD_IDX = set(range(923, 970)) | {967, 968, 504, 809}   # food block, espresso, cup, coffee mug, soup bowl


# ---------------------------------------------------------------- small helpers
def fetch(models, name):
    """The model file, downloaded once. Used only if it is exactly the file the self-check was calibrated on."""
    dest = models / name
    good = lambda p: p.exists() and hashlib.sha256(p.read_bytes()).hexdigest() == SHA256[name]
    if not good(dest):
        models.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(".part")
        urllib.request.urlretrieve(URLS[name], part)
        if not good(part):
            part.unlink()
            raise ValueError("%s is not the expected file (download cut short or changed)" % name)
        part.replace(dest)
    return dest


def cmd_models(a):
    for name in URLS:
        try:
            fetch(Path(a.models), name)
        except Exception as e:
            print("warning: %s: %s. The scan still runs, with less to go on" % (name, e), file=sys.stderr)


def clip01(x):
    return float(min(1.0, max(0.0, x)))


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def ratio(v):
    try:
        return float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v)
    except Exception:
        return None


# ---------------------------------------------------------------- loading + EXIF
def load_preview(p, maxpx=1600):
    """Return (RGB PIL image <= maxpx, exif). JPEG only: a RAW on its own is reported, never decoded."""
    if p.suffix.lower() in RAW_EXT:
        raise ValueError("RAW file without a JPEG of the same name: Photo Studio works on JPEGs")
    im = Image.open(p)
    exif = im.getexif()
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((maxpx, maxpx))
    return im, exif


FULL_FRAME = ("5D", "6D", "1D", "EOS R5", "EOS R6", "EOS R8", "EOS R3", "EOS R ", "D7", "D8", "Z 6", "Z 7", "A7")


def exif_meta(exif):
    m = {}
    try:
        ifd0, sub = exif, exif.get_ifd(0x8769)
        m["make"] = str(ifd0.get(271) or "").strip("\x00 ")
        m["model"] = str(ifd0.get(272) or "").strip("\x00 ")
        m["exposure"] = ratio(sub.get(33434)) if sub.get(33434) else None
        m["fnumber"] = ratio(sub.get(33437)) if sub.get(33437) else None
        iso = sub.get(34855)
        m["iso"] = int(iso[0] if isinstance(iso, tuple) else iso) if iso else None
        m["focal"] = ratio(sub.get(37386)) if sub.get(37386) else None
        f35 = sub.get(41989)
        if not f35 and m["focal"] and m["make"]:
            crop = 1.0 if any(k in m["model"] for k in FULL_FRAME) else (1.6 if "canon" in m["make"].lower() else 1.5)
            f35 = m["focal"] * crop
        m["focal35"] = float(f35) if f35 else None
        m["flash"] = bool(int(sub.get(37385) or 0) & 1)
        m["offset"] = str(sub.get(36881) or "") or None
        gps = exif.get_ifd(0x8825)
        if gps and 2 in gps and 4 in gps:
            def deg(v, ref):
                d = ratio(v[0]) + ratio(v[1]) / 60 + ratio(v[2]) / 3600
                return -d if str(ref).upper() in ("S", "W") else d
            m["lat"], m["lon"] = round(deg(gps[2], gps.get(1, "N")), 5), round(deg(gps[4], gps.get(3, "E")), 5)
    except Exception:
        pass
    return m


NAME_TIME = (re.compile(r"(20\d\d)[-_]?(\d\d)[-_]?(\d\d)[-_ T]?(\d\d)[-_.]?(\d\d)[-_.]?(\d\d)"),   # PHOTO-2025-06-10-23-02-29, IMG_20250610_230229
             re.compile(r"(20\d\d)-?(\d\d)-?(\d\d)-WA"))                                                # IMG-20250610-WA0011 (day only)


def capture_time(p, exif):
    """When the photo was taken: EXIF; else the date in the file name (WhatsApp and Android exports keep it there
    when they strip EXIF); else the file's modified time."""
    try:
        s = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        if s:
            return dt.datetime.strptime(str(s)[:19], "%Y:%m:%d %H:%M:%S"), "exif"
    except Exception:
        pass
    for rx in NAME_TIME:
        m = rx.search(Path(p).name)
        if m:
            try:
                v = [int(x) for x in m.groups()] + [0] * (6 - len(m.groups()))
                return dt.datetime(*v), "filename"
            except ValueError:
                pass
    return dt.datetime.fromtimestamp(p.stat().st_mtime), "mtime"


def utc_offset_hours(t, offset, tz):
    if offset and len(offset) >= 6:
        try:
            return int(offset[:3]) + (1 if offset[0] != "-" else -1) * int(offset[4:6]) / 60
        except ValueError:
            pass
    try:
        from zoneinfo import ZoneInfo
        return t.replace(tzinfo=ZoneInfo(tz)).utcoffset().total_seconds() / 3600
    except Exception:                       # no zone in the photo and none in settings.json: the sun is not computed
        return None


def sun_elevation(t_utc, lat, lon):
    """NOAA approximation, degrees above the horizon."""
    hour = t_utc.hour + t_utc.minute / 60 + t_utc.second / 3600
    g = 2 * math.pi / 365 * (t_utc.timetuple().tm_yday - 1 + (hour - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    ha = math.radians((hour * 60 + eqt + 4 * lon) / 4 - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return 90 - math.degrees(math.acos(max(-1, min(1, cz))))


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def list_items(root, recursive):
    """One item per shot: the JPEG (or HEIC) is the photo; its RAW, sidecars and Live Photo clip travel with it."""
    files = root.rglob("*") if recursive else root.glob("*")
    shots = {}
    for f in files:
        if not f.is_file():
            continue
        rel = f.relative_to(root)
        if any(part.startswith(("_", ".")) for part in rel.parts[:-1]):
            continue                      # working folders are not photos
        if f.suffix.lower() in MEDIA_EXT | SIDE_EXT | CLIP_EXT:
            stem = f.stem.lower()
            if f.suffix.lower() in SIDE_EXT and Path(stem).suffix in MEDIA_EXT:
                stem = Path(stem).stem            # darktable's photo.jpg.xmp belongs to photo.jpg, like photo.xmp
            shots.setdefault((str(rel.parent), stem), []).append(rel)
    items = []
    for group in shots.values():
        media = [r for r in group if r.suffix.lower() in MEDIA_EXT]
        if not media:
            continue
        media.sort(key=lambda r: (r.suffix.lower() in RAW_EXT, r.name))   # the JPEG leads, its RAW follows
        items.append({"rel": media[0].as_posix(),
                      "companions": sorted(r.as_posix() for r in group if r != media[0])})
    return items


# ---------------------------------------------------------------- image measurements
def norm_sharp(gray, lap=None):
    lap = cv2.Laplacian(gray, cv2.CV_64F) if lap is None else lap
    return float(lap.var() / (gray.var() + 1e-6))


DIR_K2 = [np.array(k, np.float32) for k in (
    [[0, 0, 0], [-1, 2, -1], [0, 0, 0]], [[0, -1, 0], [0, 2, 0], [0, -1, 0]],
    [[-1, 0, 0], [0, 2, 0], [0, 0, -1]], [[0, 0, -1], [0, 2, 0], [-1, 0, 0]])]
DIR_K1 = [np.array(k, np.float32) for k in (
    [[0, 0, 0], [-1, 0, 1], [0, 0, 0]], [[0, -1, 0], [0, 0, 0], [0, 1, 0]],
    [[-1, 0, 0], [0, 0, 0], [0, 0, 1]], [[0, 0, -1], [0, 0, 0], [1, 0, 0]])]


def motion_aniso(gf):
    """Per direction, 2nd/1st derivative energy = sharpness along that direction, independent of how
    many edges run that way. Motion blur kills it along one direction only."""
    r = [cv2.filter2D(gf, -1, k2).var() / (cv2.filter2D(gf, -1, k1).var() + 1e-9) for k1, k2 in zip(DIR_K1, DIR_K2)]
    return 1 - min(r) / (max(r) + 1e-12)


def horizon_tilt(g):
    """Signed angle (deg) of the dominant long near-horizontal line, or None."""
    h, w = g.shape
    v = float(np.median(g))
    edges = cv2.Canny(cv2.GaussianBlur(g, (5, 5), 0), int(max(10, 0.66 * v)), int(min(255, 1.33 * v + 30)))
    lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=80, minLineLength=int(0.22 * w), maxLineGap=int(0.02 * w))
    if lines is None:
        return None, 0.0
    angs, lens = [], []
    for x1, y1, x2, y2 in lines[:, 0]:
        a = math.degrees(math.atan2(y2 - y1, x2 - x1))
        a = a - 180 if a > 90 else a + 180 if a < -90 else a
        if abs(a) < 12:
            angs.append(a)
            lens.append(math.hypot(x2 - x1, y2 - y1))
    if not angs or sum(lens) < 0.6 * w:
        return None, 0.0
    order = np.argsort(angs)
    cum = np.cumsum(np.array(lens)[order])
    med = float(np.array(angs)[order][np.searchsorted(cum, cum[-1] / 2)])
    agree = sum(l for a, l in zip(angs, lens) if abs(a - med) < 1.0) / sum(lens)
    return round(-med, 2), round(agree, 2)       # positive = horizon rises to the right


def haar_noise(gf):
    c = gf[: gf.shape[0] // 2 * 2, : gf.shape[1] // 2 * 2]
    hh = (c[0::2, 0::2] - c[0::2, 1::2] - c[1::2, 0::2] + c[1::2, 1::2]) / 2
    return float(np.median(np.abs(hh)) / 0.6745)


def measure(im):
    a = np.asarray(im)
    full_g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    s = 1024 / max(full_g.shape)
    g = cv2.resize(full_g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else full_g
    g = cv2.GaussianBlur(g, (3, 3), 0.8)        # keeps sensor noise from passing as detail
    gf = g.astype(np.float32) / 255
    lap = cv2.Laplacian(g, cv2.CV_64F)
    h, w = g.shape
    th, tw = max(1, h // 8), max(1, w // 8)
    tiles = np.array([lap[y * th:(y + 1) * th, x * tw:(x + 1) * tw].var() for y in range(8) for x in range(8)])
    gvar = g.var() + 1e-6
    hist = np.bincount(g.ravel(), minlength=256) / g.size
    small = cv2.resize(a, (512, int(512 * a.shape[0] / a.shape[1])), interpolation=cv2.INTER_AREA)
    sf = small.astype(np.float32) / 255
    lab = cv2.cvtColor(sf, cv2.COLOR_RGB2LAB)
    L, A, B = lab[..., 0] / 100, lab[..., 1], lab[..., 2]
    mx, mn = sf.max(2), sf.min(2)
    sat = np.where(mx > 1e-6, (mx - mn) / (mx + 1e-6), 0)
    dark = cv2.erode(mn, np.ones((15, 15), np.uint8))
    sh = small.shape[0]
    top = slice(0, max(1, sh // 4))
    sky = ((L[top] > 0.55) & (B[top] < -4)) | ((L[top] > 0.85) & (sat[top] < 0.12))
    mid = (L > 0.2) & (L < 0.9)
    chroma = np.sqrt(A ** 2 + B ** 2)
    neutral = chroma < 12
    p1, p2, p50, p98, p99, p999 = np.percentile(L, [1, 2, 50, 98, 99, 99.9])
    shad, high = float((L < 0.12).mean()), float((L > 0.88).mean())
    tilt, tilt_conf = horizon_tilt(g)
    cy, cx = full_g.shape[0] // 2, full_g.shape[1] // 2
    crop = full_g[max(0, cy - 400):cy + 400, max(0, cx - 400):cx + 400].astype(np.float32) / 255
    m = {"sharp": round(norm_sharp(g, lap), 5),
         "peak": round(float(np.percentile(tiles, 95) / gvar), 5),
         "aniso": round(motion_aniso(gf), 3),
         "noise": round(haar_noise(crop) / (crop.std() + 0.05), 4),
         "blown": round(float((g >= 250).mean()), 4),
         "crushed": round(float((g <= 5).mean()), 4),
         "mean": round(float(gf.mean()), 3), "p1": round(float(p1), 3), "p99": round(float(p99), 3), "p999": round(float(p999), 3),
         "entropy": round(float(-(hist[hist > 0] * np.log2(hist[hist > 0])).sum()), 2),
         "sat": round(float(sat.mean()), 4),
         "contrast": round(float(L.std()), 3),
         "haze": round(float(dark[sh * 3 // 10:].mean()), 3),
         "tilt": tilt, "tilt_conf": tilt_conf,
         "warmth": round(float(B[mid].mean()) if mid.any() else 0.0, 1),
         "cast": round(float(A[neutral & mid].mean()) if (neutral & mid).sum() > 500 else 0.0, 1),
         "sky": round(float(sky.mean()), 3),
         "blue_sky": round(float(((L[top] > 0.5) & (B[top] < -6) & (sat[top] > 0.15)).mean()), 3),
         "hard": round(clip01((p98 - p2 - 0.55) / 0.35) * clip01(min(shad, high) / 0.04), 3),
         "doc_white": round(float((L > 0.75).mean()), 3),
         "edge_density": round(float((np.abs(lap) > 40).mean()), 4)}
    m["finger"] = finger_check(lap, sf)
    return m


def finger_check(lap, sf, n=12):
    """Share of the frame covered by a smooth, skin-coloured or near-black blob touching a corner."""
    h, w = lap.shape
    det = np.array([[lap[y * h // n:(y + 1) * h // n, x * w // n:(x + 1) * w // n].var() for x in range(n)]
                    for y in range(n)])
    col = cv2.resize(sf, (n, n), interpolation=cv2.INTER_AREA)
    r, g, b = col[..., 0], col[..., 1], col[..., 2]
    skin = (r > g) & (g > b) & (r - b > 0.12) & (r > 0.25)
    mean_l = col.mean(2)
    ref = np.percentile(det, 75)
    if ref <= 0 or sf.mean() < 0.2:
        return 0.0
    mask = ((det < 0.03 * ref) & skin).astype(np.uint8)
    k, lab = cv2.connectedComponents(mask, connectivity=4)
    best = 0.0
    for c in range(1, k):
        comp = lab == c
        if comp[0, 0] or comp[0, -1] or comp[-1, 0] or comp[-1, -1]:
            best = max(best, float(comp.mean()))
    return round(best, 3) if best >= 0.04 else 0.0


def phash(im):
    g = np.asarray(im.convert("L").resize((32, 32), Image.BILINEAR), np.float32)
    d = cv2.dct(g)[:8, :8].ravel()[1:]
    return int("".join("1" if v > np.median(d) else "0" for v in d), 2)


def ham(a, b):
    return bin(a ^ b).count("1")


def layout(im):
    t = np.asarray(im.convert("L").resize((24, 24), Image.BILINEAR), np.float32).ravel()
    t = (t - t.mean()) / (t.std() + 1e-6)
    hsv = np.asarray(im.resize((64, 64)).convert("HSV"), np.float32).reshape(-1, 3)
    hist, _ = np.histogramdd(hsv, bins=(8, 3, 3), range=((0, 256),) * 3)
    return t / (np.linalg.norm(t) + 1e-6), np.sqrt(hist.ravel() / hist.sum())


# ---------------------------------------------------------------- models
class Scene:
    """MobileNetV2 (ImageNet) via onnxruntime: semantic embedding + top labels."""

    def __init__(self, models, mode):
        self.ok, self.note = False, ""
        if mode == "off":
            return
        try:
            import onnxruntime as ort
            self.sess = ort.InferenceSession(str(fetch(models, "mobilenetv2-12.onnx")), providers=["CPUExecutionProvider"])
            self.inp = self.sess.get_inputs()[0].name
            try:
                self.labels = [l.split(" ", 1)[1].split(",")[0] for l in
                               fetch(models, "synset.txt").read_text(encoding="utf-8").splitlines()]
            except Exception:
                self.labels = [str(i) for i in range(1000)]
            self.ok = True
        except Exception as e:
            self.note = "scene model unavailable (%s)" % str(e)[:90]

    def run(self, im):
        x = np.asarray(im.resize((224, 224), Image.BILINEAR), np.float32) / 255
        x = ((x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).transpose(2, 0, 1)[None].astype(np.float32)
        z = self.sess.run(None, {self.inp: x})[0][0].astype(np.float32)
        p = np.exp(z - z.max())
        p /= p.sum()
        top = np.argsort(-p)[:3]
        e = z - z.mean()
        return e / (np.linalg.norm(e) + 1e-6), [(self.labels[i], round(float(p[i]), 3)) for i in top], int(top[0])


# MediaPipe face-mesh landmark indices
EYE_R, EYE_L = (33, 133, 160, 144, 158, 153), (362, 263, 385, 380, 387, 373)


class Faces:
    """YuNet finds every face; MediaPipe landmarks on each face crop give eyes and expression."""

    def __init__(self, models, mode):
        self.det, self.mesh, self.kind, self.note = None, None, "none", ""
        if mode == "off":
            return
        try:
            self.det = cv2.FaceDetectorYN.create(str(fetch(models, "yunet_n_640_640.onnx")), "", (640, 640), 0.75, 0.3, 200)
            self.kind = "yunet"
        except Exception as e:
            self.note = "face detector unavailable (%s); " % str(e)[:80]
            return
        try:
            import mediapipe as mp
            self.mp = mp
            try:
                from mediapipe.tasks import python as mpp
                from mediapipe.tasks.python import vision
                opts = vision.FaceLandmarkerOptions(base_options=mpp.BaseOptions(
                    model_asset_path=str(fetch(models, "face_landmarker.task"))),
                    output_face_blendshapes=True, num_faces=1)
                self.mesh, self.kind = vision.FaceLandmarker.create_from_options(opts), "yunet+landmarker"
            except Exception as e:
                if not hasattr(mp, "solutions"):
                    raise
                self.note += "landmarker task unavailable (%s), using legacy face mesh; " % str(e)[:60]
                self.mesh = mp.solutions.face_mesh.FaceMesh(static_image_mode=True, max_num_faces=1, refine_landmarks=True)
                self.kind = "yunet+facemesh"
        except Exception as e:
            self.note += "no landmarks (%s): eyes/expression not measured" % str(e)[:60]

    def landmarks(self, crop):
        crop = np.ascontiguousarray(crop)
        if self.kind == "yunet+landmarker":
            r = self.mesh.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=crop))
            if not r.face_landmarks:
                return None, None
            bs = {c.category_name: c.score for c in r.face_blendshapes[0]} if r.face_blendshapes else None
            return r.face_landmarks[0], bs
        r = self.mesh.process(crop)
        if not r.multi_face_landmarks:
            return None, None
        return r.multi_face_landmarks[0].landmark, None

    def eye_focus(self, full, faces):
        """Sharpness of the eyes at full resolution, the way a person checks focus at 100%: locate both irises
        with the face mesh, scale so the eyes are 200 px apart, take the strongest fine edges (lashes, iris rim)
        relative to local contrast. Writes face['eye_sharp'] (the sharper eye) on up to two large faces."""
        if self.mesh is None:
            return
        a = np.ascontiguousarray(full)
        H, W = a.shape[:2]
        g = None
        for f in [x for x in faces if x["size"] >= 0.06][:2]:
            x, y, w, h = f["box"]
            m = 0.3
            x0, y0 = max(0, int((x - m * w) * W)), max(0, int((y - m * h) * H))
            x1, y1 = min(W, int((x + w * (1 + m)) * W)), min(H, int((y + h * (1 + m)) * H))
            crop = a[y0:y1, x0:x1]
            if min(crop.shape[:2]) < 64:
                continue
            k = min(1.0, 640 / max(crop.shape[:2]))
            small = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else crop
            lms, _ = self.landmarks(small)
            if lms is None or len(lms) < 474:
                continue
            pts = [(x0 + lms[i].x * crop.shape[1], y0 + lms[i].y * crop.shape[0]) for i in (468, 473)]
            mx, my = (pts[0][0] + pts[1][0]) / 2 / W, (pts[0][1] + pts[1][1]) / 2 / H
            if not (x <= mx <= x + w and y <= my <= y + h):
                continue        # the mesh found a neighbouring face inside the margin, not this one
            d = math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1])
            if d < 30:
                continue
            if g is None:
                g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY).astype(np.float32)
            best = None
            for ex, ey in pts:
                r = 0.45 * d
                p = g[max(0, int(ey - 0.6 * r)):int(ey + 0.6 * r), max(0, int(ex - r)):int(ex + r)]
                if p.size < 100:
                    continue
                if d > 200:
                    p = cv2.resize(p, None, fx=200 / d, fy=200 / d, interpolation=cv2.INTER_AREA)
                p = cv2.GaussianBlur(p, (0, 0), 0.7)
                v = float(np.percentile(np.abs(cv2.Laplacian(p, cv2.CV_32F)), 99.5) / (p.std() + 8))
                best = v if best is None else max(best, v)
            if best is not None:
                f["eye_sharp"] = round(best, 3)

    def analyse(self, im, gvar, peak):
        a = np.ascontiguousarray(np.asarray(im))
        H, W = a.shape[:2]
        out = []
        if self.det is None:
            return out
        self.det.setInputSize((W, H))
        _, dets = self.det.detect(cv2.cvtColor(a, cv2.COLOR_RGB2BGR))
        g = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
        for f in (dets if dets is not None else []):
            x, y, w, h = [float(v) for v in f[:4]]
            if h / H < 0.02:
                continue
            x0, y0, x1, y1 = max(0, int(x)), max(0, int(y)), min(W, int(x + w)), min(H, int(y + h))
            fc = cv2.GaussianBlur(g[y0:y1, x0:x1], (3, 3), 0.8) if y1 - y0 > 8 and x1 - x0 > 8 else g[y0:y1, x0:x1]
            face = {"box": [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)],
                    "size": round(h / H, 3), "conf": round(float(f[-1]), 2),
                    "focus": round(float(cv2.Laplacian(fc, cv2.CV_64F).var() / gvar / (peak + 1e-6)), 3) if fc.size > 400 else None,
                    "cut": bool(x < 0.01 * W or y < 0.005 * H or x + w > 0.99 * W or y + h > 0.995 * H)}
            if self.mesh is not None and h > 40:
                m = 0.35
                cx0, cy0 = max(0, int(x - m * w)), max(0, int(y - m * h))
                cx1, cy1 = min(W, int(x + w * (1 + m))), min(H, int(y + h * (1 + m)))
                crop = a[cy0:cy1, cx0:cx1]
                if min(crop.shape[:2]) < 192:
                    k = 192 / min(crop.shape[:2])
                    crop = cv2.resize(crop, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
                lms, bs = self.landmarks(crop)
                if lms is not None:
                    face.update(face_metrics(lms, bs, crop.shape[1], crop.shape[0], crop))
                elif face["conf"] < 0.9:
                    continue                 # landmarks failed and detector unsure: likely not a face
            out.append(face)
        return sorted(out, key=lambda f: -f["size"])


def face_metrics(lms, bs, cw, ch, crop=None):
    P = np.array([[p.x * cw, p.y * ch] for p in lms])
    dist = lambda i, j: float(np.linalg.norm(P[i] - P[j]))

    def ear(e):
        return (dist(e[2], e[3]) + dist(e[4], e[5])) / (2 * dist(e[0], e[1]) + 1e-6)
    fw, fh = dist(234, 454) + 1e-6, dist(10, 152) + 1e-6
    yaw = (dist(1, 234) - dist(1, 454)) / fw
    width = dist(61, 291) / fw
    lift = ((P[13, 1] + P[14, 1]) / 2 - (P[61, 1] + P[291, 1]) / 2) / fh
    mouth_open = dist(13, 14) / fh
    r = {"ear": round((ear(EYE_R) + ear(EYE_L)) / 2, 3), "ear_max": round(max(ear(EYE_R), ear(EYE_L)), 3),
         "yaw": round(yaw, 2), "mouth_open": round(mouth_open, 3)}
    if crop is not None:                         # sunglasses: eye area much darker than the cheeks
        g = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)

        def patch(idx, pad):
            q = P[list(idx)]
            x0, y0 = np.maximum(q.min(0) - pad, 0).astype(int)
            x1, y1 = np.minimum(q.max(0) + pad, [cw - 1, ch - 1]).astype(int)
            return g[y0:y1 + 1, x0:x1 + 1]
        eyes = np.concatenate([patch(EYE_R, 2).ravel(), patch(EYE_L, 2).ravel()])
        cheeks = np.concatenate([patch((50, 101, 118), 6).ravel(), patch((280, 330, 347), 6).ravel()])
        if eyes.size and cheeks.size:
            r["eye_dark"] = round(float(eyes.mean() / (cheeks.mean() + 1e-6)), 2)
            r["sunglasses"] = bool(r["eye_dark"] < 0.15)   # only very dark lenses; overlaps open eyes above this
    if bs:
        r["blink"] = round(min(bs.get("eyeBlinkLeft", 0), bs.get("eyeBlinkRight", 0)), 3)
        smile = (bs.get("mouthSmileLeft", 0) + bs.get("mouthSmileRight", 0)) / 2
        squint = (bs.get("cheekSquintLeft", 0) + bs.get("cheekSquintRight", 0)
                  + bs.get("eyeSquintLeft", 0) + bs.get("eyeSquintRight", 0)) / 4
        r["expr"] = round(smile + 0.5 * min(smile, squint) + 0.3 * bs.get("jawOpen", 0) * (smile > 0.3), 3)
    else:
        smile = clip01((width - 0.36) / 0.12) * 0.6 + clip01(lift * 10) * 0.4
        r["expr"] = round(smile + 0.3 * clip01(mouth_open / 0.12) * (smile > 0.3), 3)
    return r


# ---------------------------------------------------------------- per-photo flags
def classify(it, args):
    fl, tg = it["flags"], it["tags"]
    if "UNREADABLE" in fl:
        return
    m, ex = it, it["exif"]
    name = Path(it["rel"]).name.lower()
    if ex.get("studio"):
        fl.append("STUDIO_EDITED")                  # a finished photo came back (iCloud, a copy): not judged again
        it["scale"], it["expr"] = "-", 0
        return
    if name.endswith(".png") or name.startswith(("screenshot", "schermata")):
        fl.append("SCREENSHOT")
    elif m["sat"] < T["doc_sat"] and m["doc_white"] > 0.45 and m["edge_density"] > 0.003:
        fl.append("DOCUMENT")
    elif not ex.get("make") and it["time_src"] == "mtime":
        fl.append("NO_EXIF")
    if "SCREENSHOT" in fl or "DOCUMENT" in fl:
        it["scale"], it["expr"] = "-", 0
        return
    if m["sat"] < T["bw_sat"] and "DOCUMENT" not in fl:
        tg.append("BW")
    faces = [f for f in it["faces"] if f["size"] >= T["face_min"]]
    main = faces[0] if faces else None
    big = [f for f in faces if f["size"] >= 0.5 * faces[0]["size"]] if faces else []
    # technical
    if (m["entropy"] < T["entropy_accident"] and m["contrast"] < 0.03) or (m["peak"] < 0.004 and m["mean"] < 0.08):
        fl.append("ACCIDENT")
    if m["sharp"] < T["blur"] and m["peak"] < T["peak_blur"]:
        fl.append("BLUR")
    elif m["sharp"] < T["soft"] and m["peak"] < T["peak_soft"]:
        fl.append("SOFT")
    if (("BLUR" in fl or "SOFT" in fl) and m["aniso"] > T["motion_aniso"]):
        fl.append("MOTION?")
    if ex.get("exposure") and ex.get("focal35") and not ex.get("flash") and ex["exposure"] > 1.0 / ex["focal35"]:
        fl.append("SHAKE_RISK")
    if main and main.get("focus") is not None and main["size"] > 0.08 and main["focus"] < T["focus_ratio"] \
            and m["peak"] > 0.03 and "BLUR" not in fl:
        fl.append("FOCUS_BEHIND")
    # people: the eyes decide focus, not the whole frame (a blurred background is not a fault,
    # a soft eye is). Faces with closed eyes are not judged for focus.
    eyes = [f["eye_sharp"] for f in faces if f.get("eye_sharp") is not None and (f.get("ear") is None or f["ear"] >= 0.18)]
    if eyes:
        e = max(eyes)
        it["eye_sharp"] = round(e, 3)
        fl[:] = [x for x in fl if x not in ("BLUR", "SOFT", "MOTION?", "FOCUS_BEHIND")]
        if e < T["eye_blur"]:
            fl.append("FOCUS_BEHIND" if m["peak"] > 0.03 else "BLUR")
        elif e < T["eye_soft"]:
            fl.append("SOFT")
        if {"BLUR", "SOFT"} & set(fl) and m["aniso"] > T["motion_aniso"]:
            fl.append("MOTION?")
    if m["noise"] > T["noise"]:
        fl.append("NOISE")
    low_key = m["mean"] < T["under_mean"]
    if low_key and m["p999"] < T["under_p999"]:
        fl.append("UNDER")
    elif low_key:
        tg.append("LOWKEY")
    if m["mean"] > T["over_mean"] and m["p1"] > T["over_p1"]:
        fl.append("OVER")
    elif m["mean"] > T["over_mean"]:
        tg.append("HIGHKEY")
    if m["blown"] > T["blown"]:
        fl.append("BLOWN")
    if m["crushed"] > T["clipped"] and "UNDER" not in fl:
        fl.append("CLIPPED")
    if m["finger"] >= T["finger"]:
        fl.append("FINGER?")
    # rule 1 - landscapes / geometry
    if m["tilt"] is not None and m["tilt_conf"] >= 0.5 and T["tilt_min"] <= abs(m["tilt"]) <= T["tilt_max"] \
            and m.get("blue_sky", 0) > 0.2:
        fl.append("TILT")
    if m["haze"] > T["haze_dark"] and m["contrast"] < T["haze_contrast"] and m["mean"] < 0.75:
        fl.append("HAZE")
    # rule 2 - moment (eyes: absolute with blink scores here, relative-to-stack in eyes_pass)
    for f in big:
        b = f.get("blink")
        if b is None or abs(f.get("yaw", 0)) > T["yaw_eyes"]:
            continue
        if b > T["blink_closed"] or (b > T["blink_half"] and f.get("ear_max", 1) < T["ear_shut"]):
            fl.append("EYES_CLOSED")                # on shut eyes the score can stay middling: the gap settles it
            break
        if b > T["blink_half"] and not {"BLUR", "FOCUS_BEHIND"} & set(fl):   # a blurred face has no readable eyelids
            fl.append("EYES_HALF")
            break
    if main and main["cut"] and main["size"] > 0.08:
        fl.append("FACE_CUT")
    if main and abs(main.get("yaw", 0)) > T["yaw_away"]:
        tg.append("LOOKING_AWAY")
    it["expr"] = round(max([f.get("expr", 0) for f in big], default=0), 3)
    # rule 3 - light
    outdoor = m["sky"] > 0.2 or it.get("kind") == "LANDSCAPE"
    if it.get("sun") is not None and outdoor:
        e = it["sun"]
        if e < -6:
            tg.append("NIGHT")
        elif e < 0:
            tg.append("BLUE")
        elif e <= T["golden_elev"]:
            tg.append("GOLDEN")
        elif e >= T["harsh_elev"]:
            fl.append("HARSH") if m["hard"] >= T["hard_light"] else tg.append("SOFT_LIGHT")
    elif outdoor and m["hard"] >= T["hard_light"]:
        fl.append("HARSH?")
    elif not outdoor:
        tg.append("INDOOR")
    # scale (rule 4 variety)
    if main and main["size"] >= 0.30:
        it["scale"] = "close"
    elif main and main["size"] >= 0.10:
        it["scale"] = "medium"
    elif m["peak"] > 6 * max(m["sharp"], 1e-4) and not faces and m["sky"] < 0.1:
        it["scale"] = "detail"
    else:
        it["scale"] = "wide"
    if not faces and it.get("kind") is None and m["sky"] > 0.25 and m["tilt"] is not None:
        it["kind"] = "LANDSCAPE"
    if faces:
        tg.append("PEOPLE")
    if it.get("kind") in ("LANDSCAPE", "FOOD"):
        tg.append(it["kind"])


def rank(it):
    """Technical score used only to sort frames inside a stack; with reasons."""
    fl, why = set(it["flags"]), []
    faces = [f for f in it["faces"] if f["size"] >= T["face_min"]]
    if it.get("eye_sharp") is not None:
        s = math.log10(min(max(it["eye_sharp"], 1e-2), 1.5)) * 1.2
        why.append("eyes %.2f" % it["eye_sharp"])
    elif faces and faces[0].get("focus") is not None:
        s = math.log10(min(max(faces[0]["focus"], 1e-3), 1.5)) * 0.8
        why.append("face focus %.2f" % faces[0]["focus"])
    else:
        s = math.log10(max(it["peak"], 1e-5))
    s += 0.6 * it["expr"]
    if it["expr"] > 0.4:
        why.append("expression %.2f" % it["expr"])
    for code, pen in (("BLUR", 2), ("ACCIDENT", 3), ("EYES_CLOSED", 2), ("EYES_HALF", 0.8), ("SOFT", 0.4),
                      ("MOTION?", 0.3), ("FOCUS_BEHIND", 0.8), ("FACE_CUT", 0.4), ("TILT", 0.3), ("HAZE", 0.3),
                      ("HARSH", 0.3), ("HARSH?", 0.15), ("UNDER", 0.3), ("OVER", 0.3), ("BLOWN", 0.3),
                      ("NOISE", 0.6), ("FINGER?", 0.6), ("DUP_EXACT", 1), ("DUP_COPY", 0.5)):
        if code in fl:
            s -= pen
    if "GOLDEN" in it["tags"]:
        s += 0.25
        why.append("golden hour")
    if not fl & {code for code, v in FLAGS.items() if v[0] != "skip" and v[1] > 0}:
        why.append("no technical flags")
    it["q"], it["why"] = round(s, 3), why


# ---------------------------------------------------------------- grouping
def similarity(x, y):
    lay = 0.5 * max(0.0, float(x["lay"][0] @ y["lay"][0])) + 0.5 * float(x["lay"][1] @ y["lay"][1])
    if x.get("sem") is None or y.get("sem") is None:
        return lay
    return 0.6 * max(0.0, float(x["sem"] @ y["sem"])) + 0.4 * lay


def group(items, emb, args):
    from scipy.cluster.hierarchy import fcluster, linkage
    chapter, last_gps = -1, None
    for k, it in enumerate(items):
        t = dt.datetime.fromisoformat(it["time"])
        gps = (it["exif"].get("lat"), it["exif"].get("lon")) if it["exif"].get("lat") is not None else None
        new = k == 0 or (t - dt.datetime.fromisoformat(items[k - 1]["time"])).total_seconds() > args.gap_min * 60
        if gps and last_gps and km(gps, last_gps) > T["gps_jump_km"]:
            new = True
        chapter += new
        last_gps = gps or last_gps
        it["chapter"] = chapter
    stack = 0
    for c in sorted({it["chapter"] for it in items}):
        idx = [k for k, it in enumerate(items) if it["chapter"] == c]
        ok = [k for k in idx if emb[k] is not None and not set(items[k]["flags"]) & {"SCREENSHOT", "DOCUMENT"}]
        labels = {}
        if len(ok) > 1:
            n = len(ok)
            dist = [1 - similarity(emb[ok[i]], emb[ok[j]]) for i in range(n) for j in range(i + 1, n)]
            cl = fcluster(linkage(np.clip(dist, 0, None), "average"), 1 - args.sim, "distance")
            labels = {k: int(l) for k, l in zip(ok, cl)}
        seen = {}
        for k in idx:
            key = labels.get(k, ("solo", k))
            if key not in seen:
                seen[key] = stack
                stack += 1
            items[k]["stack"] = seen[key]
    # bursts: near-identical consecutive frames inside a stack
    burst, prev = -1, None
    for k, it in enumerate(items):
        p = items[k - 1] if k else None
        same = (p is not None and p["stack"] == it["stack"] and emb[k] and emb[k - 1]
                and ham(emb[k]["ph"], emb[k - 1]["ph"]) <= T["burst_ham"]
                and (dt.datetime.fromisoformat(it["time"]) - dt.datetime.fromisoformat(p["time"])).total_seconds() <= T["burst_sec"])
        burst += not same
        it["burst"] = burst
    # copies across the whole scan
    by_sha = {}
    for it in items:
        by_sha.setdefault(it.get("sha1"), []).append(it)
    for sha, grp in by_sha.items():
        if sha and len(grp) > 1:
            grp.sort(key=lambda it: (any(k in it["rel"].lower() for k in ("copy", "copia", "(1)", "(2)", "whatsapp")),
                                     len(Path(it["rel"]).name), it["rel"]))
            for it in grp[1:]:
                it["flags"].append("DUP_EXACT")
                it["dup_of"] = grp[0]["i"]
    def copyish(x):
        n = Path(x["rel"]).name.lower()
        return (any(k in n for k in ("copy", "copia", "(1)", "(2)", "whatsapp", "-wa")), -x.get("bytes", 0))
    for k, it in enumerate(items):
        if emb[k] is None or "DUP_EXACT" in it["flags"]:
            continue
        for j in range(k):
            o = items[j]
            if emb[j] is None or "DUP_EXACT" in o["flags"] or "DUP_COPY" in o["flags"]:
                continue
            if (o["chapter"] != it["chapter"] or o["time"] == it["time"]) and ham(emb[k]["ph"], emb[j]["ph"]) <= T["copy_ham"]:
                dup, orig = (it, o) if copyish(it) >= copyish(o) else (o, it)
                dup["flags"].append("DUP_COPY")
                dup["dup_of"] = orig["i"]
                break
    stems = {(str(Path(it["rel"]).parent), Path(it["rel"]).stem.upper()): it for it in items}
    for it in items:
        st = Path(it["rel"]).stem.upper()
        if st.startswith("IMG_E"):
            orig = stems.get((str(Path(it["rel"]).parent), "IMG_" + st[5:]))
            if orig:
                it["flags"].append("EDITED_PAIR")
                it["dup_of"] = orig["i"]


def eyes_pass(items):
    """Without blink scores, eye opening varies a lot between people: compare each face with the same
    face (nearest box) in the other frames of its stack. Absolute check only for clearly shut eyes."""
    stacks = {}
    for it in items:
        stacks.setdefault(it["stack"], []).append(it)
    for mem in stacks.values():
        for it in mem:
            if {"SCREENSHOT", "DOCUMENT", "UNREADABLE"} & set(it["flags"]) or {"EYES_CLOSED", "EYES_HALF"} & set(it["flags"]):
                continue
            faces = [f for f in it["faces"] if f["size"] >= T["face_min"] and f.get("ear") is not None
                     and f.get("blink") is None and abs(f.get("yaw", 0)) <= T["yaw_eyes"] and not f.get("sunglasses")]
            if not faces:
                continue
            big = [f for f in faces if f["size"] >= 0.5 * faces[0]["size"]]
            for f in big:
                cx, cy = f["box"][0] + f["box"][2] / 2, f["box"][1] + f["box"][3] / 2
                ref = [f["ear"]]
                for o in mem:
                    if o is it:
                        continue
                    # a reference must be a plausible, frontal, similar-size measurement of the same face
                    cand = [g for g in o["faces"] if g.get("ear") is not None and g["ear"] <= 0.45
                            and abs(g.get("yaw", 0)) <= 0.35 and not g.get("sunglasses")
                            and 0.6 <= g["size"] / f["size"] <= 1.7]
                    if cand:
                        g = min(cand, key=lambda g: abs(g["box"][0] + g["box"][2] / 2 - cx) + abs(g["box"][1] + g["box"][3] / 2 - cy))
                        if abs(g["box"][0] + g["box"][2] / 2 - cx) + abs(g["box"][1] + g["box"][3] / 2 - cy) < 0.25:
                            ref.append(g["ear"])
                f["ear_ref"] = round(max(ref), 3)
                smiling = f.get("expr", 0) > 0.5          # a laughing squint is the moment, not a defect
                k_closed, k_half = (0.3, 0.45) if smiling else (T["ear_closed_rel"], T["ear_half_rel"])
                if f.get("ear_max", 1) < T["ear_closed_abs"] or (len(ref) > 1 and f["ear"] < k_closed * max(ref)):
                    it["flags"].append("EYES_CLOSED")
                    break
                if len(ref) > 1 and f["ear"] < k_half * max(ref):
                    it["flags"].append("EYES_HALF")
                    break


def finalize(items):
    stacks = {}
    for it in items:
        rank(it)
        stacks.setdefault(it["stack"], []).append(it)
    for members in stacks.values():
        judgeable = [m for m in members if not {"SCREENSHOT", "DOCUMENT", "NO_EXIF", "UNREADABLE"} & set(m["flags"])]
        top = max(judgeable, key=lambda m: m["q"]) if judgeable else None
        nb = len({m["burst"] for m in members})
        for m in members:
            m["stack_size"], m["stack_bursts"] = len(members), nb
            m["pick"] = len(members) > 1 and m is top
            fl = set(m["flags"])
            m["stars"] = (0 if m not in judgeable else 1 if fl & {"BLUR", "ACCIDENT", "EYES_CLOSED", "DUP_EXACT"}
                          else 4 if m["pick"] else 3 if len(members) == 1 else 2)
        sharp = [m for m in members if m.get("eye_sharp") is not None]
        if sharp:
            best = max(sharp, key=lambda m: m["eye_sharp"])
            for m in sharp:
                if m is not best and best["eye_sharp"] >= T["eye_soft"] and m["eye_sharp"] < 0.67 * best["eye_sharp"]:
                    m["sharper_in_stack"] = best.get("i")
    by_i = {it.get("i"): it for it in items}
    for it in items:
        it["coach"] = coach.advise(it, by_i)


def chapter_summary(items):
    out = []
    for c in sorted({it["chapter"] for it in items}):
        mem = [it for it in items if it["chapter"] == c]
        scales = {}
        for it in mem:
            scales[it.get("scale", "?")] = scales.get(it.get("scale", "?"), 0) + 1
        light = {}
        for it in mem:
            for t in ("GOLDEN", "BLUE", "NIGHT", "SOFT_LIGHT", "INDOOR"):
                if t in it["tags"]:
                    light[t] = light.get(t, 0) + 1
            for f in ("HARSH", "HARSH?"):
                if f in it["flags"]:
                    light[f] = light.get(f, 0) + 1
        out.append({"chapter": c, "start": mem[0]["time"], "end": mem[-1]["time"], "frames": len(mem),
                    "scenes": len({it["stack"] for it in mem}), "bursts": len({it["burst"] for it in mem}),
                    "scales": scales, "light": light})
    return out


# ---------------------------------------------------------------- outputs
PALETTE = [(230, 80, 60), (60, 140, 230), (80, 180, 90), (220, 170, 40), (160, 90, 210),
           (40, 180, 180), (230, 110, 170), (130, 130, 60)]


def label_lines(it):
    a = "#%d %s %s" % (it["i"], it["time"][11:16], Path(it["rel"]).name[:16])
    b = ("s%d " % it["stack"] if it.get("stack_size", 1) > 1 else "") + " ".join(it["flags"])
    c = " ".join(t for t in it["tags"] if t in ("GOLDEN", "BLUE", "LOWKEY", "HIGHKEY", "BW", "SOFT_LIGHT")) + \
        ("  PICK?" if it.get("pick") else "")
    return a, b, c


def contact_sheets(items, thumbs, out, cols=8, rows=8, cw=240, ih=180, lh=60):
    out.mkdir(parents=True, exist_ok=True)
    f1, f2 = font(13), font(12)
    for s in range(0, len(items), cols * rows):
        page = items[s:s + cols * rows]
        sheet = Image.new("RGB", (cols * cw, math.ceil(len(page) / cols) * (ih + lh)), (24, 24, 24))
        d = ImageDraw.Draw(sheet)
        for n, it in enumerate(page):
            x, y = (n % cols) * cw, (n // cols) * (ih + lh)
            t = thumbs.get(it["i"])
            if t is not None:
                t = t.copy()
                t.thumbnail((cw - 8, ih - 6))
                sheet.paste(t, (x + (cw - t.width) // 2, y + 3 + (ih - 6 - t.height) // 2))
            if it.get("stack_size", 1) > 1:
                d.rectangle([x + 1, y + ih, x + cw - 2, y + ih + 3], fill=PALETTE[it["stack"] % len(PALETTE)])
            a, b, c = label_lines(it)
            d.text((x + 4, y + ih + 6), a, fill=(235, 235, 235), font=f1)
            d.text((x + 4, y + ih + 24), b[:38], fill=(255, 120, 90), font=f2)
            d.text((x + 4, y + ih + 40), c[:38], fill=(150, 210, 150), font=f2)
        sheet.save(out / ("sheet_%03d.jpg" % (s // (cols * rows) + 1)), quality=86)


def stack_sheets(items, thumbs, faces_img, out, per_sheet=6, tw=380, th=260, fh=110):
    """One row per multi-frame stack: frames side by side, main-face crop under each."""
    stacks = {}
    for it in items:
        stacks.setdefault(it["stack"], []).append(it)
    multi = [m for m in stacks.values() if len(m) > 1]
    f1, f2 = font(14), font(12)
    for s in range(0, len(multi), per_sheet):
        rows = multi[s:s + per_sheet]
        cols = min(8, max(len(r) for r in rows))
        rh = 28 + th + fh + 52
        sheet = Image.new("RGB", (cols * tw, len(rows) * rh), (22, 22, 22))
        d = ImageDraw.Draw(sheet)
        for r, mem in enumerate(rows):
            y0 = r * rh
            d.text((6, y0 + 6), "Stack s%d - chapter %d - %d frames, %d bursts" % (
                mem[0]["stack"], mem[0]["chapter"] + 1, len(mem), mem[0]["stack_bursts"]), fill=(230, 200, 90), font=f1)
            for c, it in enumerate(mem[:cols]):
                x = c * tw
                t = thumbs.get(it["i"])
                if t is not None:
                    t = t.copy()
                    t.thumbnail((tw - 10, th - 6))
                    sheet.paste(t, (x + (tw - t.width) // 2, y0 + 28 + (th - t.height) // 2))
                fc = faces_img.get(it["i"])
                if fc is not None:
                    fc = fc.copy()
                    fc.thumbnail((fh, fh))
                    sheet.paste(fc, (x + (tw - fc.width) // 2, y0 + 28 + th + 2))
                a, b, cc = label_lines(it)
                d.text((x + 6, y0 + 28 + th + fh + 6), a, fill=(235, 235, 235), font=f2)
                d.text((x + 6, y0 + 28 + th + fh + 22), (b + "  b%d" % it["burst"])[:52], fill=(255, 120, 90), font=f2)
                d.text((x + 6, y0 + 28 + th + fh + 36), cc[:52], fill=(150, 210, 150), font=f2)
        sheet.save(out / ("stacks_%03d.jpg" % (s // per_sheet + 1)), quality=86)


GRID_PX, VIEW_PX = 420, 1100       # grid thumbnails in the page; the large view reads the real photo from the folder
BROWSER_EXT = {".jpg", ".jpeg", ".png"}   # what a browser can show; other formats get a larger preview in the page


def _uri(im, size, q=72, blur=False):
    import base64
    im = im.copy()
    im.thumbnail((size, size))
    if blur:                                              # documents: unreadable in the page, by construction
        im = im.resize((max(1, im.width // 24), max(1, im.height // 24))).resize(im.size)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def is_private(it):
    """A photographed document (the scan's flag, or Claude's "private" mark in rec.json): blurred on every page."""
    return bool(it.get("private")) or "DOCUMENT" in it.get("flags", [])


def write_page(work, meta, thumbs, faces_img, pages):
    """The Cull page, one file: small thumbnails inside, the large view reads the real photo from the connected
    folder. Written to work/cull.html and, with pages, to '<pages>/1 Cull.html' (+ cover.jpg and the home page)."""
    th, big, tf = {}, {}, {}
    for it in meta["items"]:
        im = thumbs.get(it["i"])
        if im is None:
            continue
        priv = is_private(it)
        th[it["i"]] = _uri(im, GRID_PX, 70, blur=priv)
        if not priv and Path(it["rel"]).suffix.lower() not in BROWSER_EXT:
            big[it["i"]] = _uri(im, VIEW_PX, 74)
        if it["i"] in faces_img and not priv:
            tf[it["i"]] = _uri(faces_img[it["i"]], 200, 78)
    data = dict(meta, paths=S_.paths(meta["paths"]["shoot"]), sidecars=bool(S_.settings(Path(work).resolve().parents[2]).get("sidecars")))   # settings.json of this studio
    html = S_.page("cull.html", data, {"__THUMBS__": json.dumps(th), "__BIG__": json.dumps(big), "__FACES__": json.dumps(tf)},
                   assistant=S_.who(Path(work).resolve().parents[2]))
    (work / "cull.html").write_text(html, encoding="utf-8")
    if not pages:
        return
    pg = Path(pages).resolve()
    pg.mkdir(parents=True, exist_ok=True)
    shutil.copy2(work / "cull.html", pg / "1 Cull.html")
    best = max((it for it in meta["items"] if it["i"] in thumbs and not is_private(it) and it.get("rec") != "discard"),
               key=lambda it: (it.get("rec") == "keep", it.get("q") or 0), default=None)
    if best is not None and not (pg / "2 Edit.html").exists():
        S_.write_cover(pg, thumbs[best["i"]])
    S_.write_studio_home(pg.parent.parent)
    print("  page -> %s" % (pg / "1 Cull.html"))


def studio_args(a):
    """--studio DIR --shoot NAME: work and pages go to DIR/9 Studio files/NAME; place and time zone come from the
    owner's settings.json unless given on the command line."""
    w, pg = S_.local_dirs(a.studio, a.shoot)
    a.out, a.pages = a.out or str(w), getattr(a, "pages", None) or str(pg)
    made = S_.ensure_user_files(a.studio)
    if made:
        print("first run: wrote %s in '9 Studio files' (commit them to the studio folder)" % ", ".join(made))
    st = S_.settings(a.studio)
    if a.home is None:
        a.home = ",".join(str(v) for v in st["home"]) if st.get("home") else ""
    if a.tz is None:
        a.tz = st.get("timezone") or ""


def _jpeg(im):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    return b.getvalue()


def _cache_key(a):
    return [__version__, a.faces, a.scene, a.home, a.tz]          # change any of these and everything is re-measured


def load_cache(work, a):
    """Faster re-scans: what each photo measured, keyed by its content (sha1), kept in the work folder.
    Photos added to the inbox later are the only ones measured again."""
    import pickle
    p = work / "scan_cache.pkl"
    try:
        c = pickle.loads(p.read_bytes())
        return c["photos"] if c.get("key") == _cache_key(a) else {}
    except Exception:
        return {}


def save_cache(work, a, photos):
    import pickle
    (work / "scan_cache.pkl").write_bytes(pickle.dumps({"key": _cache_key(a), "photos": photos}))


def cmd_scan(a):
    S_.use(a.studio, a.assistant)
    S_.ask_first(a.studio, a.sample)
    studio_args(a)
    root = Path(a.folder).resolve()
    work = Path(a.out).resolve()
    (work / "thumbs").mkdir(parents=True, exist_ok=True)
    (work / "sheets").mkdir(parents=True, exist_ok=True)
    models = Path(a.models).resolve() if a.models else work / "models"
    home = [float(v) for v in a.home.split(",")] if a.home else None
    items = list_items(root, a.recursive)
    print("found %d shots in %s" % (len(items), root))
    faces = Faces(models, a.faces)
    scene = Scene(models, a.scene)
    print("faces: %s %s| scene model: %s %s" % (faces.kind, faces.note, "on" if scene.ok else "off", scene.note))
    data = {}
    cache = load_cache(work, a)
    fresh, reused = {}, 0
    for n, it in enumerate(items):
        p = root / it["rel"]
        it["flags"], it["tags"] = [], []
        try:
            raw_bytes = p.read_bytes()
            it["sha1"], it["bytes"] = hashlib.sha1(raw_bytes).hexdigest(), len(raw_bytes)
            hit = cache.get(it["sha1"])
            if hit:                                       # measured on an earlier run: same file, same tools
                fields, e, th, fc = hit
                it.update(fields)
                data[it["rel"]] = (e, Image.open(io.BytesIO(th)), Image.open(io.BytesIO(fc)) if fc else None)
                fresh[it["sha1"]] = hit
                reused += 1
                continue
            im, exif = load_preview(p)
            t, src = capture_time(p, exif)
            it["exif"] = exif_meta(exif)
            it["exif"]["studio"] = PL.is_studio_edit(p, exif)
            it.update(measure(im))
            gvar = float(cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2GRAY).astype(np.float64).var()) + 1e-6
            it["faces"] = faces.analyse(im, gvar, it["peak"] * gvar / gvar)
            if any(f["size"] >= 0.06 for f in it["faces"]):
                full, _ = load_preview(p, maxpx=100000)          # focus is judged on the eyes at 100%
                faces.eye_focus(np.asarray(full), it["faces"])
            e = {"lay": layout(im), "ph": phash(im), "sem": None}
            if scene.ok:
                e["sem"], it["labels"], top = scene.run(im)
                lab = it["labels"][0][0].lower()
                it["kind"] = ("LANDSCAPE" if any(w in lab for w in LANDSCAPE_WORDS)
                              else "FOOD" if top in FOOD_IDX else None)
            th = im.copy()
            th.thumbnail((800, 800))
            fc = None
            if it["faces"]:
                x, y, w, h = it["faces"][0]["box"]
                W, H = im.size
                m = 0.25
                fc = im.crop((max(0, int((x - m * w) * W)), max(0, int((y - m * h) * H)),
                              min(W, int((x + w * (1 + m)) * W)), min(H, int((y + h * (1 + m)) * H))))
                fc.thumbnail((240, 240))
            data[it["rel"]] = (e, th, fc)
        except Exception as ex_:
            t, src = dt.datetime.fromtimestamp(p.stat().st_mtime), "mtime"
            it.update({"sharp": 0, "peak": 0, "faces": [], "exif": {}, "error": str(ex_)[:160]})
            it["flags"].append("UNREADABLE")
            data[it["rel"]] = (None, None, None)
        it["time"], it["time_src"] = t.isoformat(timespec="seconds"), src
        loc = (it["exif"].get("lat"), it["exif"].get("lon")) if it["exif"].get("lat") is not None else home
        if loc and src == "exif":
            off = utc_offset_hours(t, it["exif"].get("offset"), a.tz)
            if off is not None:
                it["sun"] = round(sun_elevation(t - dt.timedelta(hours=off), loc[0], loc[1]), 1)
                it["sun_src"] = "gps" if it["exif"].get("lat") is not None else "home"
        e, th, fc = data[it["rel"]]
        if th is not None and "UNREADABLE" not in it["flags"]:
            fresh[it["sha1"]] = ({k: v for k, v in it.items() if k not in ("rel", "companions", "flags", "tags")}, e,
                                 _jpeg(th), _jpeg(fc) if fc is not None else None)
        if (n + 1) % 25 == 0:
            print("  %d/%d" % (n + 1, len(items)))
    save_cache(work, a, fresh)
    if reused:
        print("  %d photos already measured on an earlier run, %d new" % (reused, len(items) - reused))
    items.sort(key=lambda it: (it["time"], it["rel"]))
    thumbs, faces_img = {}, {}
    for i, it in enumerate(items):
        it["i"] = i
        _, th, fc = data[it["rel"]]
        if th is not None:
            thumbs[i] = th
            th.save(work / "thumbs" / ("%d.jpg" % i), quality=80)
        if fc is not None:
            faces_img[i] = fc
            fc.save(work / "thumbs" / ("f%d.jpg" % i), quality=85)
        it["has_face"] = fc is not None
    for it in items:
        if "UNREADABLE" not in it["flags"]:
            classify(it, a)
        else:
            it["expr"] = 0
    emb = [data[it["rel"]][0] for it in items]
    group(items, emb, a)
    eyes_pass(items)
    finalize(items)
    chapters = chapter_summary(items)
    sem = np.stack([e["sem"] if e and e["sem"] is not None else np.zeros(1000, np.float32) for e in emb]) if items else None
    if sem is not None:
        np.savez_compressed(work / "embeddings.npz", rel=[it["rel"] for it in items], sem=sem)
    meta = {"root": str(root), "created": dt.datetime.now().isoformat(timespec="seconds"), "version": 2, "tools": __version__,
            "faces_backend": faces.kind, "scene_model": scene.ok, "thresholds": T, "gap_min": a.gap_min, "sim": a.sim,
            "flag_defs": FLAGS, "tag_defs": TAGS, "chapters": chapters, "items": items, "paths": S_.paths(a.shoot)}
    meta["title"] = a.shoot
    if a.sample:
        meta["sample"] = True
    meta["lesson"] = coach.lesson(items)                # one thing to do differently next time
    (work / "index.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    cols = ["i", "rel", "time", "time_src", "chapter", "stack", "stack_size", "burst", "stars", "pick", "q", "flags", "tags",
            "scale", "kind", "sun", "sharp", "peak", "aniso", "noise", "mean", "p1", "p99", "blown", "crushed", "entropy",
            "sat", "contrast", "haze", "tilt", "tilt_conf", "warmth", "sky", "hard", "expr", "n_faces", "labels", "why"]
    with open(work / "report.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for it in items:
            row = dict(it, flags=" ".join(it["flags"]), tags=" ".join(it["tags"]), n_faces=len(it["faces"]),
                       labels="; ".join(l for l, _ in it.get("labels", [])), why="; ".join(it.get("why", [])))
            w.writerow([row.get(c, "") for c in cols])
    contact_sheets(items, thumbs, work / "sheets")
    stack_sheets(items, thumbs, faces_img, work / "sheets")
    write_page(work, meta, thumbs, faces_img, a.pages)
    cnt = {}
    for it in items:
        for f in it["flags"]:
            cnt[f] = cnt.get(f, 0) + 1
    lines = ["%d shots, %d chapters, %d scenes (%d with more than one frame), %d distinct moments" % (
        len(items), len(chapters), len({it["stack"] for it in items}),
        len({it["stack"] for it in items if it["stack_size"] > 1}), len({it["burst"] for it in items}))]
    for g, name in (("skip", "SKIP"), ("tech", "TECHNICAL"), ("r1", "RULE 1 landscape"), ("r2", "RULE 2 moment"),
                    ("r3", "RULE 3 light"), ("r4", "RULE 4 narrative")):
        part = ["%s %d" % (f, cnt[f]) for f in FLAGS if FLAGS[f][0] == g and f in cnt]
        lines.append("%-17s %s" % (name, ", ".join(part) or "-"))
    for c in chapters:
        lines.append("chapter %d %s-%s: %d frames, %d scenes | %s | %s" % (
            c["chapter"] + 1, c["start"][5:16].replace("T", " "), c["end"][11:16], c["frames"], c["scenes"],
            ", ".join("%s %d" % kv for kv in c["scales"].items()), ", ".join("%s %d" % kv for kv in c["light"].items())))
    (work / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print("-> %s" % work)


def auto_recommendations(items):
    """Picks from the scan alone. The best frame of each scene is kept unless something serious is wrong with it;
    the other frames are discarded with the reason; a photo alone in its scene is kept when nothing serious is
    wrong. Screenshots and documents are records. Claude's review replaces these (recommend --rec)."""
    by_stack = {}
    for it in items:
        by_stack.setdefault(it.get("stack"), []).append(it)
    hard = {"BLUR", "ACCIDENT", "EYES_CLOSED", "DUP_EXACT", "UNREADABLE"}
    rec = {}
    for members in by_stack.values():
        judge = [m for m in members if not {"SCREENSHOT", "DOCUMENT", "UNREADABLE"} & set(m["flags"])]
        clean = [m for m in judge if not hard & set(m["flags"])]
        best = max(clean or judge, key=lambda m: m.get("q") or 0) if judge else None
        for m in members:
            fl, c = set(m["flags"]), m.get("coach") or {}
            fix = next((x.get("fix") for x in c.get("issues", []) if x.get("fix")), "")
            good = "; ".join(c.get("good", [])[:2])
            if {"SCREENSHOT", "DOCUMENT"} & fl:
                rec[m["rel"]] = {"rec": "record", "why": "Not a photograph: kept as a record."}
            elif m is best and not hard & fl:
                why = ("Best of %d similar photos." % len(members)) if len(members) > 1 else "The only photo of this moment."
                rec[m["rel"]] = {"rec": "keep", "why": why + (" " + good + "." if good else "")}
            else:
                strong = [FLAGS[x][2] for x in m["flags"] if x in FLAGS and FLAGS[x][1] == 2]
                if strong:
                    why = strong[0][0].upper() + strong[0][1:] + "."
                elif best is not None and m is not best:
                    why = "A better frame of the same moment is kept (#%s)." % best.get("i")
                else:
                    why = "Something serious is wrong with this frame."
                rec[m["rel"]] = {"rec": "discard", "why": why, "fix": fix or "One good frame of a moment is enough: take it, then change the angle or wait for a new expression."}
    return rec


def cmd_recommend(a):
    """Merge a recommendations.json {rel: {rec: keep|discard|record, why}} into index.json and rebuild the pages."""
    work = Path(a.work).resolve()
    meta = json.loads((work / "index.json").read_text(encoding="utf-8"))
    rec = json.loads(Path(a.rec).read_text(encoding="utf-8")) if a.rec else auto_recommendations(meta["items"])
    meta["rec_source"] = "assistant" if a.rec else "auto"
    a.pages = a.pages or str(work.parent)                # pages sit next to work/
    for it in meta["items"]:
        r = rec.get(it["rel"])
        if r:
            it["rec"], it["rec_why"] = r["rec"], r.get("why", "")
            if r.get("private"):
                it["private"] = True                     # a document with personal data: blurred on every page
            if r.get("fix"):
                it["rec_fix"] = r["fix"]
            it["stars"] = {"keep": 4, "discard": 1, "record": 0}[r["rec"]]   # stars always follow the verdict
    meta["rec_version"] = dt.datetime.now().strftime("%Y%m%d%H%M%S")
    meta["tools"] = __version__
    if a.title:
        meta["title"] = a.title
    if a.keep_about:
        meta["keep_about"] = a.keep_about
    if a.decisions:
        dec = json.loads(Path(a.decisions).read_text(encoding="utf-8"))
        known = {it["rel"] for it in meta["items"]}
        meta["user_decisions"] = {"discard": [r for r in dec.get("discard", []) if r in known]}
    (work / "index.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    thumbs = {it["i"]: Image.open(work / "thumbs" / ("%d.jpg" % it["i"])) for it in meta["items"]
              if (work / "thumbs" / ("%d.jpg" % it["i"])).exists()}
    faces = {it["i"]: Image.open(work / "thumbs" / ("f%d.jpg" % it["i"])) for it in meta["items"]
             if (work / "thumbs" / ("f%d.jpg" % it["i"])).exists()}
    write_page(work, meta, thumbs, faces, a.pages)
    c = {}
    for it in meta["items"]:
        c[it.get("rec", "-")] = c.get(it.get("rec", "-"), 0) + 1
    print("recommendations merged:", c)
    days = sorted({it["time"][:10] for it in meta["items"] if it.get("rec") == "keep" and it.get("time_src") != "mtime"})
    for x, y in zip(days, days[1:]):                      # a hole in the story worth telling the user about
        if (dt.date.fromisoformat(y) - dt.date.fromisoformat(x)).days > 7:
            print("no photo kept between %s and %s" % (x, y))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", action="version", version="cull_assist " + __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("folder")
    s.add_argument("--out", help="work folder (default <studio>/9 Studio files/<shoot>/work)")
    s.add_argument("--recursive", action="store_true")
    s.add_argument("--gap-min", type=float, default=20, help="minutes of silence that start a new chapter")
    s.add_argument("--sim", type=float, default=T["scene_sim"], help="same-scene threshold (0-1, lower = bigger stacks)")
    s.add_argument("--faces", choices=["auto", "off"], default="auto")
    s.add_argument("--scene", choices=["auto", "off"], default="auto")
    s.add_argument("--models", help="folder for model files (default <work>/models)")
    s.add_argument("--studio", required=True, help="local copy of the Photo Studio folder")
    s.add_argument("--shoot", required=True, help="shoot name, '<date> <title>': work and pages go to <studio>/9 Studio files/<shoot>")
    s.add_argument("--assistant", choices=list(S_.ASSISTANTS), help="who is culling (default: settings.json)")
    s.add_argument("--home", help="lat,lon used for the sun's height when a photo has no GPS (default: settings.json; '' = off)")
    s.add_argument("--tz", help="time zone of the camera clock when a photo records none (default: settings.json)")
    s.add_argument("--sample", action="store_true", help="the photos are the plugin's own test pictures: no OK needed")
    s.set_defaults(fn=cmd_scan)
    g = sub.add_parser("agree", help="record the owner's OK to copy their photos into the assistant's workspace")
    g.add_argument("--studio", required=True)
    g.add_argument("--assistant", choices=list(S_.ASSISTANTS))
    g.set_defaults(fn=lambda a: (S_.use(a.studio, a.assistant), print("recorded in", S_.agree(a.studio, dt.date.today().isoformat()))))
    v = sub.add_parser("apply", help="repeat the page's Apply in this copy of the studio folder, from its page_moves_*.json")
    v.add_argument("moves")
    v.add_argument("--studio", required=True)
    v.set_defaults(fn=lambda a: print("moved", S_.apply_moves(a.studio, json.loads(Path(a.moves).read_text(encoding="utf-8")))))
    d = sub.add_parser("models", help="download and check the model files (setup.sh)")
    d.add_argument("--models", required=True)
    d.set_defaults(fn=cmd_models)
    r = sub.add_parser("recommend")
    r.add_argument("work")
    r.add_argument("--rec", help="Claude's recommendations.json; without it the scan's automatic picks are used")
    r.add_argument("--decisions", help="a decisions.json you exported: becomes the page's starting state")
    r.add_argument("--title", help="name shown in the page header")
    r.add_argument("--pages", help="folder that collects every review page of the batch")
    r.add_argument("--keep-about", type=int, help="the number of keepers the user asked for: the page shows it beside the count")
    r.set_defaults(fn=cmd_recommend)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
