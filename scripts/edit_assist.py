#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""edit_assist.py - the Edit step (photo-studio plugin). Commands only:

  run       measure the photos in 2 Selected/<shoot>, plan their automatic corrections (plan.py), render
            previews of every look (pipeline.py; colour looks by darktable), write the Edit page (+ one
            edit_looks/<look>.js per extra look).
  touch     Claude's per-photo touch (exposure, white balance, strength, look) written into an edit that
            is already built: the page starts from it, nothing is rendered again
  finalize  render the kept photos at full size, exactly as chosen on the page -> final/
JPEG only: a photo is edited from its JPEG; a RAW is never opened.
"""
import argparse, base64, datetime as dt, io, json, os, shutil
import multiprocessing as mp
from pathlib import Path


import plan as P
import studio as S_
__version__ = S_.VERSION
from pipeline import LOOKS, available_looks, load, outrel, own_name, render, roll_angle, save

HERE = Path(__file__).resolve().parent
PREVIEW_PX = 1600            # previews are rendered from a working copy this size; finalize renders full size
PAGE_BUDGET = 27e6           # a page must stay under 30 MB to be written to the user's computer in one go


def uri(im, size, q):
    im = im.copy()
    im.thumbnail((size, size))
    b = io.BytesIO()
    im.save(b, "WEBP", quality=q, method=4)
    return "data:image/webp;base64," + base64.b64encode(b.getvalue()).decode()


def thumb_spec(n_previews):
    per = PAGE_BUDGET / max(1, n_previews)
    for size, q, need in ((1000, 74, 80e3), (820, 72, 55e3), (720, 68, 40e3), (640, 65, 31e3)):
        if per >= need:
            return size, q
    return 560, 60


def small_copy(p, px):
    from PIL import Image, ImageOps
    im = Image.open(p)
    im.draft("RGB", (px, px))                             # a JPEG decodes at reduced size (much faster)
    im = ImageOps.exif_transpose(im).convert("RGB")
    im.thumbnail((px, px))
    return im


def _pool(n):
    """Fresh worker processes (spawn): forking after OpenCV has started its threads can deadlock."""
    return mp.get_context("spawn").Pool(n, initializer=_init)


def _run_all(fn, jobs, workers):
    """Run jobs in fresh workers. If one dies (a 48 MP phone photo can run a worker out of memory), a
    plain Pool waits forever for it; here the pool breaks and the rest are finished one at a time."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    from concurrent.futures.process import BrokenProcessPool
    done, left = [], list(range(len(jobs)))
    try:
        with ProcessPoolExecutor(workers, mp_context=mp.get_context("spawn"), initializer=_init) as ex:
            futs = {ex.submit(fn, jobs[k]): k for k in left}
            for f in as_completed(futs):
                done.append(f.result())
                left.remove(futs[f])
    except BrokenProcessPool:
        print("    a worker ran out of memory: finishing the last %d photos one at a time" % len(left))
        _init()
        done += [fn(jobs[k]) for k in left]
    return done


def _init():
    import cv2
    cv2.setNumThreads(1)


SKIP = {"SCREENSHOT", "DOCUMENT", "UNREADABLE"}


