#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfcheck.py - prove the photo-studio tools behave exactly as calibrated before touching real photos.

Runs in a throwaway copy, never on the user's photos:
  0. ask      the scan refuses until the owner's OK is in settings.json; `agree` records it; darktable's
              photo.jpg.xmp travels with its photo; a camera and a phone photo with one number stay two photos.
  1. scan     cull_assist.py scan on the bundled labelled fixtures; every photo's flags must match
              golden.json exactly (a missing flag = a defect the scan would now miss; an extra
              flag = a new false alarm).
  2. phone    with Muse chosen: Claude's OK does not count as Muse's; HEIC photos go through the cull and the
              edit; a Live Photo clip travels with its photo; shut and open eyes are told apart in dark photos
              and on small faces; the pages name Muse; finished photos carry no place when asked.
  1b. coach   every technical fault explained with a fix, with the right numbers.
  3. edit     (the cull's Apply simulated: keepers into 2 Selected/<shoot>) edit_assist.py run: every kept fixture
              previewed, only the crooked one straightened, only the grainy one denoised, corrections within
              limits, sky only outdoors.
  4. looks    every look previewed; Claude's touch lands in the page; finalize lands the right look, B&W,
              crop and straightening on each full-size file, and keeps the capture date.
  5. order    every darktable look applies at the photo's size and keeps its brightness, B&W is mono; look
              strength blends; the page's live sliders = the final maths.
  6. pages    in headless Chromium on a private test folder: the Cull page's Apply empties the inbox into
              Selected, Archive and To delete (count conserved, Undo restores); the Edit page saves choices and its Apply
              moves a discard with its finished copy; with sidecars on, Apply marks each discard rejected in a
              photo.jpg.xmp and Undo takes it back; "keep about N" shows beside the count; the home page lists the shoots; no page throws an error,
              at desktop and tablet width, in light and dark mode.
  7. library  the send / to-delete / to-archive plan: nothing to delete before two copies are confirmed and the
              grace period is over, never the only photo of a scene; the exact-duplicates check.
  8. clean    nothing personal ships: no e-mail address, user folder or drive path in any file, no GPS in a
              fixture, a document is blurred in the Cull page, one version everywhere.

Usage:  python selfcheck.py --models <dir> [--keep <dir>]  [--write-golden]
Exit code 0 = PASS. Anything else: do not run the batch; report which check drifted.
"""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FIX = ROOT / "selfcheck" / "fixtures"
GOLDEN = ROOT / "selfcheck" / "golden.json"
PY = sys.executable
SHOOT = "2026-01-01 Self-check"
PLACE = ["--tz", "Europe/Rome", "--home", "45,10"]   # where and when the fixtures were "taken": a round-number point, not a real place


def run(*args):
    r = subprocess.run([PY, *map(str, args)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-2000:], r.stderr[-3000:])
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", required=True)
    ap.add_argument("--keep", help="keep the scratch copy here (default: temp, deleted)")
    ap.add_argument("--write-golden", action="store_true", help="maintainer only: record current flags as golden")
    a = ap.parse_args()
    sys.path.insert(0, str(HERE))
    import cull_assist
    print("photo-studio self-check, tools version", cull_assist.__version__)
    base = Path(a.keep) if a.keep else Path(tempfile.mkdtemp(prefix="ps_selfcheck_"))
    studio = base / "studio"
    if studio.exists():
        shutil.rmtree(studio)
    lib = studio / "1 Inbox"
    shutil.copytree(FIX, lib)
    sargs = ["--studio", studio, "--shoot", SHOOT]
    work = studio / "9 Studio files" / SHOOT / "work"
    fails = []

    from concurrent.futures import ThreadPoolExecutor
    phone = ThreadPoolExecutor(1).submit(step_phone, base, a.models)      # its own studio: runs beside the rest

    # 0. ask first: no OK in settings.json, no scan; `agree` records it
    import subprocess as _sp0
    r0 = _sp0.run([PY, str(HERE / "cull_assist.py"), "scan", str(lib), "--recursive", *map(str, sargs), "--models", a.models, *PLACE],
                  capture_output=True, text=True)
    asked = r0.returncode == 4 and not (work / "index.json").exists()
    run(HERE / "cull_assist.py", "agree", "--studio", studio)
    import studio as S0
    asked = asked and S0.agreed(studio)
    side = studio / "_side"
    side.mkdir()
    for n in ("a.jpg", "a.jpg.xmp", "b.jpg", "b.xmp", "c.jpg", "c.CR2", "c.HEIC", "c.MOV", "c.HEIC.xmp", "d.CR2"):
        (side / n).write_bytes(b"x")
    grp = {it["rel"]: it["companions"] for it in cull_assist.list_items(side, False)}
    shutil.rmtree(side)
    if not asked:
        fails.append("ask: the scan should refuse until the owner's OK is recorded, and agree should record it")
    want = {"a.jpg": ["a.jpg.xmp"], "b.jpg": ["b.xmp"], "c.jpg": ["c.CR2"], "c.HEIC": ["c.HEIC.xmp", "c.MOV"], "d.CR2": []}
    if grp != want:
        fails.append("ask: sidecars, RAWs and clips should travel with their own photo, and no photo hide behind another %s" % grp)
    print("0 ask    %s" % ("OK" if asked and grp == want else "FAIL"))

    # 1. scan
    r = run(HERE / "cull_assist.py", "scan", lib, "--recursive", *sargs, "--models", a.models, *PLACE)
    if r.returncode != 0:
        print("FAIL scan crashed"); sys.exit(3)
    items = json.loads((work / "index.json").read_text(encoding="utf-8"))["items"]
    got = {it["rel"]: sorted(it["flags"]) for it in items}
    if a.write_golden:
        GOLDEN.write_text(json.dumps({"version": cull_assist.__version__, "flags": dict(sorted(got.items()))},
                                     indent=1), encoding="utf-8")
        print("golden written:", len(got), "photos")
    gold = json.loads(GOLDEN.read_text(encoding="utf-8"))["flags"]
    for rel in sorted(set(gold) | set(got)):
        g, w = set(gold.get(rel, ["<absent>"])), set(got.get(rel, ["<absent>"]))
        if g != w:
            fails.append("scan %s: missing %s, unexpected %s" % (rel, sorted(g - w), sorted(w - g)))
    print("1 scan   %d photos, %s" % (len(got), "OK" if not fails else "%d mismatches" % len(fails)))

    # 1b. coaching: every technical fault is explained with a fix, and the numbers are right
    import coach
    cf = []
    explained = {"BLUR", "SOFT", "MOTION?", "FOCUS_BEHIND", "EYES_CLOSED", "FACE_CUT", "UNDER", "OVER", "BLOWN",
                 "HARSH", "NOISE", "TILT", "HAZE", "FINGER?", "ACCIDENT"}
    for it in items:
        c = it.get("coach") or {}
        if explained & set(it["flags"]) and not c.get("note") and not all(x.get("fix") for x in c.get("issues", [])[:1]):
            cf.append("coach %s: flags %s but no fix" % (it["rel"], sorted(explained & set(it["flags"]))))
    shake = coach.advise({"flags": ["BLUR"], "tags": ["PEOPLE"], "exif": {"exposure": 1 / 8, "fnumber": 5.6, "iso": 400,
                                                                           "focal": 50, "focal35": 80}})
    fx = shake["issues"][0]["fix"] if shake["issues"] else ""
    if "1/250 s" not in fx or "ISO from 400 to 3200" not in fx or "f/2.8" not in fx:
        cf.append("coach: 1/8 s at 50 mm f/5.6 with a person should ask for 1/250 s, ISO 3200 and f/2.8, got: " + fx)
    fails += cf
    print("1b coach %s" % ("OK" if not cf else "FAIL"))

    # the cull's Apply (the page does it; tested in 7): keepers into 2 Selected/<shoot> under their flat names
    kept = [rel for rel, f in got.items() if not f or f in (["TILT"], ["NOISE"])]   # tilt tests straightening, noise tests denoise
    keep_dir = studio / "2 Selected" / SHOOT
    keep_dir.mkdir(parents=True)
    for it in items:
        for r_ in [it["rel"]] + it.get("companions", []):
            dst = (keep_dir if it["rel"] in kept else studio / "7 Archive" / SHOOT) / r_.replace("/", "_")
            dst.parent.mkdir(parents=True, exist_ok=True)
            if (lib / r_).exists():
                shutil.move(str(lib / r_), str(dst))
    kept = [k.replace("/", "_") for k in kept]
    got = {k.replace("/", "_"): v for k, v in got.items()}

    # 3-6. edit stage (stops at the first step that cannot run)
    import pipeline
    untried = ""
    colour = bool(pipeline.dt_cli())                     # without darktable only Natural is offered, so only Natural is proved
    for name, step in (("3 edit ", step_edit), ("4 looks", step_looks), ("5 order", step_order), ("6 pages", step_pages)):
        if not colour and name[0] in "45":
            print("%s  SKIPPED: no darktable, offer only the Natural look" % name)
            continue
        f = step(base, keep_dir, work, got, kept, sargs)
        if f is None:
            print("%s  SKIPPED: no Node with Playwright, the pages were not tried" % name)
            untried = " (the pages were not tried: Node or Playwright is missing)"
            continue
        fails += f
        print("%s  %s" % (name, "OK" if not f else "FAIL"))
        if f and name.startswith("3"):
            break

    f = phone.result()
    fails += f
    print("2 phone  %s" % ("OK" if not f else "FAIL"))
    for name, step in (("7 library", step_icloud), ("8 clean ", lambda b: step_clean(b, work))):
        f = step(base)
        fails += f
        print("%s %s" % (name, "OK" if not f else "FAIL"))

    if not a.keep:
        shutil.rmtree(base, ignore_errors=True)
    if fails:
        print("\nSELF-CHECK FAILED (%d):" % len(fails))
        for f in fails:
            print("  -", f)
        sys.exit(1)
    print("\nSELF-CHECK PASSED" + ("" if colour else " (Natural look only: darktable is missing)") + untried)


def _rd(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def step_icloud(base):
    """stage 4: an original with an _e copy and a discard go to "To delete", photos not in iCloud do not;
    duplicates only when the content is the same (same size is not enough), the "(1)" copy goes."""
    import icloud as IC
    shutil.rmtree(base / "ic", ignore_errors=True)
    w = base / "ic" / "work"
    (w / "edit").mkdir(parents=True)
    (w / "index.json").write_text(json.dumps({"title": "S", "items": [{"rel": r, "time": "2026-01-0%d" % i, "bytes": 10} for i, r in
                                  enumerate(["A.HEIC", "B.JPG", "C.JPG", "D.JPG", "E.JPG"], 1)]}))
    (w / "page_moves_cull.json").write_text(json.dumps({"moves": [["1 Inbox/C.JPG", "7 Archive/S/C.JPG"]]}))
    (w / "edit" / "edit_decisions.json").write_text(json.dumps({"choice": {"D.JPG": "discard"}}))
    lst = [{"name": n, "size": 10, "type": "file"} for n in ("A.HEIC", "C.JPG", "X.jpg")] + [{"name": "E.HEIC", "size": 99, "type": "file"}]
    r, f = IC.plan(w, ["A_e.jpg", "B_e.jpg", "E_e.jpg"], lst), []    # E.HEIC: same number, other camera, other photo
    if r["send"] != ["A_e.jpg", "B_e.jpg", "E_e.jpg"] or sorted(d["name"] for d in r["to_archive"]) != ["A.HEIC", "C.JPG"] or r["to_delete"]:
        f.append("icloud plan: %s" % r)
    f += _rubbish_checks(base / "ic")
    st = base / "ic" / "staged"
    st.mkdir()
    for n, b_ in (("P.jpg", b"same"), ("P(1).jpg", b"same"), ("Q.jpg", b"diff")):
        (st / n).write_bytes(b_)
    d = IC.dupes([{"name": n, "size": 4} for n in ("P(1).jpg", "P.jpg", "Q.jpg")], st)
    if d != [{"keep": "P.jpg", "to_delete": ["P(1).jpg"]}]:
        f.append("icloud dupes: %s" % d)
    out, summary = IC.albums_page({"updated": "1 Jan 2026", "albums": [{"name": "A", "files": ["P.jpg", "Q.jpg"]}],
                                   "to_delete": [{"name": "P(1).jpg", "why": "copy", "group": "Duplicates"}]}, st, base / "ic" / "studio")
    if "1 albums" not in summary or "__DATA__" in out.read_text(encoding="utf-8"):
        f.append("library: the albums mirror page was not built (%s)" % summary)
    return f


def _rubbish_checks(base):
    """What is listed for deletion, and when; the backup check; originals to Archive and back."""
    import datetime as dt
    import icloud as IC, studio as S_
    f, sh = [], "2026-01-01 R"
    st, bk = base / "pc", base / "disk"
    w = st / "9 Studio files" / sh / "work"
    w.mkdir(parents=True)
    to = {"keep.jpg": "2 Selected", "blur.jpg": "8 To delete", "copy.jpg": "8 To delete", "only.jpg": "7 Archive", "a/twin.jpg": "8 To delete",
          "b/twin.jpg": "7 Archive"}
    fl = {"blur.jpg": ["BLUR"], "copy.jpg": ["DUP_EXACT"], "only.jpg": ["BLUR"], "a/twin.jpg": ["UNDER"]}
    items = [{"i": i, "rel": r, "flags": fl.get(r, []), "bytes": 100 + i, "time": "2026-01-01T10:00:%02d" % i} for i, r in enumerate(to)]
    (w / "index.json").write_text(json.dumps({"title": sh, "items": items}))
    mv = {r: "%s/%s/%s" % (d, sh, S_.flat(r)) for r, d in to.items()}
    (w / "page_moves_cull.json").write_text(json.dumps({"when": "2026-01-02T10:00:00Z", "moves": [["1 Inbox/" + r, d] for r, d in mv.items()]}))
    for d in mv.values():
        for root in [st] + [bk] * (not d.startswith("8")):   # what is to be deleted needs no second copy
            (root / d).parent.mkdir(parents=True, exist_ok=True)
            (root / d).write_bytes(d.encode())
    lib = [{"name": Path(it["rel"]).name, "size": it["bytes"]} for it in items]
    go = lambda c, day: IC.plan(w, [], lib, None, c, dt.date(2026, *day))
    names = lambda r, k: sorted(d["name"] for d in r[k])
    c = IC.copies(st, bk, sh)
    late, early, blind = go(c, (3, 1)), go(c, (1, 20)), go(None, (3, 1))
    if not c["ok"] or names(late, "to_delete") != ["blur.jpg", "copy.jpg"] or "only.jpg" not in names(late, "to_archive") \
            or names(late, "to_delete_on_pc") != sorted(mv[r] for r in ("a/twin.jpg", "blur.jpg", "copy.jpg")):
        f.append("rubbish: wrong list %s %s" % (c, late))
    if any(r["to_delete"] or r["to_delete_on_pc"] or not r["waiting_for"] for r in (early, blind)):
        f.append("rubbish: listed before the grace period or without a second copy")
    try:                                                 # originals leave Selected only when finished, and can come back
        S_.archive(st, sh)
        f.append("archive: moved originals that have no finished copy")
    except SystemExit:
        pass
    for root in (st, bk):
        (root / "3 Finished" / sh).mkdir(parents=True)
        (root / "3 Finished" / sh / "keep_e.jpg").write_bytes(b"done")
    S_.archive(st, sh)
    moved = (st / "7 Archive" / sh / "keep.jpg").exists() and not (st / mv["keep.jpg"]).exists()
    if not moved or not IC.copies(st, bk, sh)["ok"]:     # the backup still has it in Selected: same content, still safe
        f.append("archive: the original did not move to Archive, or its backup copy was lost sight of")
    S_.archive(st, sh, undo=True)
    if not (st / mv["keep.jpg"]).exists():
        f.append("archive: undo did not bring the original back")
    al, arch = w / "archived.json", "7 Archive/%s/" % sh
    kj, k2 = st / mv["keep.jpg"], st / "2 Selected" / sh / "keep.CR2"
    k2.write_bytes(b"raw")                               # an archive cut short: one file moved, the other not
    (st / arch / "keep.jpg").write_bytes(kj.read_bytes())
    kj.unlink()
    al.write_text(json.dumps([["2 Selected/%s/%s" % (sh, n), arch + n] for n in ("keep.jpg", "keep.CR2")]))
    S_.archive(st, sh)                                   # finishes the rest, and undo still knows both
    done = not k2.exists() and (st / arch / "keep.CR2").exists()
    S_.archive(st, sh, undo=True)
    if not done or not kj.exists() or not k2.exists():
        f.append("archive: one cut short should be finished and undone whole")
    k2.unlink()
    (base / "outside.txt").write_text("x")
    al.write_text(json.dumps([["2 Selected/%s/x.txt" % sh, "../outside.txt"]]))
    try:
        S_.archive(st, sh, undo=True)
    except SystemExit:
        pass
    if not (base / "outside.txt").exists():
        f.append("archive: undo took a file from outside the studio")
    al.unlink()
    c = dict(IC.copies(st, bk, sh))
    old = dict(c, when="2026-01-01T00:00:00")
    if not c["ok"] or not go(c, (3, 1))["to_delete"] or go(old, (3, 1))["to_delete"] or IC.plan(w, ["new_e.jpg"], lib, None, c, dt.date(2026, 3, 1))["to_delete"]:
        f.append("rubbish: a backup check older than the last Apply, or without a finished photo, should not count")
    if late["to_check"] != ["twin.jpg", "twin.jpg"]:
        f.append("rubbish: two photos with one name should be left for the owner to check %s" % late["to_check"])
    log = json.loads((w / "page_moves_cull.json").read_text())
    (w / "page_moves_cull.json").write_text(json.dumps(dict(log, moves=log["moves"] + [["1 Inbox/blur.MOV", arch + "blur.MOV"]])))
    if "blur.jpg" not in names(go(c, (3, 1)), "to_delete"):
        f.append("rubbish: a clip kept in Archive hid its failed photo from the list")
    (w / "page_moves_cull.json").write_text(json.dumps(dict(log, complete=False)))
    if go(c, (3, 1))["to_delete"]:
        f.append("rubbish: an Apply cut short should list nothing")
    (w / "page_moves_cull.json").write_text(json.dumps(log))
    (bk / mv["only.jpg"]).write_bytes(b"?" * len(mv["only.jpg"]))      # same size, other content
    (bk / mv["keep.jpg"]).unlink()
    c = IC.copies(st, bk, sh)
    if c["ok"] or c["missing"] != [mv["keep.jpg"]] or c["different"] != [mv["only.jpg"]] or go(c, (3, 1))["to_delete"]:
        f.append("rubbish: a missing or damaged backup copy went unnoticed %s" % c)
    bad, new = bk / mv["only.jpg"], base / "new_disk"
    c = IC.copies(st, bk, sh, copy=True)                 # adds the missing one, to Archive; the damaged one is reported, not replaced
    if c["missing"] or c["different"] != [mv["only.jpg"]] or bad.read_bytes()[:1] != b"?" or not (bk / "7 Archive" / sh / "keep.jpg").exists():
        f.append("backup: should add what is missing and never replace a file %s" % c)
    new.mkdir()
    c = IC.copies(st, new, sh, copy=True)
    got = sorted(p.relative_to(new).as_posix() for p in new.rglob("*") if p.is_file())
    if not c["ok"] or got != sorted(["3 Finished/%s/keep_e.jpg" % sh] + ["7 Archive/%s/%s" % (sh, n) for n in ("b_twin.jpg", "keep.jpg", "only.jpg")]):
        f.append("backup: a new backup should hold Finished and Archive only %s %s" % (c, got))
    return f


def step_phone(base, models):
    """A small studio worked by Muse, with iPhone-style files made here from the test pictures."""
    import numpy as np
    import pillow_heif
    from PIL import Image
    import pipeline as PL, studio as S_
    pillow_heif.register_heif_opener()
    f, st, sh = [], base / "phone", "2026-01-01 Phone"
    shutil.rmtree(st, ignore_errors=True)
    box = st / "1 Inbox"
    box.mkdir(parents=True)
    for n, (name, src) in enumerate((("open", "IMG_0100.jpg"), ("shut", "IMG_0101.jpg"))):
        im = Image.open(FIX / "09" / src).convert("RGB")
        ex = Image.Exif()
        ex[306], ex[271] = "2026:01:01 10:0%d:00" % n, "Apple"
        ex.get_ifd(0x8769)[36867] = ex[306]
        ex.get_ifd(0x8825).update({1: "N", 2: (45.0, 0.0, 0.0), 3: "E", 4: (10.0, 0.0, 0.0)})
        im.save(box / (name + ".HEIC"), quality=92, exif=ex.tobytes())
        dark = Image.fromarray((153 * (np.asarray(im) / 255.0) ** 2.2).astype(np.uint8))
        small = Image.new("RGB", im.size, (120, 125, 120))
        small.paste(im.resize((im.width * 3 // 10,) * 2), (80, 160))
        dark.save(box / (name + "_dark.jpg"), quality=92, exif=ex.tobytes())
        small.save(box / (name + "_small.jpg"), quality=92, exif=ex.tobytes())
    Image.open(FIX / "09" / "IMG_0001.jpg").save(box / "open.jpg", quality=92)      # the camera's photo with the same number
    (box / "raw.CR2").write_bytes(b"no JPEG next to it" * 99)
    (box / "open.MOV").write_bytes(b"clip")
    (box / "holiday.mov").write_bytes(b"video")
    S_.agree(st, "2026-01-01")                           # the yes given to Claude...
    scan = [PY, HERE / "cull_assist.py", "scan", box, "--studio", st, "--shoot", sh, "--models", models, *PLACE]
    r = subprocess.run([*map(str, scan), "--assistant", "Muse"], capture_output=True, text=True)
    if r.returncode != 4 or "Muse's workspace" not in r.stdout:
        return ["phone: ...is not a yes to Muse: the scan should stop and ask"]
    run(HERE / "cull_assist.py", "agree", "--studio", st, "--assistant", "Muse")
    if run(*scan[1:]).returncode:
        return ["phone: the scan failed"]
    w = st / "9 Studio files" / sh / "work"
    items = {it["rel"]: it for it in _rd(w / "index.json")["items"]}
    wrong = [r_ for r_, it in items.items() if ("EYES_CLOSED" in it["flags"]) != r_.startswith("shut")]
    if len(items) != 8 or wrong:
        f.append("phone: %d photos, eyes judged wrong on %s" % (len(items), wrong))
    if items["open.HEIC"]["companions"] != ["open.MOV"]:
        f.append("phone: the Live Photo clip does not travel with its photo")
    page = (st / "9 Studio files" / sh / "1 Cull.html").read_text(encoding="utf-8")
    priv = (st / "Where your photos go.html").read_text(encoding="utf-8")
    if "Claude" in page + priv or "Tell Muse" not in page or "Meta’s privacy policy" not in priv:
        f.append("phone: the pages should name Muse, and only Muse")
    mv = [["1 Inbox/" + p, "%s/%s/%s" % ("2 Selected" if it["rel"].endswith(("HEIC", "open.jpg", "CR2")) else "7 Archive", sh, p)]
          for it in items.values() for p in [it["rel"]] + it["companions"]]
    (w / "page_moves_cull.json").write_text(json.dumps({"when": "2026-01-01T10:00:00Z", "moves": mv}))
    run(HERE / "cull_assist.py", "apply", w / "page_moves_cull.json", "--studio", st)
    sel = st / "2 Selected" / sh
    if sorted(p.name for p in sel.glob("*")) != ["open.HEIC", "open.MOV", "open.jpg", "raw.CR2", "shut.HEIC"] or [p.name for p in box.glob("*")] != ["holiday.mov"]:
        return f + ["phone: Apply was not repeated correctly"]
    try:
        S_.apply_moves(st, {"moves": [["1 Inbox/holiday.mov", "7 Archive/holiday.mov"], ["1 Inbox/x.mov", "../x.mov"]]})
        f.append("phone: a move out of the studio folder was accepted")
    except SystemExit:
        if not (box / "holiday.mov").exists():
            f.append("phone: a refused list of moves was half done")
    S_._set(st, gps_in_finished=False)
    eo = w / "edit"
    if run(HERE / "edit_assist.py", "run", sel, "--index", w / "index.json", "--studio", st, "--shoot", sh, "--no-looks").returncode:
        return f + ["phone: the edit failed on HEIC"]
    (eo / "edit_decisions.json").write_text(json.dumps({"look": "natural", "choice": {"shut.HEIC": "original"}}))
    run(HERE / "edit_assist.py", "finalize", sel, "--out", eo, "--decisions", eo / "edit_decisions.json")
    if not PL.load(sel / "open.HEIC")[1].get_ifd(0x8825):
        f.append("phone: the test photo lost its place before the test")
    made = sorted(p.name for p in (eo / "final").glob("*"))
    twin = next((i["out"] for i in _rd(eo / "edit_index.json")["items"] if i.get("out")), "")
    if len(made) != 3 or twin not in made or "open_e.jpg" not in made:
        f.append("phone: two photos with one number should give two finished photos, and a RAW alone none %s" % made)
    heic = twin if "HEIC" in twin else "open_e.jpg"
    shutil.copytree(eo / "final", st / "3 Finished" / sh)
    (st / "3 Finished" / sh / twin).unlink()
    try:
        S_.archive(st, sh)
        f.append("phone: archived although one of the two photos with the same number has no finished copy")
    except SystemExit:
        pass
    for n in (heic, "shut.jpg"):
        p = eo / "final" / n
        ex = Image.open(p).getexif() if p.exists() else {}
        if not ex or ex.get_ifd(0x8825) or 0x8825 in ex or ex.get(306, "")[:10] != "2026:01:01":
            f.append("phone: %s should exist, keep its date and carry no place" % n)
    return f


def step_clean(base, work):
    """Nothing personal ships with the plugin, and a document never shows in a page."""
    import re
    from PIL import Image
    f = []
    rx = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}|[A-Za-z]:\\(?:Users|Documents)|/Users/[a-z]|/home/[a-z]+/", re.I)
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or ".git" in p.parts or p.suffix.lower() in (".jpg", ".png", ".db", ".onnx", ".pyc"):
            continue
        hit = rx.search(p.read_text(encoding="utf-8", errors="ignore").replace("noreply@", ""))
        key = re.search(r"(?im)^\S*(secret|password|api_?key|token)\s*[=:]\s*[\w-]{12,}\s*$", p.read_text(encoding="utf-8", errors="ignore"))
        if key:
            f.append("clean: %s holds a secret" % p.relative_to(ROOT))
        if hit:
            f.append("clean: %s holds %r" % (p.relative_to(ROOT), hit.group(0)))
    for p in sorted(FIX.rglob("*.jpg")):
        if Image.open(p).getexif().get_ifd(0x8825):
            f.append("clean: fixture %s carries GPS" % p.relative_to(FIX))
    import studio as S_
    vers = set(re.findall(r"\b0\.\d+\.\d+\b", (ROOT / "README.md").read_text(encoding="utf-8").split("## Changes")[0]))
    if vers - {S_.VERSION}:
        f.append("clean: README names version %s, plugin.json says %s" % (sorted(vers), S_.VERSION))
    page = (work / "cull.html").read_text(encoding="utf-8")
    idx = _rd(work / "index.json")
    doc = next((it for it in idx["items"] if "DOCUMENT" in it["flags"]), None)
    if doc is None or ('"%d": "data:image' % doc["i"]) in page[page.index("BIG="):page.index(",TF=")]:
        f.append("clean: the document fixture should be in the Cull page blurred only")
    return f


def step_edit(base, lib, work, got, kept, sargs):
    """run: previews for every kept photo; only the crooked fixture straightened, only the grainy one
    denoised; corrections within their limits; sky only outdoors."""
    r = run(HERE / "edit_assist.py", "run", lib, "--index", work / "index.json", *sargs, "--title", "self-check")
    if r.returncode != 0:
        return ["edit: edit_assist run failed"]
    ei, f = _rd(work / "edit" / "edit_index.json"), []
    rows = {x["rel"]: x for x in ei["items"]}
    if sorted(rows) != sorted(kept) or any(x["status"] != "edited" for x in rows.values()):
        f.append("edit: not every kept photo was edited")
    want = {rel for rel in kept if got[rel] == ["TILT"]}
    done = {rel for rel, x in rows.items() if x.get("straightened")}
    if done != want:
        f.append("edit: straightened %s, expected %s" % (sorted(done), sorted(want)))
    adj = {rel: x.get("adjust", {}) for rel, x in rows.items()}
    dn = {rel for rel, v in adj.items() if v.get("dn")}
    if dn != {rel for rel in kept if got[rel] == ["NOISE"]}:
        f.append("edit: denoised %s" % sorted(dn))
    big = [rel for rel, v in adj.items() if "ev" in v or abs(v.get("da", 0)) > 3 or abs(v.get("db", 0)) > 3]
    if big:
        f.append("edit: corrections beyond their limits (or exposure planned) on %s" % big)
    indoor_sky = [rel for rel, x in rows.items() if adj[rel].get("sky") and "INDOOR" in x.get("tags", [])]
    if indoor_sky or not any(v.get("sky") for v in adj.values()):
        f.append("edit: sky on indoor photos %s, or on no photo at all" % indoor_sky)
    return f


def step_looks(base, lib, work, got, kept, sargs):
    """Every look previewed (batch look in the page, others in their files, with and without
    corrections); finalize lands the right look, colour, switch and straightening on each file."""
    import numpy as np
    from PIL import Image
    import pipeline as PL
    eout, f = work / "edit", []
    ei = _rd(eout / "edit_index.json")
    for k in PL.LOOKS:
        if k == ei["default_look"]:
            continue
        p = eout / "edit_looks" / ("%s.js" % k)
        if not p.exists() or p.read_text(encoding="utf-8").count('"L": "data:image') != len(kept):
            f.append("looks: %s previews missing" % k)
    # the assistant's per-photo touch: written into the built edit, the page starts from it, the user's own choice wins
    t_rel = sorted(kept)[0]
    (base / "touch.json").write_text(json.dumps({t_rel: {"bright": 25, "warmth": -10, "amt": 60, "look": "classic_chrome",
                                                         "why": "a touch brighter"}}), encoding="utf-8")
    r = run(HERE / "edit_assist.py", "touch", base / "touch.json", "--out", eout)
    s0 = _rd(eout / "edit_index.json")["start"].get(t_rel, {})
    note = next((x["notes"] for x in _rd(eout / "edit_index.json")["items"] if x["rel"] == t_rel), [])
    if r.returncode or s0.get("look") != "classic_chrome" or s0.get("colour", {}).get("bright") != 25 \
            or s0.get("colour", {}).get("amt") != 60 or "AI: a touch brighter" not in note \
            or '"bright": 25' not in (eout / "edit_review.html").read_text(encoding="utf-8"):
        f.append("looks: touch not written into the page (%s)" % s0)
    tilt =next((x["rel"] for x in ei["items"] if x.get("straightened")), None)
    others = [rel for rel in kept if rel != tilt]
    with_sky = next((x["rel"] for x in ei["items"] if x.get("adjust", {}).get("sky") and x["rel"] not in (tilt, others[0])), None)
    dropped = next(rel for rel in others[2:] if rel != with_sky)
    cropped = next(rel for rel in others[1:] if rel not in (with_sky, dropped))
    moved = next(rel for rel in others[2:] if rel not in (with_sky, dropped, cropped))
    d = {"look": "classic_chrome", "looks": {others[0]: "hicontrast_bw"}, "choice": {dropped: "discard"},
         "colour": {}, "crop": {cropped: "1:1", moved: {"ar": "free", "b": [0.1, 0.2, 0.5, 0.4]}}}
    (eout / "edit_decisions.json").write_text(json.dumps(d), encoding="utf-8")
    r = run(HERE / "edit_assist.py", "finalize", lib, "--out", eout, "--decisions", eout / "edit_decisions.json")
    fin = eout / "final"
    if r.returncode != 0 or len(list(fin.rglob("*.jpg"))) != len(kept) - 1:
        return f + ["looks: finalize failed or wrong file count (a photo discarded in the edit must not be rendered)"]
    for fp in sorted(fin.rglob("*.jpg")):                # every finished photo carries its capture date
        ex = Image.open(fp).getexif()
        if not (ex.get(306) or ex.get_ifd(0x8769).get(36867)):
            f.append("looks: the finished %s has no capture date" % fp.name)
    for rel, mono in [(others[0], True), (others[1], False)]:
        x = np.asarray(Image.open(fin / PL.outrel(rel)).convert("RGB")).astype(int)
        if (np.abs(x[..., 0] - x[..., 2]).mean() < 1.5) != mono:
            f.append("looks: %s should %sbe black and white" % (rel, "" if mono else "not "))
    w_, h_ = Image.open(fin / PL.outrel(cropped)).size
    if abs(w_ - h_) > 2:
        f.append("looks: the 1:1 crop on %s came out %dx%d" % (cropped, w_, h_))
    w0, h0 = PL.load(lib / moved)[0].size                # a frame moved and sized by hand lands exactly
    w1, h1 = Image.open(fin / PL.outrel(moved)).size
    if abs(w1 - 0.5 * w0) > 3 or abs(h1 - 0.4 * h0) > 3:
        f.append("looks: the hand-placed crop on %s came out %dx%d, expected %dx%d" % (moved, w1, h1, 0.5 * w0, 0.4 * h0))
    fp = fin / PL.outrel(moved)                          # finished = _e name + EXIF tag, and the scan knows it
    if not fp.stem.endswith("_e") or not PL.is_studio_edit(fp) or not str(Image.open(fp).getexif().get(0x0131, "")).startswith("photo-studio"):
        f.append("looks: the finished photo is not marked as edited (%s)" % fp.name)
    if tilt and Image.open(lib / tilt).size == Image.open(fin / PL.outrel(tilt)).size:
        f.append("looks: %s was not straightened" % tilt)
    return f


def step_order(base, lib, work, got, kept, sargs):
    """Every darktable look applies and keeps the photo's brightness; the sky fix leaves no halo; suggestions only
    in clear cases; look strength is a blend; the page's live sliders = the final maths."""
    import shutil as _sh, subprocess as _sp
    import numpy as np
    import pipeline as PL
    eout, f = work / "edit", []
    im, _ = PL.load(lib / sorted(kept)[0])
    im.thumbnail((900, 900))
    if not PL.dt_cli():                                 # the colour looks are darktable styles
        f.append("order: darktable-cli not found: the colour looks cannot render")
    else:
        nat = np.asarray(PL.render(im, "natural", {})).astype(float)
        for k in PL.DT_STYLES:
            o = np.asarray(PL.render(im, k, {})).astype(float)
            if o.shape != nat.shape or np.abs(o - nat).mean() < 2:
                f.append("order: darktable look %s did not apply (size %s, change %.1f)" % (k, o.shape, np.abs(o - nat).mean()))
            if k == "hicontrast_bw" and np.abs(o[..., 0] - o[..., 2]).mean() > 2:
                f.append("order: Hi-contrast B&W is not black and white")
        shift = {k: [] for k in PL.DT_STYLES}            # looks v3: brightness-neutral (calibrated on 8 photos)
        for rel in sorted(kept)[:4]:
            im2, _ = PL.load(lib / rel)
            im2.thumbnail((500, 500))
            n2 = np.median(np.asarray(PL.render(im2, "natural", {})).mean(-1))
            for k in PL.DT_STYLES:
                shift[k].append(np.median(np.asarray(PL.render(im2, k, {})).mean(-1)) - n2)
        for k, v in shift.items():
            if abs(np.mean(v)) > 18:                     # catches a lift coming back (v2's +0.4 EV was ~+28);
                # the curves still move bright test photos ~+12, the calibration photos by under 1
                f.append("order: %s shifts the brightness by %+.0f levels on average" % (k, np.mean(v)))
    # sky: no halo, no grey mud: a dark head against a blown white background
    t = np.full((400, 600, 3), 0.99, np.float32)
    yy, xx = np.mgrid[0:400, 0:600]
    t[((xx - 300) ** 2 + (yy - 330) ** 2) < 140 ** 2] = 0.15
    ts = PL.sky_hook(PL.Image.fromarray((t * 255).astype(np.uint8)), True)(t)
    ring = ((xx - 300) ** 2 + (yy - 330) ** 2 > 145 ** 2) & ((xx - 300) ** 2 + (yy - 330) ** 2 < 190 ** 2)
    if np.abs(ts - t)[ring].max() > 0.02 or np.abs(ts - t)[:60].max() > 0.02:
        f.append("order: the sky correction changes a blown background or leaves a ring around the subject")
    import plan as PN                                   # suggested slider values: only clear cases, never on purpose-dark
    dark = PL.Image.fromarray(np.full((120, 160, 3), [12, 12, 14], np.uint8))
    sg, sg_low = PN.suggest(dark, ["PEOPLE"]), PN.suggest(dark, ["LOWKEY"])
    if not sg.get("sh") or sg_low or PN.suggest(PL.Image.fromarray(np.full((120, 160, 3), 128, np.uint8)), []):
        f.append("order: suggested values wrong (dark %s, low-key %s)" % (sg, sg_low))
    sliders = {"bright": 35, "contrast": -40, "hi": -60, "sh": 50, "whites": 40, "blacks": -50, "warmth": 60, "tint": -30,
               "vib": 45, "sat": -30}
    a0 = np.asarray(im).astype(np.float32) / 255
    py = PL.user_px(a0, sliders)
    blend = np.asarray(PL.render(im, "classic_chrome", {}, colour={"amt": 0}))
    plain = np.asarray(PL.render(im, "classic_chrome", {}, colour={"amt": 100}))
    half = np.asarray(PL.render(im, "classic_chrome", {}, colour={"amt": 50})).astype(np.float32)
    if np.abs(blend.astype(np.float32) - np.asarray(im)).mean() > 1.0 or \
            np.abs(half - (blend.astype(np.float32) + plain) / 2).mean() > 1.0:
        f.append("order: look strength is not a blend of the photo and the look")
    page = (eout / "edit_review.html").read_text(encoding="utf-8")
    js = page[page.index("const SL="):page.index("const CC={}")].replace("adjPx(d,o,c)", "colourPx(d,c,o)")
    node = _sh.which("node")
    if node:
        raw = (a0 * 255 + 0.5).astype(np.uint8)
        rgba = np.concatenate([raw, np.full(raw.shape[:2] + (1,), 255, np.uint8)], -1)
        (base / "px.bin").write_bytes(rgba.tobytes())
        prog = js + ";const fs=require('fs');const d=new Uint8ClampedArray(fs.readFileSync(%r));colourPx(d,%s,null);fs.writeFileSync(%r,d)" % (
            str(base / "px.bin"), json.dumps(sliders), str(base / "px_out.bin"))
        rr = _sp.run([node, "-e", prog], capture_output=True, text=True)
        if rr.returncode != 0:
            f.append("order: page colour code failed in node: %s" % rr.stderr[-300:])
        else:
            jsout = np.frombuffer((base / "px_out.bin").read_bytes(), np.uint8).reshape(rgba.shape)[..., :3].astype(np.float32)
            diff = np.abs(jsout - np.clip(py * 255, 0, 255)).mean()
            if diff > 1.5:
                f.append("order: page colour preview differs from the final render (%.2f levels)" % diff)
    return f


PAGES_JS = r"""
const { chromium } = require('playwright');
(async () => {const b = await chromium.launch(process.env.PW_CHROMIUM ? {executablePath: process.env.PW_CHROMIUM} : {});
 const out = {}; const p = await b.newPage(); const errs = []; p.on('pageerror', e => errs.push(e.message));
 const SP = {shoot: 'S', work: '9 Studio files/S/work', src: '1 Inbox', keep: '2 Selected/S', discard: '7 Archive/S', rubbish: '8 To delete/S', edited: '3 Finished/S', flat: true};
 const prep = async (files, mark) => p.evaluate(async ([files, mark]) => { const root = await navigator.storage.getDirectory();
   for await (const [k] of root.entries()) await root.removeEntry(k, {recursive: true});
   await root.getDirectoryHandle(mark, {create: true});
   for (const path of files) { const a = path.split('/'); const f = a.pop(); let d = root;
     for (const x of a) d = await d.getDirectoryHandle(x, {create: true});
     const w = await (await d.getFileHandle(f, {create: true})).createWritable(); await w.write('x'.repeat(777)); await w.close() }
   FS.h = root; FS.name = 'test' }, [files, mark]);
 const cnt = async d => p.evaluate(async d => { try { return await fsCount(await fsDir(d), false) } catch (e) { return 0 } }, d);
 const wait = () => p.waitForTimeout(700);
 await p.goto(process.argv[2] + '/cull.html'); await p.waitForTimeout(800);
 const files = await p.evaluate(() => D.items.flatMap(it => [it.rel, ...(it.companions || [])]));
 out.records = await p.evaluate(() => { const it0 = D.items[0], keep0 = it0.rec; it0.rec = 'record'; const x = recInit().x, rs = D.items.filter(it => it.rec === 'record'); it0.rec = keep0;
   return {n: rs.length, all_out: rs.every(it => x[it.rel])} });
 // what may really go: [name, flags, the assistant's word, scene, kept by the user]
 out.junk = await p.evaluate(() => { const was = D.items, x0 = S.x, o = {}; S.x = {};
   D.items = [['best', [], 'keep', 0, 1], ['blur', ['BLUR'], 'discard', 0], ['dark', ['UNDER'], 'discard', 0], ['good', [], 'discard', 0], ['mine', ['BLUR'], 'keep', 0],
     ['only', ['BLUR'], 'discard', 1], ['copy', ['DUP_EXACT'], 'discard', 0, 0, 0], ['lost', ['DUP_EXACT'], 'discard', 1, 0, 5], ['card', ['BLUR', 'DOCUMENT'], 'discard', 0]]
     .map(([rel, flags, rec, stack, keep, dup_of], i) => { if (!keep) S.x[rel] = 1; return {i, rel, flags, rec, stack, dup_of, companions: [rel + '.CR2']} });
   const r = D.items.filter(it => out(it) && junk(it)).map(it => it.rel), to = movePairs().map(m => m[1]).filter(t => t.startsWith(P.rubbish)).length;
   const raw = movePairs().filter(m => m[0].endsWith('.CR2')).every(m => m[1].startsWith(P.discard) || m[1].startsWith(P.keep));
   D.items = was; S.x = x0; return {r, to, raw} });
 // cull: Apply empties the inbox into Selected/<shoot>, Archive/<shoot> and To delete/<shoot>, Undo puts everything back
 await prep(files.map(f => '1 Inbox/' + f), '9 Studio files');
 await p.evaluate(sp => { Object.assign(P, sp); S.x = {}; S.x[D.items[0].rel] = 1; save() }, SP); await wait();
 out.studio = await p.evaluate(async () => { const saved = JSON.parse(await fsRead(P.work + '/decisions.json')).discard;
   const log = await fsApply(movePairs(), 'cull', P.work); return {saved, moved: log.moved, conserved: log.conserved, n: movePairs().length} });
 Object.assign(out.studio, {inbox: await cnt('1 Inbox'), keep: await cnt('2 Selected/S'), disc: await cnt('7 Archive/S') + await cnt('8 To delete/S'), files: files.length});
 out.studio.back = (await p.evaluate(() => fsUndo('cull', P.work))).back; out.studio.inbox_after_undo = await cnt('1 Inbox');
 // the disk goes away at the second photo: the log still knows the first; Apply again finishes, Undo brings all back
 out.cut = await p.evaluate(async () => { S.x = {}; const pr = movePairs(), o = {}, F = FileSystemDirectoryHandle.prototype, was = F.removeEntry; let k = 0;
   F.removeEntry = function (...a) { if (++k === 2) throw new Error('disk gone'); return was.apply(this, a) };
   try { await fsApply(pr, 'cull', P.work) } catch (e) { o.err = e.message } F.removeEntry = was;
   const lg = JSON.parse(await fsRead(P.work + '/page_moves_cull.json')), n = async d => { try { return await fsCount(await fsDir(d), false) } catch (e) { return 0 } };
   o.log = [lg.complete, lg.moves.length + 1]; const s = [0, 0, 0];
   for (const [a, b] of pr) { const x = await fsExists(a), y = await fsExists(b); if (!x && y) s[0]++; else if (x && !y) s[s[1] || !s[0] ? 2 : 1]++ } o.state = s;
   const r = await fsApply(pr, 'cull', P.work); o.moved = r.moved; o.conserved = r.conserved; o.keep = await n('2 Selected/S');
   const u = await fsUndo('cull', P.work); o.back = u.back; o.left = u.left.length; o.inbox = await n('1 Inbox'); return o });
 out.taken = await p.evaluate(async () => { const pr = movePairs(); await fsApply(pr, 'cull', P.work); await fsWrite(pr[0][0], 'another photo');
   const u = await fsUndo('cull', P.work); return {back: u.back, left: u.left.length, undone: !!JSON.parse(await fsRead(P.work + '/page_moves_cull.json')).undone} });
 await p.goto(process.argv[2] + '/bad.html'); await p.waitForTimeout(300);
 out.bad = await p.evaluate(() => ({s: H.evil, b: document.querySelectorAll('#bad').length}));
 // sidecars on + "keep about 5": the Apply button marks each discard rejected next to it, Undo takes the marks back
 await p.goto(process.argv[2] + '/cull_sc.html'); await p.waitForTimeout(800);
 await prep(files.map(f => '1 Inbox/' + f), '9 Studio files');
 out.sc = await p.evaluate(async sp => { Object.assign(P, sp); localStorage.clear(); S.x = {}; S.x[D.items[0].rel] = 1; S.x[D.items[1].rel] = 1; save(); render();
   PILL.saved(); return {sub: document.getElementById('sub').textContent, d0: psJoin(P.discard, psFlat(P, D.items[0].rel))} }, SP);
 await p.click('#exp'); await p.waitForTimeout(200); await p.click('#exp'); await p.waitForTimeout(2500);
 Object.assign(out.sc, await p.evaluate(async d0 => { let x = ''; try { x = await fsRead(d0 + '.xmp') } catch (e) {}
   const log = JSON.parse(await fsRead(P.work + '/page_moves_cull.json')); return {xmp: x, n: (log.sidecars || []).length, guide: document.getElementById('guide').textContent} }, out.sc.d0));
 out.sc.back = (await p.evaluate(() => fsUndo('cull', P.work))).back;
 out.sc.after = await p.evaluate(async d0 => fsExists(d0 + '.xmp'), out.sc.d0); out.sc.inbox = await cnt('1 Inbox');
 // edit: choices saved as you click; a discard moves the photo and its finished copy to Archive/<shoot>
 await p.goto(process.argv[2] + '/edit/edit_review.html'); await p.waitForTimeout(800);
 await prep(await p.evaluate(() => items.flatMap(r => ['2 Selected/S/' + r.rel, '3 Finished/S/' + outPath(r.rel)])), '9 Studio files');
 await p.evaluate(sp => { Object.assign(P, sp, {src: sp.keep}); C[items[0].rel] = 'discard'; save() }, SP); await wait();
 out.sedit = await p.evaluate(async () => { const saved = JSON.parse(await fsRead(P.work + '/edit/edit_decisions.json')).choice;
   const log = await fsApply(movePairs(), 'edit', P.work); return {saved, moved: log.moved, conserved: log.conserved} });
 out.sedit.disc = await cnt('7 Archive/S');
 out.tiles = await p.evaluate(async () => { open(items[1]); await new Promise(r => setTimeout(r, 1500));
   return {looks: LOOKS.length, shown: document.querySelectorAll('.tiles img').length} });
 out.more = await p.evaluate(() => { open(items[1]); return {main: document.querySelectorAll('.side .sl, #side .sl').length,
   more: document.querySelectorAll('#more .sl').length} });
 // crop: pick 4:5, drag inside the frame to move it, scroll to make it smaller, Free keeps the frame
 await p.setViewportSize({width: 1400, height: 900}); await p.waitForTimeout(300);
 await p.click('.crseg button[data-c="4:5"]'); await p.waitForTimeout(300);
 const c0 = await p.evaluate(() => JSON.stringify(CROP[items[1].rel]));
 let bb = await p.locator('#crop').boundingBox();
 await p.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2); await p.mouse.down();
 await p.mouse.move(bb.x + bb.width / 2 + 30, bb.y + bb.height / 2 + 10, {steps: 5}); await p.mouse.up(); await p.waitForTimeout(200);
 const c1 = await p.evaluate(() => JSON.stringify(CROP[items[1].rel]));
 bb = await p.locator('#crop').boundingBox(); await p.mouse.move(bb.x + bb.width / 2, bb.y + bb.height / 2);
 await p.mouse.wheel(0, -300); await p.waitForTimeout(200);
 const c2 = await p.evaluate(() => JSON.stringify(CROP[items[1].rel]));
 out.crop = {c0, c1, c2};
 // the studio front page lists the shoots it finds and the photos waiting in the inbox
 await p.goto(process.argv[2] + '/studio.html'); await p.waitForTimeout(500);
 await prep(['1 Inbox/a.jpg', '1 Inbox/b.jpg', '2 Selected/2026-01-01 A/x.jpg', '3 Finished/2026-01-01 A/x.jpg', '9 Studio files/2026-01-01 A/work/index.json'], '9 Studio files');
 out.home = await p.evaluate(async () => { await read(); return {rows, inbox: document.getElementById('inbox').textContent} });
 // every page opens clean at desktop and tablet width, in light and dark mode, with nothing wider than the screen
 out.fit = [];
 for (const [w, h, scheme] of [[1440, 900, 'light'], [820, 1100, 'dark']]) { await p.emulateMedia({colorScheme: scheme}); await p.setViewportSize({width: w, height: h});
   for (const page of ['studio.html', 'cull.html', 'edit/edit_review.html', 'privacy.html', 'albums.html', 'start.html']) { await p.goto(process.argv[2] + '/' + page); await p.waitForTimeout(400);
     if (!page.match(/privacy|start/) && !(await p.evaluate(() => { const g = document.querySelector('.guide'); return g && g.offsetHeight > 0 && g.textContent.trim().length > 20 }))) out.fit.push(page + ' shows no guide line');
     const over = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
     if (over > 2) out.fit.push(page + ' is ' + over + 'px wider than a ' + w + 'px screen');
     if (process.argv[3]) await p.screenshot({path: process.argv[3] + '/' + page.replace(/.*\//, '').replace('.html', '') + '_' + w + '_' + scheme + '.png'}) } }
 out.errors = errs; console.log(JSON.stringify(out)); await b.close() })();
"""


def step_pages(base, lib, work, got, kept, sargs):
    """The pages work in the studio folder: choices saved as you click, Apply moves discards with their
    companions (and the finished copy, in the edit), count conserved, Undo restores. Headless Chromium over
    localhost on a private test folder (the real pages run from file:// with a folder the user allows)."""
    import functools, http.server, os, shutil as _sh, subprocess as _sp, threading
    node = _sh.which("node")
    if not node:
        return None                                      # no browser tooling here: nothing to drive
    root = base / "pages_srv"
    if root.exists():
        _sh.rmtree(root)
    (root / "edit").mkdir(parents=True)
    _sh.copy2(work / "cull.html", root / "cull.html")
    sw = base / "sc_studio" / "9 Studio files" / "S" / "work"         # same shoot, a studio with sidecars on
    if sw.parent.exists():
        _sh.rmtree(sw.parent)
    _sh.copytree(work, sw, ignore=_sh.ignore_patterns("edit"))
    (sw.parents[1] / "settings.json").write_text(json.dumps({"sidecars": True}), encoding="utf-8")
    rr = _sp.run([sys.executable, str(HERE / "cull_assist.py"), "recommend", str(sw), "--keep-about", "5"], capture_output=True, text=True)
    if rr.returncode != 0:
        return ["pages: recommend --keep-about failed: %s" % rr.stderr[-300:]]
    _sh.copy2(sw / "cull.html", root / "cull_sc.html")
    _sh.copy2(work / "edit" / "edit_review.html", root / "edit" / "edit_review.html")
    if (work / "edit" / "edit_looks").exists():          # absent without darktable
        _sh.copytree(work / "edit" / "edit_looks", root / "edit" / "edit_looks")
    import icloud as IC, studio as S_
    _sh.copy2(S_.write_studio_home(base / "studio_home"), root / "studio.html")
    _sh.copy2(base / "studio_home" / "Where your photos go.html", root / "privacy.html")
    (root / "bad.html").write_text(S_.page("studio.html", {"version": "x", "rows": [], "albums": None, "names": ["a"] * 6, "evil": "x</script><b id=bad>"}), encoding="utf-8")
    _sh.copy2(base / "studio_home" / "Start here.html", root / "start.html")
    _sh.copy2(IC.albums_page({"updated": "1 Jan 2026", "albums": [{"name": "A", "files": ["x.jpg"]}], "to_delete": []},
                             base, base / "studio_home")[0], root / "albums.html")
    shots = base / "shots"
    shots.mkdir(exist_ok=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    (base / "pages_test.js").write_text(PAGES_JS, encoding="utf-8")
    env = dict(os.environ)
    if Path("/opt/pw-browsers/chromium").exists():
        env.setdefault("PW_CHROMIUM", "/opt/pw-browsers/chromium")
    try:
        npm = _sp.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
        env["NODE_PATH"] = npm
        r = _sp.run([node, str(base / "pages_test.js"), "http://127.0.0.1:%d" % srv.server_address[1], str(shots)],
                    capture_output=True, text=True, env=env, timeout=240)
    finally:
        srv.shutdown()
    if "Cannot find module 'playwright'" in r.stderr:
        return None
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return ["pages: the folder test did not run (%s)" % (r.stderr.strip()[-200:])]
    f = []
    st, se, h, mo, cr = o["studio"], o["sedit"], o["home"], o["more"], o["crop"]
    if not o["records"]["n"] or not o["records"]["all_out"]:
        f.append("pages: documents should start marked as not kept %s" % o["records"])
    if o["tiles"]["shown"] != (o["tiles"]["looks"] if o["tiles"]["looks"] > 1 else 0):      # one look: nothing to choose
        f.append("pages: every look tile should show the photo in that look %s" % o["tiles"])
    f += ["pages: " + x for x in o["fit"]]
    try:
        b0, b1, b2 = (json.loads(cr[k])["b"] for k in ("c0", "c1", "c2"))
        a1 = json.loads(cr["c1"])["ar"]
        if max(abs(b1[2] - b0[2]), abs(b1[3] - b0[3])) > 0.001 or b1[:2] == b0[:2] or a1 != "4:5" or not (b2[2] < b1[2] and abs(b2[3] / b2[2] - b1[3] / b1[2]) < 0.01):
            f.append("pages: the crop frame should move with a drag and shrink with the wheel, keeping 4:5 %s" % cr)
    except Exception as e_:
        f.append("pages: crop test failed (%s) %s" % (e_, cr))
    if (len(st["saved"]) != 1 or not st["conserved"] or st["moved"] != st["files"] or st["inbox"] != 0 or st["disc"] < 1
            or st["keep"] + st["disc"] != st["files"] or st["back"] != st["moved"] or st["inbox_after_undo"] != st["files"]):
        f.append("pages: the Cull page's Apply should empty the inbox into Selected, Archive and To delete, undoably %s" % st)
    if o["junk"] != {"r": ["blur", "dark", "copy"], "to": 3, "raw": True}:
        f.append("pages: To delete should get only failed shots with a better photo kept and copies of kept photos, never a RAW or clip %s" % o["junk"])
    n, c = st["files"], o["cut"]
    if c != {"err": "disk gone", "log": [False, 2], "state": [1, 1, n - 2], "moved": n, "conserved": True, "keep": n, "back": n, "left": 0, "inbox": n}:
        f.append("pages: an Apply cut short should lose nothing, be finished by a second Apply and be undone whole %s" % c)
    if o["taken"] != {"back": n - 1, "left": 1, "undone": False}:
        f.append("pages: Undo should say when a file cannot go back %s" % o["taken"])
    if o["bad"] != {"s": "x</script><b id=bad>", "b": 0}:
        f.append("pages: a name with </script> in it broke out of the page %s" % o["bad"])
    sc = o["sc"]
    if ("you asked for about 5" not in sc["sub"] or 'xmp:Rating="-1"' not in sc["xmp"] or 'PickLabel="1"' not in sc["xmp"]
            or sc["n"] != 2 or "rejected" not in sc["guide"] or sc["after"] or sc["inbox"] != st["files"]):
        f.append("pages: with sidecars on, Apply should mark the 2 discards rejected and Undo take the marks back; "
                 "'keep about 5' should show beside the count %s" % {k: (v[:80] if isinstance(v, str) else v) for k, v in sc.items()})
    if len(se["saved"]) != 1 or not se["conserved"] or se["moved"] != 2 or se["disc"] != 2:
        f.append("pages: an Edit discard should be saved and move the photo + finished copy to Archive %s" % se)
    if mo["more"] != 5 or mo["main"] - mo["more"] not in (4, 5):
        f.append("pages: the Edit panel should show Brightness, Highlights, Shadows, Warmth (+ Strength) and 5 under More %s" % mo)
    if [r["s"] for r in h["rows"]] != ["2026-01-01 A"] or h["rows"][0].get("e") != 1 or "2 new photos" not in h["inbox"]:
        f.append("pages: the home page should list the shoot and the inbox %s" % h)
    if o["errors"]:
        f.append("pages: page errors %s" % o["errors"][:2])
    return f


if __name__ == "__main__":
    main()
