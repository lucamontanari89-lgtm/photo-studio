"""Build Photo Studio's looks as darktable styles, from darktable's own presets plus a few simple module settings.
Usage: python build_styles.py <darktable data.db> [<export dir>]   (darktable creates data.db on its first run)
Looks v3 (0.13): Classic chrome, Nostalgic neg, Hi-contrast B&W (+ a no-grain twin for noisy photos); Natural is no
style. The looks change colour and contrast only: no exposure lift (the photo is already corrected) and no local
contrast (it reads as harsh on skin). Inspired by in-camera colour modes, not affiliated with Fujifilm or Ricoh."""
import sqlite3, struct, sys
LOOKS_VERSION = "3"   # bump on every change to a look; history in looks/LOOKS.md
db = sqlite3.connect(sys.argv[1] if len(sys.argv) > 1 else "cfg/data.db")
def P(op, name):
    r = db.execute("select op_params,op_version from presets where operation=? and name=?", (op, name)).fetchone()
    assert r, (op, name)
    return r
BLEND = db.execute("select blendop_params,blendop_version from presets where operation='bilat' and name='clarity'").fetchone()
local = lambda detail: (struct.pack("<iffff", 1, 0.0, 0.0, detail, 0.5), 3)              # local contrast (local laplacian)
cc = lambda hia, hib, loa, lob, sat: (struct.pack("<5f", hia, hib, loa, lob, sat), 1)      # color correction: highlights/shadows a,b + saturation
split = lambda sh, ss, hh, hs, bal, comp: (struct.pack("<6f", sh, ss, hh, hs, bal, comp), 1)
grain = lambda strength, coarse=1600: (struct.pack("<ifff", 0, coarse / 213.2, strength, 1.0), 2)
lomo = P("vignette", "lomo")
def vignette(brightness, scale=60.0, falloff=90.0):
    v = list(struct.unpack("<11f", lomo[0][:44]))
    v[0], v[1], v[2], v[3] = scale, falloff, brightness, 0.0
    return (struct.pack("<11f", *v) + lomo[0][44:], lomo[1])
exposure = lambda ev: (struct.pack("<iffffi", 0, 0.0, ev, 50.0, -4.0, 0), 6)        # manual exposure, EV
SOFT = P("toneequal", "compress shadows/highlights (EIGF): soft")
# EV: brightness-neutral calibration. darktable's curves shift the midtones (v3 first try: chrome +20, nostalgic -25
# levels against Natural), so each style gets the exposure that keeps its median brightness on Natural's
# (measured on 8 calibration photos). It cancels the curve's shift; it is not a lift.
EV = {"Classic chrome": -0.20, "Nostalgic neg": 0.45, "Hi-contrast BW": -0.14}
import os, json
if os.environ.get("PS_EV"):
    EV.update(json.loads(os.environ["PS_EV"]))
BW = lambda: [("exposure", exposure(EV["Hi-contrast BW"])), ("channelmixerrgb", P("channelmixerrgb", "B&W: ILFORD HP5+")),
              ("rgbcurve", P("rgbcurve", "contrast - high (gamma 2.2)")), ("rgbcurve", P("rgbcurve", "contrast - med (gamma 2.2)")),
              ("vignette", vignette(-0.18))]
STYLES = {
  # documentary colour held back, firm shadows; saturation 0.72 (v2 0.62 greyed darker skin), highlights a touch warm
  "Classic chrome":   [("exposure", exposure(EV["Classic chrome"])), ("rgbcurve", P("rgbcurve", "contrast - high (gamma 2.2)")),
                       ("colorcorrection", cc(0.8, 2.0, -2.0, -4.0, 0.72))],
  # 1970s American colour: amber highlights, softened highlights and shadows (tone equalizer), gentle colour
  "Nostalgic neg":    [("exposure", exposure(EV["Nostalgic neg"])), ("toneequal", SOFT),
                       ("colorcorrection", cc(3.2, 11.0, 1.0, 2.5, 0.92))],
  "Hi-contrast BW":   BW() + [("grain", grain(18.0))],
  "Hi-contrast BW - no grain": BW(),                  # used on photos that are already noisy (high ISO)
}
db.execute("delete from style_items where styleid in (select id from styles where description='photo-studio')")
db.execute("delete from styles where description='photo-studio'")
for name, items in STYLES.items():
    sid = db.execute("insert into styles(name,description) values(?,?)", ("Photo Studio - " + name, "photo-studio")).lastrowid
    seen = {}
    for n, (op, (blob, ver)) in enumerate(items):
        mp = seen[op] = seen.get(op, -1) + 1                 # a second instance of a module (two curves) gets its own slot
        db.execute("insert into style_items(styleid,num,module,operation,op_params,enabled,blendop_params,blendop_version,"
                   "multi_priority,multi_name,multi_name_hand_edited) values(?,?,?,?,?,1,?,?,?,?,0)",
                   (sid, n, ver, op, blob, BLEND[0], BLEND[1], mp, str(mp) if mp else ""))
db.commit()
print("styles:", [r[0] for r in db.execute("select name from styles where description='photo-studio'")])


DESC = {"Classic chrome": "Fujifilm-inspired: documentary colour held back, firm shadows",
        "Nostalgic neg": "Fujifilm-inspired: amber highlights, soft shadows, gentle colour",
        "Hi-contrast BW": "Ricoh GR-inspired: deep blacks, fine grain",
        "Hi-contrast BW - no grain": "Ricoh GR-inspired: deep blacks, for photos that already have noise"}


def export(outdir):
    """Write each style as a .dtstyle file (darktable: Lighttable > Styles > import)."""
    import os
    from xml.sax.saxutils import escape
    os.makedirs(outdir, exist_ok=True)
    for sid, name in db.execute("select id,name from styles where description='photo-studio'").fetchall():
        short = name.replace("Photo Studio - ", "")
        rows = db.execute("select num,module,operation,op_params,enabled,blendop_params,blendop_version,multi_priority,multi_name "
                          "from style_items where styleid=? order by num", (sid,)).fetchall()
        x = ['<?xml version="1.0" encoding="UTF-8"?>', '<darktable_style version="1.0">',
             "<info><name>%s</name><description>%s (Photo Studio looks v%s)</description></info>"
             % (escape(name.replace("BW", "B&W")), escape(DESC[short]), LOOKS_VERSION), "<style>"]
        for num, mod, op, opp, en, bp, bv, mp, mn in rows:
            x.append("<plugin><num>%d</num><module>%d</module><operation>%s</operation><op_params>%s</op_params><enabled>%d</enabled>"
                     "<blendop_params>%s</blendop_params><blendop_version>%d</blendop_version><multi_priority>%d</multi_priority>"
                     "<multi_name>%s</multi_name></plugin>" % (num, mod, op, opp.hex(), en, bp.hex(), bv, mp, escape(mn or "")))
        x += ["</style>", "</darktable_style>"]
        open(os.path.join(outdir, name + ".dtstyle"), "w", encoding="utf-8").write("\n".join(x))
    print("exported to", outdir, "(looks v%s)" % LOOKS_VERSION)


if len(sys.argv) > 2:
    export(sys.argv[2])
