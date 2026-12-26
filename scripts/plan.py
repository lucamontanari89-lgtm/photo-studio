# -*- coding: utf-8 -*-
"""plan.py - WHAT each photo gets (photo-studio plugin). pipeline.py executes it.

Automatic corrections, each conservative:
  dn      noise reduction, only on photos the cull measured as grainy
  da, db  white balance: strong casts neutralised halfway (not golden/blue hour, night)
  sky     graduated sky on outdoor photos with a real sky
Exposure is not planned here: Claude's per-photo touch sets it, looking at the photo.
"""
import math
from collections import defaultdict

import cv2
import numpy as np

from pipeline import sky_mask

NOISE_MIN = 0.035                    # the cull's NOISE threshold
WB_MAX = 3.0                         # never more than this
CAST_MAX = 4.0                       # LAB a/b distance from neutral that counts as a colour cast
KEEP_LIGHT = {"GOLDEN", "BLUE", "NIGHT"}            # their colour is the point (rule 3)
SKY_MIN = 0.06
PORTRAIT_FACE = 0.08      # a face this big (share of frame height): no sky correction


def measure(small, tags):
    """Colour cast and sky on a small copy."""
    a = np.asarray(small).astype(np.float32) / 255
    lab = cv2.cvtColor(a, cv2.COLOR_RGB2LAB)
    l_, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    rows = np.arange(l_.shape[0])[:, None] >= l_.shape[0] // 3      # pale sky is not a grey card
    neutral = (l_ > 20) & (l_ < 82) & (np.hypot(A, B) < 12) & (rows | (B > -4))
    cast = (float(A[neutral].mean()), float(B[neutral].mean())) if neutral.mean() > 0.04 else None
    sky = 0.0 if "INDOOR" in tags else float(sky_mask(small).mean())
    return {"cast": cast, "sky": round(sky, 3)}


def plan(items, meas):
    """items: the cull's index items being edited; meas: {rel: measure()}. Returns {rel: adj}."""
    on = {"dn": True, "wb": True, "sky": True}
    by = {it["rel"]: it for it in items if it["rel"] in meas}
    tags = {r: set(it.get("tags", [])) for r, it in by.items()}
    adj = defaultdict(dict)

    for r, it in by.items():
        if on["dn"] and (it.get("noise") or 0) >= NOISE_MIN:
            adj[r].update(dn=round(float(np.clip((it["noise"] - 0.02) * 75, 2.5, 6.0)), 1), noise=it["noise"])
        portrait = any(f.get("size", 0) >= PORTRAIT_FACE for f in it.get("faces", []))
        if on["sky"] and meas[r]["sky"] >= SKY_MIN and not portrait:
            adj[r]["sky"] = True       # behind a portrait the bright area is background, not sky

    def neutralise(r):                                   # single-photo white balance
        c = meas[r]["cast"]
        if on["wb"] and c and math.hypot(*c) > CAST_MAX and not (KEEP_LIGHT & tags[r]):
            return (float(np.clip(-0.5 * c[0], -WB_MAX, WB_MAX)), float(np.clip(-0.5 * c[1], -WB_MAX, WB_MAX)))
        return (0.0, 0.0)

    for r in by:
        wb = neutralise(r)
        if math.hypot(*wb) >= 0.8:
            adj[r].update(da=round(wb[0], 1), db=round(wb[1], 1))
    return {r: a for r, a in adj.items() if a}


def note(a):
    """The caption for a photo's automatic corrections: only the ones worth a look. A small white-balance
    correction (most photos get one) is not news, so it gets no caption."""
    out = []
    if a.get("dn"):
        out.append("noise reduced")
    if "da" in a and max(abs(a["da"]), abs(a["db"])) >= 2.0:
        out.append("colour cast fixed")
    if a.get("sky"):
        out.append("sky deepened")
    return ", ".join(out).capitalize()


SUGGEST_KEEP = {"LOWKEY", "NIGHT", "BLUE", "HIGHKEY"}      # dark or bright on purpose: leave the tones alone


def suggest(rendered, tags):
    """Starting slider values for one photo, read on the photo as the batch look renders it. Only the clear
    cases, conservative, steps of 10; the user sees them on the page and changes or resets them.
      Shadows +20..+40   when 12%+ of the frame is near black (dark sweaters, hair blocked up)
      Highlights -20..-40 when 15%+ is bright but not blown (pale faces, bright backgrounds with detail)
      Brightness +20      when the photo is dark overall (median under 0.30)"""
    if SUGGEST_KEEP & set(tags):
        return {}
    a = np.asarray(rendered).astype(np.float32) / 255
    y = (a * np.array([0.299, 0.587, 0.114], np.float32)).sum(axis=2)
    out = {}
    dark = float((y < 0.10).mean())
    if dark > 0.12:
        out["sh"] = int(np.clip(round(dark * 150, -1), 20, 40))
    bright = float(((y > 0.85) & (y < 0.985)).mean())
    if bright > 0.15:
        out["hi"] = -int(np.clip(round(bright * 120, -1), 20, 40))
    if float(np.median(y)) < 0.30 and not (KEEP_LIGHT & set(tags)):
        out["bright"] = 20
    return out


def note_suggest(c):
    """The caption for the starting slider values, in plain words."""
    words = {"sh": "shadows opened", "hi": "highlights recovered", "bright": "brightened"}
    return ", ".join(words[k] for k in c if k in words).capitalize()
