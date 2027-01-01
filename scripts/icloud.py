#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""icloud.py - after Finished: what goes back to the photo library, and what can go (photo-studio plugin).

Everything here works on lists and files in the studio folder. It never talks to iCloud and never deletes:
whatever sends photos to an online library, or makes albums there, happens outside the plugin.

  plan    one finished shoot -> plan.json: the finished photos to send, the album they form, and a
          two lists for the owner. to_delete: exact duplicates and clear technical failures, only after
          GRACE_DAYS and once `copies` has passed. to_archive: every other discard and the originals that
          have a finished copy; they belong on the backup disk, then can leave the library. A name is
          never proof: two cameras reuse IMG_0001, so a match needs the same size in bytes or the same
          capture time to the second.
  copies  one shoot's Selected, Finished and Archive against the backup folder or disk, file by file (sha256).
          --copy first copies what is missing there.
  archive after Finished: the originals move from Selected to Archive (--undo brings them back to edit again).
  dupes   exact duplicates in a folder listing: same size first, then the same content (sha1 of staged
          copies). Keeps the oldest name of each group.
  albums  build '4 iCloud albums.html': a read-only mirror of the albums as they are online (from an albums
          file), with the To delete list.
"""
import argparse, collections, datetime as dt, hashlib, json, re, shutil, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio as S_
__version__ = S_.VERSION

PHOTO_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".dng", ".mov", ".mp4"}


def _stem(name):
    s = Path(name).stem
    return s[:-2] if s.lower().endswith("_e") else s


GRACE_DAYS = 30
FAILED = {"BLUR": "blurred", "UNDER": "too dark", "ACCIDENT": "an accidental shot", "EYES_CLOSED": "eyes closed"}


def rubbish(work):
    """{inbox name: why} of what the Cull page's Apply put in "8 To delete" (the page decides, see junk() in cull.html)."""
    work, f = Path(work), Path(work) / "page_moves_cull.json"
    log = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"moves": []}
    if log.get("undone") or log.get("complete") is False:
        return {}
    went = {s.split("/", 1)[1] for s, d in log["moves"] if d.startswith(S_.DELETE + "/")}
    out = {}
    for it in json.loads((work / "index.json").read_text(encoding="utf-8"))["items"]:
        if it["rel"] in went:
            bad = next((FAILED[x] for x in it["flags"] if x in FAILED), None)
            out[it["rel"]] = "exact copy of a kept photo" if "DUP_EXACT" in it["flags"] or not bad else bad + "; a better photo of the same scene was kept"
    return out


def copies(studio, backup, shoot, copy=False):
    """Is every photo of the shoot that matters also on the backup disk, with the same content, in whatever
    folder? "8 To delete" is not checked: it does not need a copy. copy: first add what is missing, in the
    layers of the studio (an original still in Selected goes to Archive); a file already there is never replaced."""
    studio, backup, sha = Path(studio), Path(backup), lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    if studio.resolve() == backup.resolve() or not backup.is_dir():
        raise SystemExit("the backup must be another folder that exists, on another disk")
    tops = (S_.KEEP, S_.EDITED, S_.ARCHIVE, S_.OLD_DISCARD)
    files = lambda root: [p for t in tops for p in sorted((root / t / shoot).rglob("*")) if p.is_file()]
    there = files(backup)
    have, names = set(), {p.name for p in there}
    for p in there:
        try:
            have.add(sha(p))
        except OSError:                                  # kept online only by a cloud folder: not proven, so not counted
            print("cannot read %s in the backup: keep it on this device, then check again" % p.name)
    mine, missing, different = files(studio), [], []
    for p in mine:
        if sha(p) not in have:
            rel = p.relative_to(studio)
            if copy and p.name not in names:
                q = backup / (S_.ARCHIVE if rel.parts[0] == S_.KEEP else rel.parts[0]) / Path(*rel.parts[1:])
                q.parent.mkdir(parents=True, exist_ok=True)
                part = q.with_name(q.name + ".part")         # a copy cut short never passes for the photo
                shutil.copy2(p, part)
                if sha(part) == sha(p) and not q.exists():
                    part.rename(q)
                    have.add(sha(q))
                    continue
            (different if p.name in names else missing).append(rel.as_posix())
    return {"shoot": shoot, "when": dt.datetime.now(dt.timezone.utc).isoformat(), "files": sorted({p.name for p in mine}),
            "checked": len(mine), "missing": missing, "different": different,
            "ok": bool(mine) and not missing and not different}


