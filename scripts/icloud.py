#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""icloud.py - after Finished: what goes back to the photo library, and what can go (photo-studio plugin).

Everything here works on lists and files in the studio folder. It never talks to iCloud and never deletes:
whatever sends photos to an online library, or makes albums there, happens outside the plugin.

  plan    one finished shoot -> plan.json: the finished photos to send, the album they form, and a
          "to delete" list: the originals that now have a finished copy and the shoot's discards that are
          still in the library, each with its capture time. A name is never proof: two cameras reuse
          IMG_0001, so a match needs the same size in bytes or the same capture time to the second.
  dupes   exact duplicates in a folder listing: same size first, then the same content (sha1 of staged
          copies). Keeps the oldest name of each group.
  albums  build '4 iCloud albums.html': a read-only mirror of the albums as they are online (from an albums
          file), with the To delete list.
"""
import argparse, collections, hashlib, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio as S_
__version__ = S_.VERSION

PHOTO_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".dng", ".mov", ".mp4"}


def _stem(name):
    s = Path(name).stem
    return s[:-2] if s.lower().endswith("_e") else s


def plan(work, finished, icloud, library=None):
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

    def same(stem):
        """Library files that really are this shoot photo. A name alone is not enough: a camera and a phone
        both count IMG_0001.. and reuse numbers. Same size in bytes, or the same capture time to the second."""
        out = []
        for e in by_stem.get(stem, []):
            if sizes.get(stem) and e.get("size") == sizes[stem]:
                out.append(e["name"])
            elif times.get(stem) and lib_t.get(e["name"]) and lib_t[e["name"]][:19] == str(times[stem])[:19]:
                out.append(e["name"])
        return out
    moves = json.loads((work / "page_moves_cull.json").read_text(encoding="utf-8")) if (work / "page_moves_cull.json").exists() else {"moves": []}
    dec = work / "edit" / "edit_decisions.json"
    edit_out = [r for r, c in json.loads(dec.read_text(encoding="utf-8")).get("choice", {}).items() if c == "discard"] if dec.exists() else []
    discards = [s.split("/")[-1] for s, d in moves["moves"] if "Discarded" in d.split("/")[0]] + edit_out

    send, delete = [], []
    for f in sorted(finished):
        if Path(f).suffix.lower() not in PHOTO_EXT:
            continue
        send.append(f)
        if Path(f).stem.lower().endswith("_e"):                     # its original, if iCloud has it, is now a duplicate
            for orig in same(_stem(f).lower()):
                delete.append({"name": orig, "why": "original of %s" % f, "time": times.get(_stem(f).lower())})
    for f in discards:
        for orig in same(Path(f).stem.lower()):
            delete.append({"name": orig, "why": "discarded in the cull or the edit", "time": times.get(Path(f).stem.lower())})
    seen, out = set(), []
    for d in delete:
        if d["name"] not in seen:
            seen.add(d["name"])
            out.append(d)
    return {"shoot": idx.get("title") or work.parent.name, "album": idx.get("title") or work.parent.name,
            "send": send, "to_delete": sorted(out, key=lambda d: d["time"] or ""),
            "note": "'send' = the finished photos of this shoot; 'to_delete' = library files now replaced or discarded. "
                    "Originals that are not in the library listing were never there: nothing to delete for them."}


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
    out.write_text(S_.page("albums.html", plan, {"__THUMBS__": json.dumps(T)}), encoding="utf-8")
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
    p.add_argument("--out", required=True)
    d = sub.add_parser("dupes")
    d.add_argument("--icloud", required=True)
    d.add_argument("--staged", help="folder with staged copies of the size candidates (omit to list candidates)")
    d.add_argument("--out", required=True)
    g = sub.add_parser("albums", help="build '4 iCloud albums.html', a mirror of the albums as they are online")
    g.add_argument("plan", help="json {updated, albums, to_delete}")
    g.add_argument("--thumbs", required=True, help="folder of thumbnails named <photo name>.jpg")
    g.add_argument("--studio", required=True)
    a = ap.parse_args()
    if a.cmd == "albums":
        out, s = albums_page(json.loads(Path(a.plan).read_text(encoding="utf-8")), a.thumbs, a.studio)
        S_.write_studio_home(a.studio)
        print("%s: %s" % (out.name, s))
        return
    rd = lambda f: json.loads(Path(f).read_text(encoding="utf-8"))
    lst = rd(a.icloud)
    lst = lst.get("entries", lst) if isinstance(lst, dict) else lst
    if a.cmd == "plan":
        r = plan(a.work, rd(a.finished), lst, rd(a.library)["items"] if a.library else None)
        print("plan %s: send %d, to delete %d" % (r["shoot"], len(r["send"]), len(r["to_delete"])))
    else:
        r = dupes(lst, a.staged)
        print("dupes: %d groups" % len(r))
    Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
