"""Build dist/packs/amharic-pack.zip: Tesseract (program only) + Amharic/English data.

Upload it to the GitHub release named in packs.RELEASE_URL.
Usage: python build/make_amharic_pack.py [tesseract folder] [tessdata folder]
"""
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESS = Path(sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\Tesseract-OCR")
DATA = Path(sys.argv[2] if len(sys.argv) > 2 else os.path.expandvars(r"%LOCALAPPDATA%\DocToMarkdown\tessdata"))
OUT = ROOT / "dist" / "packs" / "amharic-pack.zip"

# Only what tesseract.exe needs to read text; training tools are left out.
TOOLS = {"tesseract.exe"}
LANGS = {"amh.traineddata", "eng.traineddata", "osd.traineddata"}

OUT.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in TESS.iterdir():
        if f.name in TOOLS or f.suffix.lower() == ".dll":
            z.write(f, f"tesseract/{f.name}")
    for name in ("LICENSE", "doc/LICENSE"):
        if (TESS / name).exists():
            z.write(TESS / name, "tesseract/LICENSE-tesseract.txt")
    for f in DATA.rglob("*"):
        rel = f.relative_to(DATA)
        if f.is_file() and (f.name in LANGS or rel.parts[0] in ("configs", "tessconfigs")):
            z.write(f, f"tessdata/{rel.as_posix()}")
print(f"{OUT}  {OUT.stat().st_size / 1e6:.0f} MB")
