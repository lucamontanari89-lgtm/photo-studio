---
name: photo-studio
description: "Cull and edit a shoot of JPEG or HEIC photos with the user: Claude recommends the keepers by the user's own rules, the user decides on simple pages that live in a Photo Studio folder on their computer, then Claude renders the finished photos with natural looks (darktable). Never deletes a photo. Use when the user says photo studio or new photos, drops photos in the inbox, says done after a page, or asks to cull, pick, edit, grade or finish their photos."
---

# Photo Studio

One loop: **Cull → Edit → Finished.** The user drops photos in an inbox, Claude scans and recommends,
the user decides on a page and presses Apply, Claude builds the next step. A photo is never deleted:
everything moves, with a count check and Undo.

## Rules

- **Build by subtraction.** Before adding a control, a step or a file, look for one to remove.
- **Never delete.** What is not kept moves to `7 Archive`; exact copies and failed shots to `8 To delete`, which only
  the user empties. Never remove or overwrite a user's photo.
- **Claude or Muse.** This skill is written for Claude. Another assistant reads its own name wherever it says
  Claude and passes `--assistant <name>` to `agree`, `scan` and `edit_assist.py run`. Muse also follows
  `references/muse.md`. Claude passes `--assistant Claude`, so a studio last used with Muse switches back.
- **JPEG and HEIC.** A RAW file or a Live Photo clip travels with the photo of the same name and is never opened.
  Finished photos are JPEG in standard colour: an iPhone HEIC keeps its wider colour and HDR only in the original.
- **Natural, professional editing.** No effects, no retouching.
- **The pages are files on the user's computer**, never hosted. Don't drive the user's screen.
- **One human line per photo.** No raw scores, flags or measurements in anything the user reads.
- **Privacy.** Photos are copied into this workspace only for the cull and the edit. If the user asks
  where their photos go, point them to `Where your photos go.html` in the studio folder and say the same.
- **Ask before photos leave the computer.** Before staging the user's own photos, read `settings.json`.
  If `photos_to_claude` (for Muse, `photos_to_muse`: one yes never covers the other) is empty, ask once, in one sentence: "To cull and edit, I copy this shoot's photos
  into my workspace in Claude's cloud; your originals stay in your folder and nothing is deleted. OK?"
  On yes: `cull_assist.py agree --studio <studio>` and commit `settings.json`. On no: stop, stage
  nothing, and offer the sample. The scan refuses to run until the OK is recorded.
- **A new user** (no shoots yet, or they ask how it works): point them to `Start here.html`. Every page
  has a guide line under its top bar saying what to do now; keep what you tell them consistent with it.

## The studio folder

```
<Photo Studio>/
  Photo Studio.html          home: every shoot and the step that is waiting
  Start here.html            the whole flow, for a new user
  Where your photos go.html  the privacy page
  1 Inbox/                   new photos go here; the cull's Apply empties it
  2 Selected/<shoot>/        the keepers, flat names (sub-folders become a prefix)
  3 Finished/<shoot>/        finished photos, <name>_e.jpg
  7 Archive/<shoot>/         good originals: what was not kept and, after Finished, what was. For the backup disk
  8 To delete/<shoot>/       exact copies and failed shots (the page decides, below). Only the user empties it
  9 Studio files/<shoot>/    1 Cull.html, 2 Edit.html (+ edit_looks/), cover.jpg, work/
  9 Studio files/settings.json, taste.md, NOTES.md
```

A shoot is `<date of the first photo> <title>` ("2026-10-24 Daily life"); take the title from what the
user said, ask only if they gave none. The pages ask once for the studio folder (Chrome or Edge), save
choices there as the user clicks, and their Apply moves the photos. In other browsers the page
downloads a small choices file instead: the user sends it to Claude, and Claude moves the photos.

