# -*- coding: utf-8 -*-
"""coach.py - why a photo fails, and what to do differently next time (photo-studio plugin).

advise(it, by_i) turns the scan's measurements and the camera's own settings (EXIF) into plain
advice: for each problem what is wrong, why it happened with these settings, and the fix with
numbers (shutter speed, ISO, aperture, exposure compensation). For photos without problems it says
what works. The numbers come from each photo's own camera data; the depth-of-field estimates assume an
APS-C sensor unless the photo says otherwise.
"""
import math

SHUTTERS = [1/8000, 1/4000, 1/2000, 1/1000, 1/500, 1/250, 1/200, 1/160, 1/125, 1/100, 1/80, 1/60, 1/50,
            1/40, 1/30, 1/25, 1/20, 1/15, 1/10, 1/8, 1/6, 1/4, 1/2, 1.0]
ISO_CAP = 3200            # a ceiling most cameras still handle cleanly
COC_APSC = 0.019          # circle of confusion, mm
ISOS = [100, 125, 160, 200, 250, 320, 400, 500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200]


def iso_step(x):
    return min(ISOS, key=lambda s: abs(math.log2(s / x)))


def is_phone(ex):
    f, f35 = ex.get("focal"), ex.get("focal35")
    return (ex.get("make") or "").lower().startswith("apple") or bool(f and f35 and f35 / f > 3)


def tv(t):
    return ("1/%d s" % round(1 / t)) if t < 0.5 else ("%.1f s" % t)


def faster_than(t):
    """The nearest standard shutter speed at least as fast as t."""
    return max([s for s in SHUTTERS if s <= t * 1.0001] or [SHUTTERS[0]])


def _distance_m(face_size, focal):
    """Rough subject distance from how much of the frame a face fills (face ~ 0.20 m tall, APS-C sensor 14.8 mm)."""
    if not face_size or not focal:
        return None
    return focal * 0.20 / (face_size * 14.8)


def _dof_cm(n, focal, d_m):
    if not (n and focal and d_m):
        return None
    d = d_m * 1000
    return 2 * n * COC_APSC * d * d / (focal * focal) / 10


def _exposure_fix(ex, t_target):
    """Stops needed to reach t_target, spent first on ISO (up to ISO_CAP), then aperture, then light."""
    t, iso, n = ex.get("exposure"), ex.get("iso") or 100, ex.get("fnumber")
    if not t or t <= t_target:
        return ""
    stops = math.log2(t / t_target)
    iso_new = min(ISO_CAP, iso * 2 ** stops)
    left = stops - math.log2(iso_new / iso) if iso_new > iso else stops
    parts = ["set %s" % tv(t_target)]
    if iso_new > iso * 1.1:
        parts.append("raise ISO from %d to %d" % (iso, iso_step(iso_new)))
    if left > 0.3 and n and n > 2.0:
        parts.append("open the aperture to f/%.1f if your lens allows" % max(1.8, n / (2 ** (left / 2))))
        left = max(0, left - 2 * math.log2(n / max(1.8, n / (2 ** (left / 2)))))
    if left > 0.3:
        parts.append("and add light (face a window, switch on a lamp) - the camera is out of room")
    return ", ".join(parts)