def _preview(job):
    """One photo: every look, with and without corrections, straightened and not."""
    root, it, adj, looks, tsize, tq = job
    rel = it["rel"]
    rec = {"rel": rel, "i": it["i"], "time": it["time"], "flags": it["flags"], "tags": it.get("tags", []), "notes": [],
           "companions": [c for c in it.get("companions", []) if c != rel]}
    if it.get("cull_rel"):
        rec["cull_rel"] = it["cull_rel"]                 # its name in the inbox, before the cull moved it
    faces = sorted(it.get("faces", []), key=lambda f: -f.get("size", 0))
    if faces and faces[0].get("box"):                    # where a crop centres: the main face (0..1)
        x, y, w, h = faces[0]["box"]
        rec["focus"] = [round(x + w / 2, 3), round(y + h / 2, 3)]
    # screenshots and documents (the cull's flags, or Claude's "private" mark) are never edited or shown
    if {"SCREENSHOT", "DOCUMENT"} & set(it["flags"]) or it.get("private"):
        rec["status"] = "skipped_document"
        return rec, None
    if "UNREADABLE" in it["flags"]:                      # a RAW without its JPEG, or a damaged file: kept, not edited
        rec["status"] = "skipped_unreadable"
        return rec, None
    im = small_copy(root / rel, PREVIEW_PX)
    tilt = it.get("tilt") if "TILT" in it["flags"] else None
    if tilt:
        tilt, why = roll_angle(im, tilt)
        rec["straighten_basis"] = why
        if tilt is None:
            rec["notes"].append("Not straightened: " + why)
        elif abs(tilt) < 0.5:
            tilt = None
    if tilt:
        rec["straightened"] = round(-tilt, 2)
        rec["notes"].append("Straightened %.1f°" % abs(tilt))
    if adj:
        rec["adjust"] = adj
        if P.note(adj):
            rec["notes"].append(P.note(adj))
    rec["status"] = "edited"
    th = {"b": uri(im, tsize, tq)}
    for k in looks:
        variants = {"L": (adj, tilt)}
        if tilt:
            variants["N"] = (adj, None)                  # the "straighten" switch
        for v, (a_, t_) in variants.items():
            out = render(im, k, a_, t_)
            th.setdefault(v, {})[k] = uri(out, tsize, tq)
            if k == looks[0] and v == "L":
                sg = P.suggest(out, it.get("tags", []))
                if sg:
                    rec["suggest"] = sg
    return rec, th


