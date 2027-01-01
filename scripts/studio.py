"""studio.py - the studio folder: one fixed folder per step, and everything that belongs to its owner.

    <studio>/
        Photo Studio.html          home: every shoot and the step that is waiting
        Start here.html            the whole flow, for a new user
        1 Inbox/                   drop new photos here; the cull empties it
        2 Selected/<shoot>/        the photos kept in the cull, flat (a RAW stays next to its JPEG)
        3 Finished/<shoot>/        the finished photos (<name>_e.jpg)
        7 Archive/<shoot>/         every good original: what was not kept and, once finished, what was. For the backup disk
        8 To delete/<shoot>/       exact copies and failed shots with a better photo kept. Only the owner empties it
        9 Studio files/<shoot>/    that shoot's pages (1 Cull, 2 Edit), cover.jpg and work/
        9 Studio files/settings.json, taste.md, NOTES.md      the owner's settings, rules and notes

The numbers follow the steps; the two folders nobody needs to open sort last. A shoot is named
"<date> <title>", e.g. "2026-10-20 Tummy time". Paths below are relative to the studio folder with '/'
separators: the pages use them inside the folder the user allowed in the browser.

Nothing about the owner lives in the plugin: where they are, how they like to cull and what they shot are
read from the three files above (settings(), taste()).
"""
import json, re
from pathlib import Path

