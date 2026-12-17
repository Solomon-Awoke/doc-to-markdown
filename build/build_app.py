"""Build dist/DocToMarkdown: the app with its own private Python, ready for the installer.

    runtime/   Python 3.12 (embeddable, from python.org) + Fast mode libraries + pip
    app/       doc_to_markdown.pyw, convert_one.py, packs.py, ui/

Amharic and Accurate mode are not included: the app downloads them once when needed.
Run with a Python 3.12 (its pip installs the libraries): python build/build_app.py
"""
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

PY_VERSION = "3.12.3"
ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "build" / "cache"
DIST = ROOT / "dist" / "DocToMarkdown"
RUNTIME, APP = DIST / "runtime", DIST / "app"
LIBS = ["pip", "markitdown[docx,pptx,xlsx,xls,pdf,outlook]==0.1.10", "pywebview>=6", "pypdfium2>=4", "pillow"]
APP_FILES = ["doc_to_markdown.pyw", "convert_one.py", "packs.py", "LICENSE", "README.md"]


def main():
    assert sys.version_info[:2] == (3, 12), "Run this with Python 3.12, to match the bundled runtime"
    shutil.rmtree(DIST, ignore_errors=True)
    CACHE.mkdir(parents=True, exist_ok=True)

    # 1. Python itself
    name = f"python-{PY_VERSION}-embed-amd64.zip"
    zpath = CACHE / name
    if not zpath.exists():
        print("Downloading", name)
        urllib.request.urlretrieve(f"https://www.python.org/ftp/python/{PY_VERSION}/{name}", zpath)
    with zipfile.ZipFile(zpath) as z:
        z.extractall(RUNTIME)
    # let it use site-packages (the embeddable build ignores it by default)
    pth = next(RUNTIME.glob("python3*._pth"))
    pth.write_text("python312.zip\n.\nLib\\site-packages\nimport site\n", encoding="utf-8")

    # 2. Fast mode and the window
    site = RUNTIME / "Lib" / "site-packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--no-warn-script-location",
                    "--disable-pip-version-check", "--target", str(site), *LIBS], check=True)

    # 3. The app
    APP.mkdir(parents=True)
    for f in APP_FILES:
        shutil.copy2(ROOT / f, APP / f)
    shutil.copytree(ROOT / "ui", APP / "ui")

    for junk in DIST.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)
    size = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"Built {DIST}  ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