def cmd_run(a):
    S_.use(a.studio, a.assistant)
    w, pg = S_.local_dirs(a.studio, a.shoot)             # photos: the shoot's keep folder; pages: 9 Studio files/<shoot>
    a.out, a.pages = a.out or str(w / "edit"), a.pages or str(pg)
    root, out = Path(a.folder).resolve(), Path(a.out).resolve()
    idx = json.loads(Path(a.index).read_text(encoding="utf-8"))
    S_.ask_first(a.studio, idx.get("sample"))
    claude = {it["rel"] for it in idx["items"] if it.get("rec") == "keep"}         # records are not picks
    mv = Path(a.index).parent / "page_moves_cull.json"
    idx = S_.remap_index(idx, root, json.loads(mv.read_text(encoding="utf-8")) if mv.exists() else None)
    keep = [it for it in idx["items"] if (root / it["rel"]).exists()]
    chosen = {it.get("cull_rel", it["rel"]) for it in keep}
    agree = {"claude": len(claude), "kept": len(claude & chosen), "added": len(chosen - claude),
             "dropped": len(claude - chosen)} if claude else None       # how close Claude's picks were
    prior_edit = json.loads(Path(a.start).read_text(encoding="utf-8")) if a.start else {}
    have = available_looks()                             # the darktable looks only where darktable is installed
    look = a.look or "natural"
    look = look if look in have else "natural"
    looks = [look] + ([k for k in have if k != look] if a.looks else [])
    touch = json.loads(Path(a.touch).read_text(encoding="utf-8")) if a.touch else {}

    print("1/3 measuring %d photos..." % len(keep))
    meas = {}
    for it in keep:
        if not (SKIP & set(it["flags"]) or it.get("private")):
            meas[it["rel"]] = P.measure(small_copy(root / it["rel"], 700), it.get("tags", []))
    adjust = P.plan(keep, meas)
    c = {k: sum(1 for v in adjust.values() if k in v) for k in ("dn", "da", "sky")}
    print("    corrections: %d noise, %d white balance, %d sky (%d of %d photos)"
          % (c["dn"], c["da"], c["sky"], len(adjust), len(keep)))

    n_var = 2                                            # original + look
    tsize, tq = thumb_spec(len(keep) * n_var)
    print("2/3 rendering previews: %d looks at %d px, %d workers..." % (len(looks), tsize, a.workers))
    jobs = [(root, it, adjust.get(it["rel"], {}), looks, tsize, tq) for it in keep]
    with _pool(a.workers) as pool:
        res = list(pool.imap(_preview, jobs, chunksize=1))

    items, main, extra, start = [], {}, {k: {} for k in looks[1:]}, {}
    for (rec, th), it in zip(res, keep):
        items.append(rec)
        if not th:
            continue
        main[rec["i"]] = {"b": th["b"], **{v: {look: th[v][look]} for v in ("L", "N") if v in th}}
        for k in looks[1:]:
            extra[k][rec["i"]] = {v: th[v][k] for v in ("L", "N") if v in th}
        col = dict(rec.get("suggest", {}))
        if rec.get("suggest"):
            rec["notes"].append(P.note_suggest(rec["suggest"]))
        prev = prior_edit.get("choice", {}).get(rec["rel"]), prior_edit.get("looks", {}).get(rec["rel"])
        lk = apply_touch(rec, touch.get(rec["rel"]), col, looks)       # Claude's touch wins over a suggestion
        col.update(prior_edit.get("colour", {}).get(rec["rel"], {}))   # and what the user already chose wins over all
        s0 = {k: v for k, v in (("look", prev[1] or lk), ("colour", col), ("choice", prev[0]),
                                ("crop", prior_edit.get("crop", {}).get(rec["rel"]))) if v}
        if s0:
            start[rec["rel"]] = s0

    used = set()
    for r in items:                                      # noted only where two photos would get the same finished name
        o = own_name(outrel(r["rel"]), r["rel"], used) if r["status"] == "edited" else None
        if o and o != outrel(r["rel"]):
            r["out"] = o
    meta = {"title": a.title or root.name, "created": dt.datetime.now().isoformat(timespec="seconds"),
            "version": __version__, "default_look": look,
            "looks": [{"id": k, "name": LOOKS[k][0], "desc": LOOKS[k][1]} for k in looks],
            "lookfiles": {k: "edit_looks/%s.js" % k for k in looks[1:]},
            "start": start, "items": items, "agreement": agree,
            "paths": S_.paths(a.shoot, "edit")}
    out.mkdir(parents=True, exist_ok=True)
    (out / "thumbs.json").write_text(json.dumps(main), encoding="utf-8")          # for touch: no second render
    if extra:
        (out / "edit_looks").mkdir(exist_ok=True)
        for k, data in extra.items():
            (out / "edit_looks" / ("%s.js" % k)).write_text("window.__LOOK__&&__LOOK__(%s,%s);" % (json.dumps(k), json.dumps(data)), encoding="utf-8")
    covers = [r for r in items if r["status"] == "edited"]
    if covers and a.pages:                              # the home page's cover: the first photo, as it will look
        import base64 as b64
        from PIL import Image
        Path(a.pages).mkdir(parents=True, exist_ok=True)
        S_.write_cover(a.pages, Image.open(io.BytesIO(b64.b64decode(main[covers[0]["i"]]["L"][look].split(",", 1)[1]))))
    write_pages(a, out, meta, main, bool(extra))

    print("3/3 written to %s" % out)
    print("    edit_review.html %.1f MB%s" % ((out / "edit_review.html").stat().st_size / 1e6,
          "".join(", edit_looks/%s.js %.1f MB" % (k, (out / "edit_looks" / (k + ".js")).stat().st_size / 1e6) for k in extra)))
    if agree:
        print("    the cull vs Claude's picks: kept %(kept)d of %(claude)d, dropped %(dropped)d, added %(added)d" % agree)
    st = {}
    for r in items:
        st[r["status"]] = st.get(r["status"], 0) + 1
    print("    %s | straightened: %d" % (st, sum(1 for r in items if r.get("straightened"))))


def _final(job):
    root, dest, r, ch, look, colour, crop, gps, o = job
    (dest / o).parent.mkdir(parents=True, exist_ok=True)
    if ch == "original" and gps:
        shutil.copy2(root / r["rel"], dest / o)
    elif ch == "original":
        im, exif = load(root / r["rel"])
        save(im, dest / o, dated(exif, r.get("time")), __version__, gps=False)
    else:
        im, exif = load(root / r["rel"])
        tilt = -r["straightened"] if ch == "edit" and r.get("straightened") else None
        save(render(im, look, r.get("adjust", {}), tilt, colour, crop, r.get("focus")), dest / o, dated(exif, r.get("time")), __version__, gps)
    if r.get("time"):                                    # the file's own date too: Photos and Explorer sort by it
        t = dt.datetime.fromisoformat(r["time"]).timestamp()
        os.utime(dest / o, (t, t))
    return ch, look


