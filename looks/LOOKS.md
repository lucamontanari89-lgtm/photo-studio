# Photo Studio looks (darktable styles)

The looks are darktable styles, built from darktable's own presets plus a few simple module settings by
`build_styles.py`. The exported `.dtstyle` files in `darktable/` can be imported in darktable itself
(Lighttable > Styles > import) and are what Photo Studio renders with (`darktable-cli in.jpg out.jpg --style
"Photo Studio - <look>" --core --configdir <dir>`). **Every change to a look bumps `LOOKS_VERSION` in
`build_styles.py` and gets a line here.** Judge each change side by side on real photos before releasing.

Rebuild: `python build_styles.py <darktable data.db> darktable/`. darktable creates `data.db` on its first run
(`darktable-cli any.jpg out.jpg --core --configdir <dir>`). darktable-cli never overwrites an output: delete old
renders first.

Natural is no style: the photo as the camera made it, with only the fixes and sliders.

The looks are inspired by in-camera colour modes. They are not affiliated with, or copied from, any camera maker.

## History

- **v3**: a palette for street and daily life. Four looks, each with a different job: Natural; **Classic
  chrome** (firm curve, colour held back, saturation 0.72 so darker skin does not grey, highlights a touch
  warm); **Nostalgic neg** (amber highlights, soft tone equalizer, gentle colour); **Hi-contrast B&W**. No
  exposure lift in any look (the photo is already corrected; a lift blew bright facades) and no local contrast
  (crunchy skin). Grain only on B&W, with a no-grain twin for noisy photos. Each look is
  **brightness-neutral**: an exposure step cancels its curve's shift, calibrated on 8 photos (median against
  Natural: chrome +0.5, nostalgic 0, B&W +1). Old choices map: cinematic -> natural, classic_negative ->
  nostalgic_neg.
- **v2**: an exposure lift before the curves, after the first set measured 20-30 levels darker than the
  original. Removed again in v3.
- **v1**: the first darktable set, replacing looks built in code.