def plan(work, finished, icloud, library=None, copied=None, today=None):
    """work: the shoot's work folder (index.json, page_moves_cull.json, edit/edit_decisions.json);
    finished: names in 3 Finished/<shoot>; icloud: [{name, size, mtimeMs}] of the iCloud Photos folder."""
    work = Path(work)
    idx = json.loads((work / "index.json").read_text(encoding="utf-8"))
    times = {Path(it["rel"]).stem.lower(): it.get("time") for it in idx["items"]}
    sizes = {Path(it["rel"]).stem.lower(): it.get("bytes") for it in idx["items"]}
    files = [e for e in icloud if e.get("type", "file") == "file"]
    lib_t = {r["name"]: r.get("time") for r in (library or [])}
    by_stem = collections.defaultdict(list)
    for e in files:
        by_stem[Path(e["name"]).stem.lower()].append(e)

    shots = collections.Counter(Path(it["rel"]).stem.lower() for it in idx["items"])

    def same(stem):
        """Library files that really are this shoot photo. A name alone is not enough: a camera and a phone
        both count IMG_0001.. and reuse numbers. Same size in bytes, or the same capture time to the second."""
        out = []
        for e in by_stem.get(stem, []) if shots[stem] < 2 else []:       # two photos of the shoot share it: to_check
            if sizes.get(stem) and e.get("size") == sizes[stem]:
                out.append(e["name"])
            elif times.get(stem) and lib_t.get(e["name"]) and lib_t[e["name"]][:19] == str(times[stem])[:19]:
                out.append(e["name"])
        return out
    moves = json.loads((work / "page_moves_cull.json").read_text(encoding="utf-8")) if (work / "page_moves_cull.json").exists() else {"moves": []}
    dec = work / "edit" / "edit_decisions.json"
    edit_out = [r for r, c in json.loads(dec.read_text(encoding="utf-8")).get("choice", {}).items() if c == "discard"] if dec.exists() else []
    photos = {S_.INBOX + "/" + it["rel"] for it in idx["items"]}         # a clip or RAW says nothing about its photo
    discards = [s.split("/")[-1] for s, d in moves["moves"] if s in photos and not d.startswith(S_.KEEP + "/")] + edit_out

    send, delete, archive = [], [], []
    moved = dict(moves["moves"])
    junk = rubbish(work)
    junk_src = {r.split("/")[-1]: why for r, why in junk.items()}
    for f in sorted(finished):
        if Path(f).suffix.lower() not in PHOTO_EXT:
            continue
        send.append(f)
        if Path(f).stem.lower().endswith("_e"):                     # its original, if iCloud has it, is now a duplicate
            for orig in same(_stem(f).lower()):
                archive.append({"name": orig, "why": "original of %s" % f, "time": times.get(_stem(f).lower())})
    for f in discards:
        for orig in same(Path(f).stem.lower()):
            why = junk_src.get(f)
            (delete if why else archive).append({"name": orig, "why": why or "discarded in the cull or the edit", "time": times.get(Path(f).stem.lower())})
    first = lambda l, no=(): sorted({d["name"]: d for d in reversed(l) if d["name"] not in no}.values(), key=lambda d: d["time"] or "")
    archive = first(archive)
    delete = first(delete, {d["name"] for d in archive})               # in doubt, a photo is archived, never deleted
    shoot, wait = work.parent.name, []
    if moves.get("complete") is False:
        wait.append("the Cull page's Apply was cut short: press Apply again")
    again = work / "page_moves_edit.json"
    last = max([moves.get("when") or ""] + ([json.loads(again.read_text(encoding="utf-8")).get("when") or ""] if again.exists() else []))
    if not (copied and copied.get("ok") and copied.get("shoot") == shoot):
        wait.append("two copies of the shoot's photos are not confirmed yet (icloud.py copies)")
    elif (copied.get("when") or "")[:19] < last[:19] or not {Path(f).name for f in finished} <= set(copied.get("files", [])):
        wait.append("photos moved or were finished after the backup check: run icloud.py copies again")
    age = (today or dt.date.today()) - dt.date.fromisoformat(moves["when"][:10]) if moves.get("when") else None
    if age is None or age.days < GRACE_DAYS:
        wait.append("the %d days of grace after the cull are not over" % GRACE_DAYS)
    return {"shoot": idx.get("title") or work.parent.name, "album": idx.get("title") or work.parent.name,
            "send": send, "waiting_for": wait, "to_delete": [] if wait else delete, "to_archive": archive,
            "to_check": sorted(e["name"] for s, n in shots.items() if n > 1 for e in by_stem.get(s, [])),
            "to_delete_on_pc": [] if wait else [{"name": moved[S_.INBOX + "/" + r], "why": w} for r, w in sorted(junk.items())],
            "note": "Lists for the owner, who does every removal. 'to_archive' files leave the library only once 'waiting_for' is empty. "
                    "'to_check': two photos of the shoot share that name, so the owner looks at them."}


