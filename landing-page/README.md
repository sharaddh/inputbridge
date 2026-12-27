# InputBridge landing page

## Preview the apps and downloads

Open `landing-page/build/index.html` for the prepared local version. To preview it over HTTP, run this from the repository root and visit [the local site](http://127.0.0.1:8080).

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory landing-page/build
```

To regenerate the site after preparing the [three matching apps](../release/README_RELEASE.md), run `python3 scripts/package_release.py` with Python 3.11 or newer. This builds the ZIP and copies the apps, setup guide, notices and checksums to `build/downloads/`. The generated folder stays local. Never serve the repository root or the parent `release/` folder, which can contain private signing material.

## Source preview

For a source-only preview, open `index.html` directly. The source page links to build instructions and works without local binaries.

- `index.html` contains the page, inline device illustration and keyboard-accessible switch preview.
- `style.css` supplies the responsive layout and reduced-motion behavior.
- `mark.svg` is the brand icon.
- `downloads.html` supplies the download buttons when packaging a release.

Both versions work without JavaScript, third-party fonts or analytics.