INBOX, KEEP, EDITED, ARCHIVE, DELETE, WORK = "1 Inbox", "2 Selected", "3 Finished", "7 Archive", "8 To delete", "9 Studio files"
OLD_DISCARD = "8 Discarded"      # where shoots before 0.21 put everything not kept; left as it is
ASSISTANTS = {     # what the privacy page says about each one
    "Claude": "Anthropic’s privacy policy applies to them.",
    "Muse": "Meta’s privacy policy applies to them. Meta can use what you do with Muse to train its AI unless you "
            "switch that off in Muse’s settings, under Data Controls.",
}
PHOTOS = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".tif", ".tiff"}
SHOOT_RX = re.compile(r"^\d{4}-\d\d-\d\d ")   # a shoot folder starts with its date; anything else is not a shoot
HERE = Path(__file__).resolve().parent / "pages"
VERSION = json.loads((HERE.parent.parent / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"]

DEFAULT_SETTINGS = {
    "home": None,            # [lat, lon] used for the sun's height when a photo has no GPS; null = only photos with GPS
    "timezone": None,        # e.g. "Europe/Rome": the camera clock's zone when a photo doesn't record one
    "albums_page": False,    # show "4 iCloud albums" on the home page (needs an albums file made outside the plugin)
    "assistant": "Claude",   # who culls and edits: "Claude" or "Muse". The pages use this name
    "photos_to_claude": None,  # the date the owner agreed that photos are copied into Claude's workspace; null = ask first.
                             # Muse has its own line, photos_to_muse: a yes to one is never a yes to the other
    "gps_in_finished": True,  # False: finished photos carry no place (for shared albums); date and time stay
    "sidecars": False,       # write a .xmp next to each photo the cull discards (rejected + the reason), for darktable / digiKam
}
DEFAULT_TASTE = """# How I cull

The assistant reads this before every cull and follows it. Change anything: it is yours.

## The four rules
1. One strong frame per scene. A landscape needs one photo, not five attempts.
2. The real moment wins: open eyes, an honest expression. No forced smiles.
3. Light matters: soft or golden light beats harsh midday sun.
4. A day is a story in chapters: one photo per chapter, from different distances.

## My preferences
- One frame per moment; a second only when the expression is clearly different.
- Screenshots and photographed documents are not photographs: discard unless I keep one.
- A slightly soft photo of a great moment beats a sharp photo of nothing.

## Never discard
- Old family photos and scans.
"""


def paths(shoot, stage="cull"):
    """Where everything of one shoot lives. 'src' is the folder the page's photo names are relative to:
    the inbox while culling, the shoot's selected folder while editing."""
    return {"shoot": shoot, "work": "%s/%s/work" % (WORK, shoot), "pages": "%s/%s" % (WORK, shoot),
            "src": INBOX if stage == "cull" else "%s/%s" % (KEEP, shoot), "keep": "%s/%s" % (KEEP, shoot),
            "discard": "%s/%s" % (ARCHIVE, shoot), "rubbish": "%s/%s" % (DELETE, shoot), "edited": "%s/%s" % (EDITED, shoot), "flat": True}


def flat(rel):
    """Name of a photo once it leaves the inbox: sub-folders become a prefix, so two IMG_0001 never collide."""
    return rel.replace("\\", "/").replace("/", "_")


def local_dirs(studio, shoot):
    """(work, pages) on disk for a local copy of the studio folder."""
    p = paths(shoot)
    return Path(studio) / p["work"], Path(studio) / p["pages"]


def settings(studio):
    """The owner's settings (9 Studio files/settings.json) over the defaults. Missing file = defaults."""
    s = dict(DEFAULT_SETTINGS)
    f = Path(studio) / WORK / "settings.json"
    if f.exists():
        try:
            s.update(json.loads(f.read_text(encoding="utf-8")))
        except ValueError:
            print("warning: settings.json is not valid JSON; using the defaults")
    return s


def ensure_user_files(studio):
    """First run: write settings.json and taste.md with neutral defaults. Never overwrites. Returns what it made."""
    w, made = Path(studio) / WORK, []
    w.mkdir(parents=True, exist_ok=True)
    for name, text in (("settings.json", json.dumps(DEFAULT_SETTINGS, indent=1) + "\n"), ("taste.md", DEFAULT_TASTE)):
        if not (w / name).exists():
            (w / name).write_text(text, encoding="utf-8")
            made.append(name)
    return made


def who(studio):
    """The assistant working in this studio: Claude unless settings.json names another one."""
    w = settings(studio).get("assistant")
    return w if w in ASSISTANTS else "Claude"


def _ok_key(assistant):
    return "photos_to_" + assistant.lower()


def agreed(studio):
    """True once the owner has agreed that photos are copied into this assistant's workspace (settings.json)."""
    return bool(settings(studio).get(_ok_key(who(studio))))


def _set(studio, **values):
    ensure_user_files(studio)
    f = Path(studio) / WORK / "settings.json"
    s = json.loads(f.read_text(encoding="utf-8"))
    s.update(values)
    f.write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8")
    return f


def use(studio, assistant):
    """Work with this assistant from now on. Its photo permission is its own."""
    if assistant and assistant != who(studio):
        _set(studio, assistant=assistant)


def agree(studio, day):
    """Record the owner's yes, for the assistant in use, in settings.json. Returns the file."""
    return _set(studio, **{_ok_key(who(studio)): day})


def ask_first(studio, sample=False):
    """Stop here until the owner has said yes to this assistant having their photos."""
    if not sample and not agreed(studio):
        w = who(studio)
        print("STOP: the owner has not agreed yet that their photos are copied into %s's workspace.\n"
              "Ask first, in one sentence; on yes run: cull_assist.py agree --studio <studio> --assistant %s  "
              "(the sample needs no OK: --sample)" % (w, w))
        raise SystemExit(4)


def apply_moves(studio, log):
    """Repeat in this copy of the studio folder what the page's Apply did on the user's computer (its
    page_moves_*.json). Only from the inbox, Selected or Finished, only into Selected, Archive or To delete."""
    if log.get("undone") or log.get("complete") is False:
        raise SystemExit("refused: that Apply was undone or cut short; press Apply on the page again")
    root, n, todo = Path(studio).resolve(), 0, []
    for src, dst in log["moves"]:
        s, d = (root / src).resolve(), (root / dst).resolve()
        if not any(s.is_relative_to(root / x) for x in (INBOX, KEEP, EDITED)) or \
                not any(d.is_relative_to(root / x) for x in (KEEP, ARCHIVE, DELETE, OLD_DISCARD)):
            raise SystemExit("refused: %s -> %s is not a Photo Studio move" % (src, dst))
        todo.append((s, d))
    for s, d in todo:                                    # nothing moves unless every move is allowed
        if s.exists() and not d.exists():
            d.parent.mkdir(parents=True, exist_ok=True)
            s.rename(d)
            n += 1
    return n


def archive(studio, shoot, undo=False):
    """After Finished: the originals leave Selected for Archive, so only finished photos stay in view. Moves only,
    never over another file; stops if a photo has no finished copy. undo: back to Selected, to edit again."""
    root = Path(studio)
    a, b = root / KEEP / shoot, root / ARCHIVE / shoot
    log = root / WORK / shoot / "work" / "archived.json"
    past = [(s, d) for s, d in json.loads(log.read_text(encoding="utf-8")) if (root / d).exists()] if log.exists() else []    # really moved
    for s, d in past:
        if not (root / s).resolve().is_relative_to(a.resolve()) or not (root / d).resolve().is_relative_to(b.resolve()):
            raise SystemExit("refused: %s -> %s is not one of this shoot's moves" % (s, d))
    if undo:
        pairs = [(d, s) for s, d in past]
    else:
        done = {p.stem[:-2] if p.stem.endswith("_e") else p.stem for p in (root / EDITED / shoot).rglob("*") if p.is_file()}
        names = {p.name.lower() for p in (root / EDITED / shoot).rglob("*")}
        ei = root / WORK / shoot / "work" / "edit" / "edit_index.json"
        rows = json.loads(ei.read_text(encoding="utf-8"))["items"] if ei.exists() else []
        never = {i["rel"] for i in rows if i["status"] != "edited"}
        own = {i["rel"]: i["out"] for i in rows if i.get("out")}        # two photos share a name: each needs its own finished copy
        ok = lambda p: p.name in never or ({own[p.name].lower(), p.name.lower(), own[p.name].lower().replace("_e.jpg", ".jpg")} & names
                                           if p.name in own else p.stem in done)
        files = [p for p in sorted(a.rglob("*")) if p.is_file()]
        left = [p.name for p in files if p.suffix.lower() in PHOTOS and not ok(p)]
        if left or not files:
            raise SystemExit("nothing moved: %s" % ("no finished copy yet of " + ", ".join(left[:5]) if left else "Selected is empty"))
        pairs = [(p.relative_to(root).as_posix(), (b / p.relative_to(a)).relative_to(root).as_posix()) for p in files]
    clash = [d for _, d in pairs if (root / d).exists()]
    if clash:
        raise SystemExit("nothing moved: %s is already there" % clash[0])
    if not undo:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(json.dumps(past + pairs, indent=1), encoding="utf-8")
    for s, d in pairs:
        if (root / s).exists():
            (root / d).parent.mkdir(parents=True, exist_ok=True)
            (root / s).rename(root / d)
    return len(pairs)


def remap_index(idx, keep_dir, moves=None):
    """The cull's index re-rooted on the selected folder: each rel becomes the name the photo has there.
    moves: the page's page_moves_cull.json, which knows the real name if a collision forced a suffix."""
    where = {}
    for src, dst in (moves or {}).get("moves", []):
        where[src.split("/", 1)[1] if src.startswith(INBOX + "/") else src] = dst.rsplit("/", 1)[-1]
    out = dict(idx, items=[])
    for it in idx["items"]:
        new = where.get(it["rel"], flat(it["rel"]))
        if not (Path(keep_dir) / new).exists():
            continue                                     # discarded in the cull (or not staged)
        out["items"].append(dict(it, rel=new, cull_rel=it["rel"],
                                 companions=[where.get(c, flat(c)) for c in it.get("companions", [])]))
    return out


def page(name, data, extra=None, assistant="Claude"):
    """A page template with the shared style and folder code inlined and its data written in: one file that
    opens by double-click. extra: {placeholder: text} for a page's own large blocks (thumbnails)."""
    html = (HERE / name).read_text(encoding="utf-8")
    html = html.replace("/*__UI_CSS__*/", (HERE / "ui.css").read_text(encoding="utf-8"))
    html = html.replace("/*__FOLDER_JS__*/", (HERE / "folder.js").read_text(encoding="utf-8"))
    html = html.replace("__POLICY__", ASSISTANTS[assistant]).replace("Claude", assistant)   # before any data goes in
    for k, v in (extra or {}).items():
        html = html.replace(k, v.replace("<", "\\u003c"))                     # all json: a name can never close the script
    return html.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))


