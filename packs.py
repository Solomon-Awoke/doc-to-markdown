"""Optional modes that are downloaded once, the first time they're needed.

    Amharic mode   Tesseract + Amharic/English data, one zip from the GitHub release
    Accurate mode  Docling and its AI engine (from PyPI) + its models (from Hugging Face)

Each pack lives in %LOCALAPPDATA%\\DocToMarkdown\\packs\\<name> and is marked
installed by a small installed.json, so a half-finished download never counts.
When the app runs from source on a PC that already has Tesseract or Docling,
those are used and nothing is downloaded ("system").
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

DATA = Path(os.path.expandvars(r"%LOCALAPPDATA%\DocToMarkdown"))
PACKS = DATA / "packs"
NO_WINDOW = 0x08000000

# Where the Amharic pack zip is published. DOC2MD_PACKS_URL overrides it (for testing).
RELEASE_URL = "https://github.com/Solomon-Awoke/doc-to-markdown/releases/download/packs-v1"
DOCLING_VERSION = "2.159.1"

INFO = {
    # size_mb: space on disk once installed (shown to the user); the rest steer the progress bar
    "amharic": {"title": "Amharic mode", "size_mb": 180},
    "accurate": {"title": "Accurate mode", "size_mb": 2300},
}
ACCURATE_PIP_BYTES = 1_900_000_000   # downloaded wheels + unpacked libraries (measured: 0.9 + 1.5 GB, overlapping)
ACCURATE_MODEL_BYTES = 770_000_000   # layout, table and OCR models (measured)


def pack_dir(name: str) -> Path:
    return PACKS / name


def is_pack_installed(name: str) -> bool:
    return (pack_dir(name) / "installed.json").exists()


# ----- Amharic -----
def tesseract_exe() -> str | None:
    candidates = [
        pack_dir("amharic") / "tesseract" / "tesseract.exe" if is_pack_installed("amharic") else None,
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    ]
    return next((str(p) for p in candidates if p and os.path.exists(p)), None)


def tessdata_dir() -> str | None:
    """The first tessdata folder that has amh.traineddata."""
    candidates = [
        pack_dir("amharic") / "tessdata" if is_pack_installed("amharic") else None,
        os.environ.get("TESSDATA_PREFIX"),
        DATA / "tessdata",
        r"C:\Program Files\Tesseract-OCR\tessdata",
    ]
    return next((str(d) for d in candidates if d and os.path.exists(os.path.join(d, "amh.traineddata"))), None)


# ----- Accurate -----
def accurate_site() -> Path:
    return pack_dir("accurate") / "Lib" / "site-packages"


def accurate_models() -> Path | None:
    m = pack_dir("accurate") / "models"
    return m if is_pack_installed("accurate") and m.exists() else None


def use_accurate_pack() -> None:
    """Worker side: put the downloaded Docling in front of the app's own libraries."""
    if is_pack_installed("accurate"):
        import site

        sys.path.insert(0, str(accurate_site()))
        site.addsitedir(str(accurate_site()))  # also reads its .pth files


def status(name: str) -> dict:
    """{'installed': bool, 'source': 'pack' | 'system' | ''}"""
    if is_pack_installed(name):
        return {"installed": True, "source": "pack"}
    if name == "amharic" and tesseract_exe() and tessdata_dir():
        return {"installed": True, "source": "system"}
    if name == "accurate" and importlib.util.find_spec("docling") is not None:
        return {"installed": True, "source": "system"}
    return {"installed": False, "source": ""}


