"""Package the three local builds and prepare the static downloads page."""
from __future__ import annotations

import hashlib
import re
import shutil
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def checksum(path: Path) -> str:
    with path.open("rb") as handle:
        return f"{hashlib.file_digest(handle, 'sha256').hexdigest()}  {path.name}\n"


def verify_apps(apk: Path, linux: Path, windows: Path) -> None:
    """Catch incomplete copies before publishing a fresh manifest for them."""
    with linux.open("rb") as handle:
        if handle.read(6) != b"\x7fELF\x02\x01":
            raise SystemExit(f"Missing Linux executable header in {linux}")
    with windows.open("rb") as handle:
        header = handle.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise SystemExit(f"Missing Windows executable header in {windows}")
        handle.seek(int.from_bytes(header[60:], "little"))
        if handle.read(6) != b"PE\0\0\x64\x86":
            raise SystemExit(f"Missing Windows x64 PE header in {windows}")
    if not zipfile.is_zipfile(apk):
        raise SystemExit(f"Invalid APK in {apk}")
    with zipfile.ZipFile(apk) as package:
        if "AndroidManifest.xml" not in package.namelist() or package.testzip():
            raise SystemExit(f"Incomplete APK in {apk}")


def main() -> None:
    gradle = (ROOT / "android/app/build.gradle.kts").read_text(encoding="utf-8")
    version = re.search(r'versionName\s*=\s*"(\d+\.\d+\.\d+)"', gradle).group(1)
    prefix = f"InputBridge-{version}"
    folder = ROOT / "release" / version
    apps = [folder / f"{prefix}-{target}" for target in ("Android.apk", "Linux-x86_64", "Windows-x64.exe")]
    docs = [folder / "README.txt", folder / "THIRD-PARTY-NOTICES.txt"]
    site = ROOT / "landing-page"
    index = (site / "index.html").read_text(encoding="utf-8")
    buttons = (site / "downloads.html").read_text(encoding="utf-8").format(version=version)
    marker = "<!-- release downloads -->"
    if index.count(marker) != 1 or f"InputBridge {version}" not in index:
        raise SystemExit("Check the version and download section in landing-page/index.html")

    # Only these public files belong in the ZIP and site. The parent release
    # directory can contain local signing material and older binaries.
    manifest = folder / "SHA256SUMS.txt"
    files = apps + docs + [manifest]
    if set(re.findall(r'href="downloads/([^"]+)"', buttons)) != {file.name for file in files}:
        raise SystemExit("Download links must match the files in this release.")
    for file in apps + docs:
        if file.is_symlink() or not file.is_file() or file.stat().st_size == 0:
            raise SystemExit(f"Expected a regular, non-empty file at {file}")
    verify_apps(*apps)
    manifest.write_text("".join(map(checksum, apps)), encoding="ascii", newline="\n")

    archive = folder / f"{prefix}-All.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as bundle:
        for file in files:
            entry = zipfile.ZipInfo.from_file(file, arcname=file.name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if file == apps[1] else 0o100644) << 16
            bundle.writestr(entry, file.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=3)
    with zipfile.ZipFile(archive) as bundle:
        for file in files:
            if bundle.read(file.name) != file.read_bytes():
                raise SystemExit(f"Archive verification failed for {file.name}")
    archive.with_suffix(".zip.sha256").write_text(checksum(archive), encoding="ascii", newline="\n")

    output = site / "build"
    downloads = output / "downloads"
    downloads.mkdir(parents=True, exist_ok=True)
    for file in files:
        shutil.copy2(file, downloads / file.name)
    for asset in ("style.css", "mark.svg"):
        shutil.copy2(site / asset, output / asset)
    (output / "index.html").write_text(index.replace(marker, buttons.rstrip()), encoding="utf-8")
    print(f"Verified {archive}\nPrepared {output / 'index.html'}")


if __name__ == "__main__":
    main()