def advise(it, by_i=None):
    """{'issues': [{'code','what','why','fix'}], 'good': [str]} for one scanned photo."""
    fl, tags, ex = set(it.get("flags", [])), set(it.get("tags", [])), it.get("exif") or {}
    t, n, iso, f, f35 = ex.get("exposure"), ex.get("fnumber"), ex.get("iso"), ex.get("focal"), ex.get("focal35")
    faces = [x for x in it.get("faces", []) if x.get("size", 0) >= 0.04]
    main = faces[0] if faces else None
    people = "PEOPLE" in tags or bool(faces)
    eye = it.get("eye_sharp")
    out, good = [], []

    def add(code, what, why, fix):
        out.append({"code": code, "what": what, "why": why, "fix": fix})

    if {"SCREENSHOT", "DOCUMENT"} & fl:
        return {"issues": [], "good": [], "note": "A record, not a photograph: keep it in Notes or Files, not in the photo library."}

    # --- sharpness: shake first (it explains blur), then focus
    t_safe = 1 / f35 if f35 else None
    t_people = 1 / 250 if people else None
    t_target = faster_than(min(x for x in (t_safe, t_people) if x)) if (t_safe or t_people) else None
    slow = bool(t and t_target and t > t_target * 1.05)
    phone = is_phone(ex)
    if phone and {"BLUR", "SOFT", "MOTION?", "FOCUS_BEHIND"} & fl:
        dim = bool(t and t >= 1 / 60)
        add("FOCUS" if "FOCUS_BEHIND" in fl else "SHAKE",
            "Face not in focus" if "FOCUS_BEHIND" in fl else "Blurred",
            ("the phone focused behind the face" if "FOCUS_BEHIND" in fl else "the picture is soft")
            + (" and the light was dim (%s)" % tv(t) if dim else "") + ".",
            ("Tap the face on the screen before shooting (hold to lock focus: AE/AF Lock)" if "FOCUS_BEHIND" in fl
             else "Hold the phone with both hands, elbows in, and press the volume button instead of tapping")
            + ("; in dim light move closer to a window - the phone slows the shutter and a moving child blurs" if dim else "")
            + "; for a moving child keep the shutter held for a burst and pick the sharp one.")
    elif {"BLUR", "SOFT", "MOTION?", "SHAKE_RISK"} & fl and slow and not ("SHAKE_RISK" in fl and len(fl & {"BLUR", "SOFT", "MOTION?"}) == 0 and eye is not None and eye >= 0.32):
        why = "%s at %d mm" % (tv(t), round(f or 0))
        if f35:
            why += " (%d mm equivalent): the safe hand-held speed is about %s" % (round(f35), tv(faster_than(1 / f35)))
        if people:
            why += "; a moving baby or a gesture needs 1/250 s or faster"
        if eye is not None:
            why += "; at full size the eyes are soft"
        what = {"BLUR": "Blurred", "SOFT": "Slightly soft", "MOTION?": "Motion blur"}.get(
            next((c for c in ("MOTION?", "BLUR", "SOFT") if c in fl), ""), "Risk of camera shake")
        add("SHAKE", what, why + ".", "Use Tv mode: " + _exposure_fix(ex, t_target) + ".")
    elif "FOCUS_BEHIND" in fl or ("BLUR" in fl and eye is not None) or ("SOFT" in fl and eye is not None):
        d = _distance_m(main["size"] if main else None, f)
        dof = _dof_cm(n, f, d)
        what = "Eyes out of focus" if ("BLUR" in fl or "FOCUS_BEHIND" in fl) else "Eyes slightly soft"
        why = "at full size the eyes are soft" if eye is not None else "the face is softer than what is behind it"
        if "FOCUS_BEHIND" in fl:
            why += "; something behind the face is sharper, so focus landed there"
        if dof and n:
            why += ". At f/%.1f and %d mm, about %.1f m away, the sharp zone is only ~%d cm deep" % (n, round(f), d, max(1, round(dof)))
        fix = "Pick one AF point yourself (the centre one is usually the most precise), put it on the nearest eye, half-press, then recompose"
        if n and n < 4 and dof and dof < 10:
            fix += "; or stop down to f/4 for a deeper sharp zone (raise ISO to keep the speed)"
        if by_i and it.get("sharper_in_stack") is not None:
            fix += ". In this scene #%d is sharper" % it["sharper_in_stack"]
        add("FOCUS", what, why + ".", fix + ".")
    elif "BLUR" in fl or "SOFT" in fl:
        add("FOCUS", "Out of focus" if "BLUR" in fl else "Slightly soft",
            "nothing in the frame is crisp; the shutter (%s) was fast enough, so focus missed" % tv(t) if t else "nothing in the frame is crisp",
            "Aim the AF point at a contrasty edge of the subject and wait for the focus beep before pressing fully; in dim light switch on the AF-assist (flash pops up) or add light.")

    two = [x for x in faces if x.get("eye_sharp") is not None and x["size"] >= 0.5 * faces[0]["size"]] if faces else []
    if len(two) >= 2 and max(x["eye_sharp"] for x in two) >= 0.32 and min(x["eye_sharp"] for x in two) < 0.20 \
            and not any(x["code"] == "FOCUS" for x in out):
        dof = _dof_cm(n, f, _distance_m(main["size"], f))
        add("FOCUS", "One person out of focus",
            "one face is sharp, the other is soft%s." % (
            ": at f/%.1f the sharp zone is only ~%d cm deep, and they were at different distances" % (n, max(1, round(dof))) if dof else ""),
            "Put both faces at the same distance from the camera (cheek to cheek), or stop down to f/5.6 and raise ISO to keep the speed.")

    # --- moment
    if "EYES_CLOSED" in fl or "EYES_HALF" in fl:
        add("BLINK", "Eyes closed" if "EYES_CLOSED" in fl else "Eyes half closed", "the shutter caught a blink.",
            "Switch to continuous drive and take a short burst of 3: one frame will have open eyes. Keep that one.")
    if "FACE_CUT" in fl:
        add("CROP", "Face cut by the edge", "part of the head is outside the frame.",
            "Step back half a pace or zoom out a little; leave air above the head and in the direction of the look.")
    if "LOOKING_AWAY" in tags and not out:
        pass

    # --- light and exposure
    mean = it.get("mean")
    if "UNDER" in fl and mean:
        ev = max(0.3, min(3.0, math.log2(0.18 / max(mean ** 2.2, 1e-4))))
        add("EXPOSURE", "Too dark", "the photo is about %.1f stops under-exposed%s." % (ev, " at ISO %d" % iso if iso else ""),
            "Dial in +%.1f exposure compensation (the +/- Av button), or meter on the face (partial metering)." % (round(ev * 3) / 3))
    if "OVER" in fl or "BLOWN" in fl:
        add("HIGHLIGHTS", "Highlights burnt" if "BLOWN" in fl else "Too bright",
            "%d%% of the frame is pure white: those areas hold no detail, even in RAW." % round(100 * it.get("blown", 0)) if "BLOWN" in fl
            else "the photo is over-exposed.",
            "Dial -2/3 to -1 exposure compensation and turn on Highlight Tone Priority (menu, Custom Functions); with a bright background, meter on the bright area and lift the shadows in edit.")
    if "HARSH" in fl or "HARSH?" in fl:
        add("LIGHT", "Harsh light", "high sun (%s) and hard shadows on the subject (rule 3)." % ("%.0f deg above the horizon" % it["sun"] if it.get("sun") is not None else "midday"),
            "Move into open shade, or put the sun behind the subject and fill the face; better, come back in golden hour (sun under ~10 deg).")
    if "NOISE" in fl:
        add("NOISE", "Grainy", "high sensor noise%s." % (" at ISO %d" % iso if iso else ""),
            "Give the sensor more light (window, lamp) so you can use a lower ISO; noise reduction in edit helps, it cannot add detail back.")
    if "TILT" in fl and it.get("tilt") is not None:
        add("LEVEL", "Crooked horizon", "the horizon leans %.1f deg." % abs(it["tilt"]),
            "Turn on the grid in Live View and align the horizon with it; the edit can straighten it, at the cost of a small crop.")
    if "HAZE" in fl:
        add("HAZE", "Hazy, flat", "low contrast from haze or light hitting the lens.",
            "Fit the lens hood, shoot with the sun behind you, and expose a touch darker; a polariser helps over water and sky.")
    if "FINGER?" in fl:
        add("FINGER", "Something over the lens", "a soft blob in a corner looks like a finger or strap.",
            "Keep fingers and the strap away from the front of the lens; check the corners on the screen.")
    if "ACCIDENT" in fl:
        add("ACCIDENT", "Accidental shot", "almost no content: pocket or ground.", "Lock the camera (or the phone screen) before putting it away.")

    # --- bokeh: a portrait shot stopped down, with a lens that could do better
    if main and main.get("size", 0) >= 0.08 and n and n >= 3.5 and f and f >= 35 and not phone and not out:
        d = _distance_m(main["size"], f)
        add("BOKEH", "Background could be softer",
            "at f/%.1f%s the background stays fairly sharp." % (n, " and %.1f m from the face" % d if d else ""),
            "For a creamy background: Av mode at f/1.8–2.2, step closer to the face, and put the background as far "
            "behind as you can (1 m to the subject, 10 m to the wall). Focus on the nearest eye: the sharp zone gets thin.")

    # --- what works (shown for keepers; short)
    if eye is not None and eye >= 0.32:
        good.append("Eyes sharp")
    if t and t_target and not slow and people:
        good.append("Shutter fast enough (%s)" % tv(t))
    if "SHAKE_RISK" in fl and eye is not None and eye >= 0.32 and not [x for x in out if x["code"] != "BOKEH"]:
        good.append("Sharp even at %s: next time use 1/250 s to be safe" % tv(t) if t else "Sharp despite a slow shutter")
    if "GOLDEN" in tags:
        good.append("Golden-hour light")
    if "BLUE" in tags:
        good.append("Blue-hour light")
    if main and (main.get("expr") or 0) > 0.5:
        good.append("Real smile")
    if main and n and n <= 2.8 and f and f >= 35 and not phone:
        good.append("Soft background (f/%.1f)" % n)
    if "LOWKEY" in tags:
        good.append("Low-key mood (dark on purpose)")
    return {"issues": out, "good": good}


def lesson(items):
    """The shoot's one lesson: the problem that cost the most photos, with its fix, so each outing teaches
    one practical thing. The fix is taken from the photo where the problem was worst, i.e. the first one found
    among the lowest-quality frames. None when nothing went wrong often enough (3+ photos)."""
    by = {}
    for it in items:
        for c in (it.get("coach") or {}).get("issues", []):
            by.setdefault(c["code"], []).append((it.get("q") or 0, c))
    if not by:
        return None
    code, hits = max(by.items(), key=lambda kv: len(kv[1]))
    if len(hits) < 3:
        return None
    c = sorted(hits, key=lambda h: h[0])[0][1]
    return {"code": code, "n": len(hits), "what": c["what"], "why": c["why"], "fix": c["fix"]}