def write_cover(pg, im):
    """cover.jpg next to a shoot's pages: the small photo the home page shows for it."""
    im = im.copy()
    im.thumbnail((480, 480))
    im.convert("RGB").save(Path(pg) / "cover.jpg", "JPEG", quality=78)


def write_studio_home(studio):
    """'Photo Studio.html', 'Start here.html' and 'Where your photos go.html' at the top of the studio folder. The shoots found
    under 9 Studio files are written in at build time and refreshed live once the folder is connected."""
    root = Path(studio)
    shoots = sorted((d.name for d in (root / WORK).iterdir() if d.is_dir() and SHOOT_RX.match(d.name)), reverse=True) if (root / WORK).exists() else []
    rows = []
    for s in shoots:
        d, row = root / WORK / s, {"s": s}
        row["pages"] = sorted(p.name for p in d.glob("*.html"))
        f = d / "work" / "icloud.json"                 # written by whoever sends a shoot to an online library
        if f.exists():
            row["i"] = json.loads(f.read_text(encoding="utf-8"))
        rows.append(row)
    alb = root / WORK / "iCloud library" / "albums_page.json"
    albums = json.loads(alb.read_text(encoding="utf-8")).get("summary") if alb.exists() and settings(root)["albums_page"] else None
    data = {"version": VERSION, "rows": rows, "albums": albums, "names": [INBOX, KEEP, ARCHIVE, EDITED, WORK, DELETE]}
    w = who(root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "Photo Studio.html").write_text(page("studio.html", data, assistant=w), encoding="utf-8")
    (root / "Start here.html").write_text(page("start.html", {"version": VERSION, "names": data["names"], "albums": bool(albums), "attach": w != "Claude"}, assistant=w), encoding="utf-8")
    (root / "Where your photos go.html").write_text(page("privacy.html", {"version": VERSION}, assistant=w), encoding="utf-8")
    return root / "Photo Studio.html"
