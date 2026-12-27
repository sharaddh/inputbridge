# InputBridge landing page

Serve these three files together from a static host.

- `index.html` contains the page, inline device illustration and keyboard-accessible switch preview.
- `style.css` supplies the responsive layout and reduced-motion behavior.
- `mark.svg` is the brand icon.

No JavaScript, external CSS, third-party fonts, analytics or build step are required. For a local preview, open `index.html` directly or run `python3 -m http.server 8080 --bind 127.0.0.1 --directory landing-page` from the repository root.

The page links to source setup for 0.4.0. Only add download links after matching Windows, Linux and Android packages have been rebuilt and tested. Remove old cached files at the hosting provider when deploying. This repository change does not remove files from an already deployed website.