def size_groups(icloud):
    g = collections.defaultdict(list)
    for e in icloud:
        if e.get("type", "file") == "file" and Path(e["name"]).suffix.lower() in PHOTO_EXT and e.get("size"):
            g[e["size"]].append(e)
    copy = lambda n: bool(re.search(r"\(\d+\)|copy|copia", Path(n).stem, re.I))   # keep "IMG_1.jpg", not "IMG_1(1).jpg"
    return [sorted(v, key=lambda e: (copy(e["name"]), e.get("mtimeMs") or 0, e["name"])) for v in g.values() if len(v) > 1]


def dupes(icloud, staged_dir=None):
    """Groups of identical files. Without staged copies: candidates by size only (to stage next)."""
    groups, out = size_groups(icloud), []
    for g in groups:
        if staged_dir is None:
            out.append({"keep": g[0]["name"], "candidates": [e["name"] for e in g[1:]]})
            continue
        h = collections.defaultdict(list)
        for e in g:
            p = Path(staged_dir) / e["name"]
            if p.exists():
                h[hashlib.sha1(p.read_bytes()).hexdigest()].append(e["name"])
        for names in h.values():
            if len(names) > 1:
                out.append({"keep": names[0], "to_delete": names[1:]})
    return out


def thumb_b64(path, size=150):
    import base64, io
    from PIL import Image, ImageOps
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    im = ImageOps.exif_transpose(Image.open(path))
    im.thumbnail((size, size))
    b = io.BytesIO()
    im.convert("RGB").save(b, "JPEG", quality=70)
    return base64.b64encode(b.getvalue()).decode()