def dated(exif, when):
    """The capture date the cull worked out (camera data, else a date in the file name) written into a finished
    photo that has none, so photo libraries file it on the right day."""
    from PIL import Image
    if not when:
        return exif
    exif = exif if exif is not None else Image.Exif()
    sub = exif.get_ifd(0x8769)
    if not exif.get(306) and not sub.get(36867):
        stamp = dt.datetime.fromisoformat(when).strftime("%Y:%m:%d %H:%M:%S")
        exif[306] = stamp
        sub[36867] = sub[36868] = stamp
    return exif


TOUCH_KEYS = {"bright": (-100, 100), "warmth": (-100, 100), "tint": (-100, 100), "amt": (0, 100),
              "contrast": (-100, 100), "hi": (-100, 100), "sh": (-100, 100)}


def apply_touch(rec, t, col, looks):
    """Claude's touch for one photo, set while reviewing the previews: {"bright", "warmth", "tint", "amt",
    (contrast, hi, sh), "look", "why"}, the page's own slider units. It only sets where the page starts:
    the user sees ordinary slider positions and can move or reset every one. Returns the look, if set."""
    if not t:
        return None
    for k, (lo, hi) in TOUCH_KEYS.items():
        if t.get(k) is not None:
            col[k] = int(max(lo, min(hi, round(t[k]))))
    if col.get("amt", 100) >= 100:
        col.pop("amt", None)
    lk = t.get("look") if t.get("look") in looks else None
    rec["notes"] = [n for n in rec.get("notes", []) if not n.startswith(("AI: ", "Claude: "))]
    if t.get("why"):
        rec["notes"].append("AI: " + t["why"])
    return lk


def write_pages(a, out, meta, main, extra):
    (out / "edit_index.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    (out / "edit_review.html").write_text(S_.page("edit_review.html", meta, {"__THUMBS__": json.dumps(main)},
                                                       assistant=S_.who(a.studio) if a.studio else "Claude"), encoding="utf-8")
    if a.pages:                                          # the shoot's pages folder
        pg = Path(a.pages).resolve()
        pg.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out / "edit_review.html", pg / "2 Edit.html")
        if extra:
            shutil.copytree(out / "edit_looks", pg / "edit_looks", dirs_exist_ok=True)
        if getattr(a, "shoot", None):
            S_.write_studio_home(a.studio)
        print("    pages -> %s" % pg)


def cmd_touch(a):
    """Write Claude's touch into an edit that is already built (same previews, new starting sliders)."""
    if a.shoot:
        w, pg = S_.local_dirs(a.studio, a.shoot)
        a.out, a.pages = a.out or str(w / "edit"), a.pages or str(pg)
    out = Path(a.out).resolve()
    meta = json.loads((out / "edit_index.json").read_text(encoding="utf-8"))
    main = json.loads((out / "thumbs.json").read_text(encoding="utf-8"))
    touch = json.loads(Path(a.touch).read_text(encoding="utf-8"))
    looks = [l["id"] for l in meta["looks"]]
    n = 0
    for rec in meta["items"]:
        t = touch.get(rec["rel"])
        if not t or rec["status"] != "edited":
            continue
        s0 = meta["start"].setdefault(rec["rel"], {})
        col = dict(s0.get("colour", {}))
        lk = apply_touch(rec, t, col, looks)
        if col:
            s0["colour"] = col
        if lk:
            s0["look"] = lk
        n += 1
    unknown = sorted(set(touch) - {r["rel"] for r in meta["items"]})
    write_pages(a, out, meta, main, (out / "edit_looks").exists())
    print("touch: %d photos%s" % (n, " | not in this edit: %s" % unknown if unknown else ""))


