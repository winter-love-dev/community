# Official themes

Themes for Aoper. Install them in the app from Community.

- `themes/<id>/` holds a theme: `theme.json` (colours), `styles.json` (decoration), `manifest.json` and `release.json` (version and listing text).
- `python3 tools/build.py` writes the release files to `dist/`.
- To publish a change, raise `version` in `release.json` and `output` in `aop-extension.json`, then release it as `<id>-v<version>`. Apps that have the theme show it as an update.

A theme is JSON only. It carries no photos or video.

`v1.0.0` holds older `.aoptheme` files for import by hand.
