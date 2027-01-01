# photo-studio

Cull and edit your photos with Claude (or Muse), in three steps: **Cull → Edit → Finished.**

You drop photos into a folder. Claude looks at every one and recommends the keepers by your own rules.
You decide on a simple page, press Apply, and Claude prepares the next step. The finished photos get
natural, professional looks rendered by [darktable](https://www.darktable.org). Nothing is ever deleted.

## Start

1. Install the plugin in Claude and link the computer that holds your photos.
2. Make a folder called `Photo Studio` and, inside it, a folder `1 Inbox`. Put some JPEG or HEIC photos in it.
3. Tell Claude: **new photos**, and a name for the shoot. The first time, Claude asks whether it may copy
   your photos into its workspace; nothing is copied before you say yes. Add **keep about 20** if you
   want a number of keepers.
4. Open `Photo Studio.html` in Chrome or Edge, press **Connect folder** and follow the blue line at the
   top of each page. Say **done** after each page.

**With Muse:** paste `skills/photo-studio/references/muse.md` into a Muse chat and attach the plugin as a zip. Muse
can't open your folder, so photos and results travel through the chat. Your OK to Claude is not an OK to Muse: it asks again.

## The whole flow

| Step | You | Claude |
|---|---|---|
| Add photos | Put a shoot's photos into `1 Inbox`; say **new photos** and a name | Looks at every photo, prepares the Cull page |
| Cull | ✓ stays, ✕ goes to `7 Archive` (copies and failed shots to `8 To delete`, which only you empty); change any pick; press **Apply**; say **done** | Builds the Edit page from `2 Selected` |
| Edit | Choose a look, adjust, crop or discard; press **Apply**; say **done** | Makes the finished photos in `3 Finished` |

**what's next?** gets you one sentence on where a shoot stands. The same guide, with your folder's own
names, is in `Start here.html` in your studio folder.

No photos at hand? Ask Claude to **try the sample**: it uses the 31 test pictures in `selfcheck/fixtures`,
which show every kind of problem the cull looks for.

## What you get

- **Cull.** Ask for a number ("keep about 20") and the page shows it beside the live count. Similar photos collapse behind the best one. Every discard has a one-line reason and a tip
  for next time. Your rules live in `taste.md`, in plain words, and Claude follows them.
- **Edit.** Four looks (Natural, Classic chrome, Nostalgic neg, Hi-contrast B&W), a few sliders, a crop
  you place by hand. Each look tile shows your photo in that look.
- **Finished.** Full-size JPEGs named `<name>_e.jpg`, with their capture date.

## Your photos and your privacy

Read `Where your photos go.html` in your studio folder. In short: Claude asks before it copies any photo;
your originals stay in your folder;
Claude works on copies in its own workspace; the pages are files on your computer and send nothing
anywhere; there is no tracking. Photographed documents that are recognised are blurred and never edited.

## Honest limits

- **JPEG and HEIC.** RAW files and Live Photo clips travel with their photo and are never opened. Finished photos
  are JPEG in standard colour; a HEIC's wider colour and HDR stay in the original.
- **Place.** Finished photos keep the GPS position of the original. `"gps_in_finished": false` leaves it out.
- **Ratings in other apps.** With `"sidecars": true` in `settings.json`, the Cull page's Apply writes a
  `photo.jpg.xmp` next to each discard, marked rejected with Claude's reason. darktable and digiKam read
  it; Lightroom doesn't read sidecars for JPEGs, and the plugin never writes inside your photos. Only the
  Chrome or Edge Apply writes them.
- **Chrome or Edge** to move photos from the pages. Other browsers download a small choices file instead.
- **It needs Claude or Muse.** The scan only measures; the judgement is the assistant's, so each shoot uses your
  plan. Nothing runs on its own on your computer.
- **Not a retoucher.** No skin smoothing, no object removal, no effects.
- **Online libraries.** The plugin lists what to send, what to archive and, once a second copy is confirmed,
  the few files that could go; it never uploads, signs in or
  deletes for you.
- The page test in the self-check needs Node with Playwright; without it that one check is skipped.

## Inside

| Part | What it does |
|---|---|
| `skills/photo-studio` | the one skill: the steps, the rules, how to write a recommendation |
| `scripts/cull_assist.py` | scan and group the photos, build the Cull page |
| `scripts/edit_assist.py` | previews, Claude's per-photo touch, the finished files |
| `scripts/pipeline.py`, `plan.py` | how a photo is rendered; the conservative automatic fixes |
| `scripts/coach.py` | why a photo failed and what to do next time |
| `scripts/icloud.py` | after Finished: what to send, archive or let go, the backup check, exact duplicates |
| `scripts/studio.py` | the folder layout and the user's own files |
| `scripts/pages/` | the pages and their one shared style |
| `looks/` | the darktable styles and the script that builds them |
| `scripts/selfcheck.py`, `selfcheck/` | 31 labelled pictures and the exact results expected from them |

`bash scripts/setup.sh` prepares a Linux workspace (Python 3.11, two small models, darktable);
`python scripts/selfcheck.py --models <dir>` proves the tools behave as calibrated.

## Licence

Not chosen yet: all rights reserved until a licence file is added. Third-party parts: `NOTICE.md`.