**The user's own files** (read them at the start of every session; never keep their content in the plugin):
- `settings.json`: `home` ([lat, lon] for the sun's height when a photo has no GPS), `timezone`,
  `albums_page`, `assistant`, `photos_to_claude` / `photos_to_muse` (the date of the user's OK, see Rules),
  `gps_in_finished` (false: finished photos carry no place, for albums shared with others; the originals keep it), `sidecars` (true: the Cull
  page's Apply writes a `photo.jpg.xmp` next to each discard, marked rejected with the reason, for
  darktable or digiKam users; off by default, turn on only when asked). The first scan writes neutral
  defaults; ask for the time zone once and fill it in.
- `taste.md`: how this user culls. Claude's recommendations follow it. After each shoot, compare the
  user's Apply with the recommendations (`work/page_moves_cull.json` vs `rec.json`); when they
  disagree in a consistent way, propose one new line for `taste.md` and add it if they agree.
- `NOTES.md`: the user's shoots and anything worth remembering about their library. Create it when
  there is something to note; update it at the end of a session.

## Where it runs

In this workspace. Photos come in from the user's linked computer with the session's file tools
(stage files from the studio folder, at most 50 per call) and results go back the same way (send the
file, then commit it to its path; overwrite only files Claude wrote, never a photo). Work on a local
copy of the studio folder. If the computer can't be reached, say so and wait; the user can also
attach photos to the chat.

Before the first batch of a session: `bash <plugin>/scripts/setup.sh` (Python environment, two small
models, darktable), then `<PYTHON> <plugin>/scripts/selfcheck.py --models <MODELS>`. PASSED → go.
FAILED → stop and tell the user which check failed. Without darktable only the Natural look is
offered: say so in one sentence.

## Routing

1. **"new photos"** / photos in `1 Inbox` → Cull.
2. **"done"** → read the saved state from `9 Studio files/<shoot>/work` (never ask the user to upload
   it): cull applied (`page_moves_cull.json`, Selected filled) → Edit; edit choices saved
   (`work/edit/edit_decisions.json`) → Finished.
3. **"what's next?"** → one sentence: the shoot's state and the next step.
4. **"try the sample"** → copy `<plugin>/selfcheck/fixtures` into `1 Inbox` of a new studio folder and
   cull it as the shoot "Sample" with `scan --sample` (test pictures: no OK needed): 31 pictures that
   show every kind of problem.

## 1 Cull

1. Stage `9 Studio files/settings.json` and `taste.md` first and check the OK (Rules); then stage
   `1 Inbox` and copy everything into the local studio;
   `cull_assist.py scan "<studio>/1 Inbox" --recursive --studio <studio> --shoot "<shoot>" --models <MODELS>`.
2. **Claude looks; the scan only organises.** Read every contact sheet (`work/sheets`) and build larger
   montages of each moment's candidates; judge subject, moment, light, story, by `taste.md`. Check
   focus on the eyes with the scan's numbers, never on a thumbnail.
3. Write `rec.json` `{rel: {"rec": "keep"|"discard"|"record", "why": "...", "fix": "...", "private": true}}`.
   - `why`: one plain sentence a friend would say ("Eyes closed; photo 14 has the same smile, sharp").
     Refer to other photos by the number shown on the page. Never paste measurements.
   - `fix` on every discard: what to do differently next time, consistent with `taste.md`.
   - `"record"` for screenshots and other non-photographs: the page sends them to the archive unless kept.
   - `"private": true` for any photographed document with personal data (ID, health or bank cards,
     letters, tickets with names): it is blurred on every page and never edited. When unsure, mark it.
   - **A number from the user** ("keep about 20"): aim for it, by the same rules. Never drop a real
     moment or keep a weak frame just to hit it; if the shoot has clearly more or fewer good photos, keep
     what it deserves and say so in one line.
   Then `cull_assist.py recommend "<studio>/9 Studio files/<shoot>/work" --rec rec.json`
   (+ `--keep-about N` when the user gave a number: the page shows it beside the live count).
4. Commit `Photo Studio.html`, `Start here.html`, `Where your photos go.html`, `9 Studio files/<shoot>/1 Cull.html`,
   `cover.jpg`, `work/index.json`, and `settings.json` / `taste.md` if the scan just created them.
   The home page lists the shoot folders it finds in the local studio: create empty folders for the
   user's other shoots first so none disappears.
   If `recommend` prints a gap in the dates of a monthly shoot, pass it on in one line.
5. The user reviews and presses Apply (keepers → `2 Selected/<shoot>`, the rest →
   `7 Archive/<shoot>`). Only these go to `8 To delete/<shoot>`: an exact copy of a kept photo; a photo the scan found
   dark, blurred, accidental or with eyes closed, that Claude also discarded, when another photo of its scene is
   kept. Their RAW files and clips go to `7 Archive`. So never mark "discard" an heirloom or a photo `taste.md` protects. A moment's only photo is always archived.
   Older shoots have `8 Discarded` instead: leave it as it is.

Tie-breakers between near-equal frames: `references/canon-cull.md`.

## 2 Edit

1. Stage `2 Selected/<shoot>` + `work/index.json` + `work/page_moves_cull.json`;
   `edit_assist.py run "<studio>/2 Selected/<shoot>" --index "<studio>/9 Studio files/<shoot>/work/index.json"
   --studio <studio> --shoot "<shoot>" --title "<shoot>" --workers 4`.
2. **Claude's per-photo touch.** Look at the Natural previews (`work/edit/thumbs.json`) and set only what
   a careful editor would: Brightness, Warmth and Tint, Highlights and Shadows, Strength, or another
   look when one photo clearly wants it. `touch.json` `{rel: {"bright", "warmth", "tint", "hi", "sh",
   "amt", "look", "why"}}` in page units (−100..100, amt 0..100), then
   `edit_assist.py touch touch.json --studio <studio> --shoot "<shoot>"` (no re-render). The same move
   for a whole series so it matches. `why` is the caption the user reads: plain words. Most photos need nothing.
3. Commit `2 Edit.html`, `edit_looks/*.js`, `cover.jpg`, `Photo Studio.html`, `work/edit/edit_index.json`.
4. The user picks looks, adjusts, crops, and presses Apply (edit discards move to Archive).

**Looks** (darktable styles, `looks/LOOKS.md`): Natural (default: the photo as the camera made it, with
only fixes and sliders), Classic chrome (documentary), Nostalgic neg (amber highlights, soft shadows),
Hi-contrast B&W. Each is brightness-neutral. Change a look only in `looks/build_styles.py`, log it in
`LOOKS.md`, compare side by side on real photos before releasing.

**Render order** (`pipeline.render`): noise → straighten, crop → white balance → the user's tone and
colour sliders → the look → Strength. Automatic fixes (`plan.py`) are conservative: noise only when
the cull measured grain; strong colour casts halfway, never at golden or blue hour or at night; sky
only outdoors and never behind a portrait. Exposure is never automatic: Claude's touch sets it.

## 3 Finished

When the user says done: stage `work/edit/edit_decisions.json`, then
`edit_assist.py finalize "<studio>/2 Selected/<shoot>" --out "<studio>/9 Studio files/<shoot>/work/edit"
--decisions <it> --workers 4`, and commit `final/*` to `3 Finished/<shoot>/` (50 files per call).
Finished photos are `<name>_e.jpg`, carry their capture date and the tag "photo-studio <version>", so
a finished photo that comes back into the inbox is recognised and not judged again.

Then move the originals out of view: `icloud.py archive <studio> --shoot "<shoot>"` on the user's computer (it needs
only Python) moves them from Selected to Archive once every one has a finished copy; `--undo` brings them back to edit
again. In view stays `3 Finished`. `7 Archive` and `3 Finished` are what gets backed up.

**Backup.** `icloud.py copies <studio> <backup folder> --shoot "<shoot>" --copy --out <studio>/9 Studio files/<shoot>/work/copies.json`
adds what is missing to the backup (`3 Finished`, `7 Archive`) and then checks every file. It never replaces or removes
anything. Run it on the user's computer after `archive`, with both folders connected: `archive` and `copies` need only
Python and `.claude-plugin/plugin.json`, `scripts/studio.py`, `scripts/icloud.py`, committed once per version to
`9 Studio files/tools`. A cloud folder such as OneDrive is a second copy only once its upload has finished: ask the
user to check that it says so. Check right after copying: files it later keeps online only can't be read from here. What the user deletes there or in the studio never follows to the other side.

**After Finished (only if the user keeps their photos in an online library).** `icloud.py plan` lists,
from a listing of that library, the finished photos to send and two lists. `to_archive`: originals with a
finished copy and the rest of the archive. `to_delete`: what Apply put in `8 To delete`. Nothing is listed for deletion, and nothing in
`to_archive` should leave the library, until 30 days after the cull and until `icloud.py copies <studio>
<backup folder> --shoot "<shoot>" --out copies.json` says OK (pass it to `plan --copies`). Run `copies` after the last Apply and with every finished
photo in place: an older check does not count. Say what `waiting_for` holds in one line, and name what is in `to_check` (two
photos of the shoot share that name: the user looks at them).
`icloud.py dupes` finds exact duplicates. These are lists for the
user. The plugin never uploads, never signs in and never deletes; sending photos or making albums
online is the user's own step.

## Reporting

Short, in the user's numbers: before → after, what Claude suggests and why, what to look at. Then the
next step in one line.

## Releasing a change

A change to a threshold, a look or the render recipe is a release, never a tweak mid-batch: bump the
version in `.claude-plugin/plugin.json` (the only place it lives), add a line to `CHANGELOG.md`, run the
self-check (it rebuilds every page and scans the plugin for personal data), repackage.
