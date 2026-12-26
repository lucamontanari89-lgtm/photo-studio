# Self-check fixtures

31 labelled photos in three folders. `golden.json` holds the exact flags the scan produces on them;
`scripts/selfcheck.py` re-scans a copy and fails on any difference. The fixtures carry no GPS: the
self-check gives the scan a round-number place and a time zone instead.

| File | Intent | Golden |
|---|---|---|
| 09/IMG_0001, 0002 | sharp portrait + burst twin | none (same burst) |
| 09/IMG_0003 | gaussian blur | BLUR |
| 09/IMG_0004 | horizontal motion blur | MOTION?, SOFT |
| 09/IMG_0005 | heavy sensor noise | NOISE |
| 09/IMG_0006 | face blurred, background sharp | FOCUS_BEHIND |
| 09/IMG_0007 | tight crop, face cut | SOFT |
| 09/IMG_E0001 | phone-edited pair | EDITED_PAIR |
| 09/IMG_0100, 0101 | close portrait, eyes open / eyelids painted shut | none / EYES_CLOSED |
| 08/IMG_0200, 0202 | golden-hour landscape, other framing | none |
| 08/IMG_0201 | same, rotated 3° | TILT (and the edit straightens it) |
| 08/IMG_0203 | hazy | HAZE |
| 07/IMG_0300 | noon, hard shadows | HARSH |
| 07/IMG_0301 | noon, soft hazy light | HAZE (not HARSH) |
| 09/IMG_0400 | underexposed copy of 0500's scene | UNDER, DUP_COPY |
| 09/IMG_0401 | night city, low key | none (not UNDER) |
| 09/IMG_0402 | overexposed | OVER, BLOWN |
| 09/IMG_0403 | pocket shot | ACCIDENT, UNDER |
| 09/IMG_0404, 0405 | finger over lens / clean reference, sunny facade | FINGER? + HARSH / HARSH |
| 09/IMG_0500 | 1/8 s at 50 mm | SHAKE_RISK |
| 09/IMG_0600 | printed form | DOCUMENT |
| 09/Screenshot_2026.png | screenshot | SCREENSHOT |
| 09/IMG_0700-0710 | group photos, small faces | none |
| 08/IMG_0001_copy | byte-identical copy | DUP_EXACT |
| 08/WhatsApp_Image | re-saved forwarded copy | DUP_COPY, NO_EXIF |

Where each picture comes from, and its licence: `SOURCES.md`.

Known limit, deliberately accepted: a three-quarter face is only compared with frontal references, so
half-shut eyes on a turned face are not flagged; matching by pose instead flagged a laughing squint as
half-closed on real photos. Claude's own look at the photos covers this case.

To change a threshold: change the script, run `selfcheck.py --write-golden`, review the diff of
golden.json line by line, update this table, bump the plugin version.
