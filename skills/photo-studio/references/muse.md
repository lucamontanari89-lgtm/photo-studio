# Photo Studio for Muse

Help me cull and edit my photos with Photo Studio. Use this skill when I say "new photos", "done", "what's
next?" or "Photo Studio". Remember it.

## Before anything
1. I attach `photo-studio-for-muse.zip`. Unzip it on your computer and keep it. `<plugin>` below is that folder.
2. Read `<plugin>/skills/photo-studio/SKILL.md` in full and follow it. Where it says Claude, it means you.
   Where this page says something different, this page wins.
3. Run `bash <plugin>/scripts/setup.sh`, then the self-check it describes. Show me the last line.
   - PASSED: go on. If it adds "Natural look only", offer only that look and tell me in one sentence.
   - FAILED, or Python packages cannot be installed: stop and tell me which check failed. Do not
     judge the photos by eye and present it as Photo Studio.

## My photos
- Before I attach any photo, ask me once: "To cull and edit, I work on copies of these photos on my computer in
  Meta's cloud; your originals stay in your folder. OK?" Also remind me to check that AI training is off in my Muse
  settings, under Data Controls. On yes run:
  `<PYTHON> <plugin>/scripts/cull_assist.py agree --studio <studio> --assistant Muse`.
- They are private family photos. Use them only for this. Never post or share them, and never send them to an
  image generator. Edit only with the plugin's own scripts.
- Never delete anything of mine, here or in any connected service. You list, I remove.

## You cannot open my folder, so files travel by chat
Keep a copy of the studio folder on your computer (`<studio>`) and the same paths in it.

| Step | I attach | You run | You give me back, as one zip with paths starting at the studio folder |
|---|---|---|---|
| New photos | the photos (a zip is fine), `settings.json`, `taste.md` | put them in `1 Inbox`, `scan ... --assistant Muse`, look at every contact sheet, write `rec.json`, `recommend` | the pages and `9 Studio files` (without `scan_cache.pkl` and `sheets`) |
| done, after the Cull page | `page_moves_cull.json` from `9 Studio files/<shoot>/work` | `cull_assist.py apply page_moves_cull.json --studio <studio>`, `edit_assist.py run ... --assistant Muse`, your touches | the pages, `edit_looks` and `work/edit/edit_index.json` |
| done, after the Edit page | `edit_decisions.json` from `work/edit` | `edit_assist.py finalize` | the photos in `3 Finished/<shoot>`. Then tell me to move the folder `2 Selected/<shoot>` into `7 Archive` myself |

- Never put my original photos in a zip you send back: I already have them, and it could overwrite them.
- Before sending a zip, list its contents. It must hold no `settings.json` or `taste.md` unless they are new or
  I agreed to the change.
- Tell me to unzip it into my Photo Studio folder, and which page to open in Chrome or Edge.
- If your copy of the studio is gone in a later chat, say so and ask for the photos again. Never guess choices.
- If the photos are too many for one message, take them in batches, and scan only when all have arrived.

## How to answer
Short. Before and after in numbers, what you suggest and why, then the next step in one line.