def cmd_finalize(a):
    out, root = Path(a.out).resolve(), Path(a.folder).resolve()
    meta = json.loads((out / "edit_index.json").read_text(encoding="utf-8"))
    d = json.loads(Path(a.decisions).read_text(encoding="utf-8"))
    batch = d.get("look") or meta.get("default_look", "natural")
    gps = S_.settings(root.parents[1]).get("gps_in_finished", True)      # root = <studio>/2 Selected/<shoot>
    dest, used = Path(a.dest).resolve() if a.dest else out / "final", set()
    if dest == root:
        raise SystemExit("the finished photos need their own folder, not the one with the originals")
    jobs, discard = [], [r for r in meta["items"] if d.get("choice", {}).get(r["rel"]) == "discard"]
    for r in meta["items"]:
        if r["status"] != "edited" or r in discard:
            continue
        look = d.get("looks", {}).get(r["rel"], batch)
        if look not in LOOKS:
            raise SystemExit("unknown look %r for %s" % (look, r["rel"]))
        ch = d.get("choice", {}).get(r["rel"], "edit")
        o = r.get("out") or outrel(r["rel"])
        if ch == "original":                             # without its place it is written again, as a JPEG
            o = r["rel"] if gps else str(Path(r["rel"]).with_suffix(".jpg"))
            if r.get("out") and not gps:
                o = r["out"].replace("_e.jpg", ".jpg")
        if o.lower() in used:
            raise SystemExit("nothing made: two photos would be called %s" % o)
        used.add(o.lower())
        jobs.append((root, dest, r, ch, look, d.get("colour", {}).get(r["rel"]), d.get("crop", {}).get(r["rel"]), gps, o))
    done = _run_all(_final, jobs, a.workers)
    n = {}
    for ch, look in done:
        key = "original" if ch == "original" else "%s%s" % (look, " (not straightened)" if ch == "nostraighten" else "")
        n[key] = n.get(key, 0) + 1
    print("final: %d photos %s -> %s" % (len(done), n, dest))
    # photos discarded on the page are not rendered: the page's Apply already moved them to Archive


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--version", action="version", version="edit_assist " + __version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    workers = max(1, min(4, os.cpu_count() or 1))
    r = sub.add_parser("run")
    r.add_argument("folder")
    r.add_argument("--index", required=True, help="the cull's index.json")
    r.add_argument("--out", help="work folder for the edit (default: <studio>/9 Studio files/<shoot>/work/edit)")
    r.add_argument("--studio", required=True, help="local copy of the Photo Studio folder")
    r.add_argument("--shoot", required=True, help="shoot name: photos come from '2 Selected/<shoot>', pages go to 9 Studio files/<shoot>")
    r.add_argument("--title")
    r.add_argument("--assistant", choices=list(S_.ASSISTANTS), help="who is editing (default: settings.json)")
    r.add_argument("--look", choices=list(LOOKS), help="batch look (default: natural)")
    r.add_argument("--touch", help="Claude's per-photo touch, touch.json {rel: {bright, warmth, tint, amt, look, why}}")
    r.add_argument("--no-looks", dest="looks", action="store_false", help="only the batch look")
    r.add_argument("--workers", type=int, default=workers)
    r.add_argument("--pages", help="the shoot's pages folder (default: <studio>/9 Studio files/<shoot>)")
    r.add_argument("--start", help="an earlier edit_decisions.json: its choices start the new page")
    r.set_defaults(fn=cmd_run)
    t = sub.add_parser("touch", help="write Claude's per-photo touch into a built edit, without rendering again")
    t.add_argument("touch", help="touch.json {rel: {bright, warmth, tint, amt, look, why}}")
    t.add_argument("--out", help="the edit's work folder (default with --shoot: <studio>/9 Studio files/<shoot>/work/edit)")
    t.add_argument("--studio")
    t.add_argument("--shoot")
    t.add_argument("--pages")
    t.set_defaults(fn=cmd_touch)
    f = sub.add_parser("finalize")
    f.add_argument("folder")
    f.add_argument("--out", required=True)
    f.add_argument("--decisions", required=True, help="edit_decisions.json from the review page")
    f.add_argument("--workers", type=int, default=workers)
    f.add_argument("--dest", help="write the finished photos here instead of <out>/final")
    f.set_defaults(fn=cmd_finalize)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