def albums_page(plan, thumbs, studio):
    """'4 iCloud albums.html' in the studio folder: the albums as they are online, and the To delete list.
    plan: {updated, total, albums:[{name, files, from, to}], to_delete:[{name, why, group}]}.
    thumbs: a folder holding '<name>.jpg' thumbnails (or the photos themselves)."""
    studio = Path(studio)
    T = {}
    for n in [f for a in plan["albums"] for f in a["files"]] + [d["name"] for d in plan["to_delete"]]:
        tp = next((p for p in (Path(thumbs) / (n + ".jpg"), Path(thumbs) / n) if p.exists()), None)
        if tp and n not in T:
            try:
                T[n] = thumb_b64(tp, 150)
            except Exception:                          # not a picture a browser can show: the tile stays empty
                pass
    plan["total"] = plan.get("total") or len({f for a in plan["albums"] for f in a["files"]})
    studio.mkdir(parents=True, exist_ok=True)
    out = studio / "4 iCloud albums.html"
    out.write_text(S_.page("albums.html", plan, {"__THUMBS__": json.dumps(T)}, assistant=S_.who(studio)), encoding="utf-8")
    summary = "%d albums · %d in To delete" % (len(plan["albums"]), len(plan["to_delete"]))
    lib_dir = studio / "9 Studio files" / "iCloud library"
    lib_dir.mkdir(parents=True, exist_ok=True)
    (lib_dir / "albums_page.json").write_text(json.dumps({"summary": summary}), encoding="utf-8")
    return out, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("work", help="the shoot's work folder (9 Studio files/<shoot>/work)")
    p.add_argument("--finished", required=True, help="json list of the names in 3 Finished/<shoot>")
    p.add_argument("--icloud", required=True, help="json listing of the library [{name,size,mtimeMs}]")
    p.add_argument("--library", help="json {items:[{name,time}]}: capture times of the library's photos, optional")
    p.add_argument("--copies", help="json written by 'copies'; without it nothing is listed for deletion")
    p.add_argument("--out", required=True)
    k = sub.add_parser("copies", help="check a shoot against the backup disk")
    k.add_argument("studio")
    k.add_argument("backup", help="the copy of the studio folder on the other disk")
    k.add_argument("--shoot", required=True)
    k.add_argument("--copy", action="store_true", help="first copy what is missing there; nothing is replaced or removed")
    k.add_argument("--out", required=True)
    m = sub.add_parser("archive", help="move a finished shoot's originals from Selected to Archive")
    m.add_argument("studio")
    m.add_argument("--shoot", required=True)
    m.add_argument("--undo", action="store_true")
    d = sub.add_parser("dupes")
    d.add_argument("--icloud", required=True)
    d.add_argument("--staged", help="folder with staged copies of the size candidates (omit to list candidates)")
    d.add_argument("--out", required=True)
    g = sub.add_parser("albums", help="build '4 iCloud albums.html', a mirror of the albums as they are online")
    g.add_argument("plan", help="json {updated, albums, to_delete}")
    g.add_argument("--thumbs", required=True, help="folder of thumbnails named <photo name>.jpg")
    g.add_argument("--studio", required=True)
    a = ap.parse_args()
    if a.cmd == "archive":
        print("moved %d files" % S_.archive(a.studio, a.shoot, a.undo))
        return
    if a.cmd == "albums":
        out, s = albums_page(json.loads(Path(a.plan).read_text(encoding="utf-8")), a.thumbs, a.studio)
        S_.write_studio_home(a.studio)
        print("%s: %s" % (out.name, s))
        return
    rd = lambda f: json.loads(Path(f).read_text(encoding="utf-8"))
    if a.cmd == "copies":
        r = copies(a.studio, a.backup, a.shoot, a.copy)
        print("%s: %d checked, %d missing, %d different" % ("OK" if r["ok"] else "NOT SAFE YET", r["checked"], len(r["missing"]), len(r["different"])))
        Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")
        return
    lst = rd(a.icloud)
    lst = lst.get("entries", lst) if isinstance(lst, dict) else lst
    if a.cmd == "plan":
        r = plan(a.work, rd(a.finished), lst, rd(a.library)["items"] if a.library else None,
                 rd(a.copies) if a.copies else None)
        print("plan %s: send %d, to delete %d, to archive %d%s" % (r["shoot"], len(r["send"]), len(r["to_delete"]), len(r["to_archive"]),
              "".join(" | waiting: " + w for w in r["waiting_for"])))
    else:
        r = dupes(lst, a.staged)
        print("dupes: %d groups" % len(r))
    Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