def dir_size(p: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def remove(name: str) -> None:
    shutil.rmtree(pack_dir(name), ignore_errors=True)


class Cancelled(Exception):
    pass


class Installer:
    """Downloads and installs one pack on a thread. Read .pct, .left and .error while it runs."""

    def __init__(self, name: str, python: Path, on_change):
        self.name, self.python, self.on_change = name, python, on_change
        self.pct, self.left, self.error, self.done = 0.0, None, "", False
        self._cancel = False
        self._proc: subprocess.Popen | None = None
        self._t0 = time.time()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def cancel(self):
        self._cancel = True
        if self._proc and self._proc.poll() is None:
            self._proc.kill()

    # progress: fraction 0..1 of the whole job; time left from the rate so far
    def _progress(self, frac: float):
        frac = max(0.0, min(0.99, frac))
        if frac > self.pct + 0.002 or frac >= 0.99:
            self.pct = frac
            spent = time.time() - self._t0
            self.left = spent * (1 - frac) / frac if frac > 0.03 and spent > 3 else None
            self.on_change()

    def _run(self):
        target = pack_dir(self.name)
        try:
            shutil.rmtree(target, ignore_errors=True)
            target.mkdir(parents=True, exist_ok=True)
            if self.name == "amharic":
                self._install_amharic(target)
            else:
                self._install_accurate(target)
            if self._cancel:
                raise Cancelled
            (target / "installed.json").write_text(
                json.dumps({"installed": time.strftime("%Y-%m-%d %H:%M"), "size": dir_size(target)}),
                encoding="utf-8")
            self.pct, self.done = 1.0, True
        except Cancelled:
            shutil.rmtree(target, ignore_errors=True)
            self.error = "cancelled"
        except Exception as e:
            shutil.rmtree(target, ignore_errors=True)
            self.error = friendly_error(e)
        self.on_change()

    def _install_amharic(self, target: Path):
        base = os.environ.get("DOC2MD_PACKS_URL", RELEASE_URL).rstrip("/")
        part = target / "amharic-pack.zip.part"
        with urllib.request.urlopen(f"{base}/amharic-pack.zip", timeout=30) as r, open(part, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) or 80_000_000
            got = 0
            while chunk := r.read(1 << 16):
                if self._cancel:
                    raise Cancelled
                f.write(chunk)
                got += len(chunk)
                self._progress(0.92 * got / total)
        with zipfile.ZipFile(part) as z:
            z.extractall(target)
        part.unlink()
        if not (target / "tesseract" / "tesseract.exe").exists():
            raise RuntimeError("The download was incomplete. Please try again.")

    def _run_watched(self, cmd: list[str], env: dict, measure, lo: float, hi: float):
        """Run a command; while it runs, map measure() (0..1) onto lo..hi of the progress."""
        log = self.log_path()
        with open(log, "ab") as out:
            self._proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, env=env,
                                          creationflags=NO_WINDOW)
            while self._proc.poll() is None:
                if self._cancel:
                    self._proc.kill()
                    raise Cancelled
                self._progress(lo + (hi - lo) * min(1.0, measure()))
                time.sleep(0.7)
        if self._cancel:
            raise Cancelled
        if self._proc.returncode != 0:
            lines = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
            errors = [ln for ln in lines if ln.startswith("ERROR") or "Error:" in ln]
            raise RuntimeError((errors or lines[-1:] or [f"exit code {self._proc.returncode}"])[-1])

    def log_path(self) -> Path:
        DATA.mkdir(parents=True, exist_ok=True)
        return DATA / f"{self.name}-download.log"

    def _install_accurate(self, target: Path):
        site, models, tmp = accurate_site(), target / "models", target / "tmp"
        tmp.mkdir()
        env = dict(os.environ, TMP=str(tmp), TEMP=str(tmp), PYTHONUTF8="1",
                   HF_HUB_DISABLE_SYMLINKS_WARNING="1", HF_HUB_DISABLE_TELEMETRY="1")
        self.log_path().write_text("", encoding="utf-8")
        # 1. Docling and its AI engine (PyTorch, CPU build) from PyPI, straight into the pack.
        # --prefix (not --target, whose deep temporary folder breaks Windows' 260-character
        # path limit on PyTorch's files); --ignore-installed leaves the app's own libraries alone.
        self._run_watched(
            [str(self.python), "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check",
             "--no-warn-script-location", "--ignore-installed", "--prefix", str(target),
             f"docling=={DOCLING_VERSION}", "pyarrow>=17"],
            env, lambda: (dir_size(tmp) + dir_size(target / "Lib")) / ACCURATE_PIP_BYTES, 0.0, 0.62)
        shutil.rmtree(tmp, ignore_errors=True)
        # 2. Its models from Hugging Face, into the pack (used offline from then on)
        code = ("import sys, site; sys.path.insert(0, sys.argv[1]); site.addsitedir(sys.argv[1]);"
                "import onnxruntime;"
                "from pathlib import Path;"
                "from docling.utils.model_downloader import download_models;"
                "download_models(output_dir=Path(sys.argv[2]), with_layout=True, with_tableformer=True,"
                " with_rapidocr=True, with_form_field_classifier=False, with_code_formula=False,"
                " with_picture_classifier=False)")
        self._run_watched([str(self.python), "-c", code, str(site), str(models)], env,
                          lambda: dir_size(models) / ACCURATE_MODEL_BYTES, 0.62, 0.99)


def friendly_error(e: Exception) -> str:
    text = str(e)
    low = text.lower()
    if any(k in low for k in ("getaddrinfo", "urlopen error", "connection", "timed out", "11001", "resolve")):
        return "No internet connection. Connect and try again."
    if "no space" in low or "errno 28" in low:
        return "Not enough free disk space."
    return text[:200] or type(e).__name__
