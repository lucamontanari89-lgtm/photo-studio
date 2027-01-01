# Changes

- **0.22.0** Fixes from an outside review. No new features.
  **No photo lost or hidden:** a camera photo and a phone photo with the same number (`IMG_1.jpg`, `IMG_1.HEIC`) are
  two photos, each with its own finished copy; the RAW or clip of a failed shot goes to `7 Archive`, never to
  `8 To delete`; Apply writes its log before it moves anything, so after an interruption Apply finishes and Undo brings
  everything back, and Undo says when a file could not go back; the same for `icloud.py archive`, which only touches
  its own shoot; a RAW without a JPEG no longer stops the Edit step; finalize stops if two photos would share a name.
  **Removed:** the scan cache (a pickle file, which could run code if someone swapped it) and the bundled `darktablerc`
  (darktable writes its own; the looks come out the same).
  **Closed:** a name holding `</script>` cannot break a page; a backup check counts only if it is newer than the last
  Apply and covers every finished photo; the self-check says when it could not try the pages, and looks for secrets;
  the GitHub workflow can only read; `.gitignore` keeps photos and personal files out.
- **0.21.1** **Added:** `icloud.py copies --copy` makes the backup before it checks it: Finished to `3 Finished`, every
  other good original to `7 Archive`. It never overwrites or removes anything there, and never copies `8 To delete`.
- **0.21.0** Claude or Muse, and folders in layers.
  **Folders:** `7 Archive` (every good original, for the backup disk) and `8 To delete` (exact copies, and dark, blurred,
  accidental or eyes-closed shots with a better photo of the same scene kept) replace `8 Discarded`. Apply sorts
  them and Undo puts them back. `icloud.py archive` moves a finished shoot's originals from Selected to Archive.
  Shoots made before keep their `8 Discarded`.
  **Added:** the assistant is a choice (`--assistant Muse`; the pages use its name, and each assistant needs its
  own OK before it gets photos); `references/muse.md`, the text to give Muse; `cull_assist.py apply` repeats a
  page's Apply in the assistant's copy; `icloud.py copies` checks a shoot against the backup disk; finished
  photos without their place (`"gps_in_finished": false`); a line when a shoot has a gap of more than a week.
  **Changed:** `icloud.py plan` lists for deletion only what Apply put in `8 To delete`, after 30 days and with two copies confirmed. Everything else it used to list, originals
  included, is now "to archive". A Live Photo's clip travels with its photo. Model files are used only if they are
  exactly the expected ones. **Removed:** the second list of model addresses in `setup.sh`.
  **Tested:** HEIC through the whole flow; shut and open eyes in dark photos and on small faces. Without darktable the
  self-check now passes for the Natural look alone instead of crashing.
- **0.20.2** **Fixed:** with the newer face model, shut eyes are marked closed again, not half closed, and an
  out-of-focus face is no longer marked half closed. Both face models now give the same result on the test pictures.
- **0.20.1** **Fixed:** setup works again: it asked for a MediaPipe version that is no longer published (0.10.14, now 0.10.15).
- **0.20.0** Asks first, aims for a number, marks discards for other apps.
  **Added:** Claude asks once before copying any photo into its workspace, and the scan refuses until the
  OK is in `settings.json` (`cull_assist.py agree`; the sample needs none); "keep about N": Claude aims for
  the number and the Cull page shows it beside the live count; optional `.xmp` sidecars for discards
  (`"sidecars": true`), rejected with Claude's reason, read by darktable and digiKam, taken back by Undo
  unless another app changed them. **Fixed:** darktable's `photo.jpg.xmp` now travels with its photo.
- **0.19.0** Every working page says what to do now. **Added:** a guide line under the top bar of the
  Home, Cull, Edit and albums pages, following the page's state (connect the folder, check the picks,
  confirm, tell Claude done); `Start here.html` in the studio folder, the whole flow for a new user.
  **Removed:** the separate note box under the top bar (Apply's result now shows in the guide line), the
  "How it works" panel on the home page (now a link to Start here), the repeated To delete instructions
  on the albums page.
- **0.18.0** Made ready to share, by subtraction.
  **Removed:** everything about one person (names, places, shoots, taste) from the code and the skill: it
  now lives in the user's own `settings.json`, `taste.md` and `NOTES.md`; RAW decoding; tips written for one
  camera model; taste learning (`learn`, `taste.json`); the albums proposal mode and `library.py`; the
  rename tool and old folder names; the shoot page; stars, the labels panel and raw measurements on the
  Cull page; the Straightened and Kept original filters and the "cooler" captions on the Edit page; the
  per-page version labels; GPS in the test pictures, and the test pictures without a clear licence.
  **Changed:** one shared style for every page, following the system's light or dark mode, usable on a
  laptop or a tablet; similar photos collapse behind the selected one; the large view shows the real photo
  from the folder; each look tile shows the photo in that look; Apply says what it did, offers Undo and
  the next step; browsers that can't save into a folder download a choices file; photographed documents are
  blurred and never edited; a "Where your photos go" page; the albums page is a read-only mirror. The plugin
  no longer describes how to work with any online photo service.
- **0.17.0 and earlier** Private versions.
