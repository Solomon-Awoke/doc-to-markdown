"""Doc to Markdown: drop files or folders, get .md files next to the originals.

The window is HTML (ui/index.html) shown with pywebview. This file runs the queue:
each file converts in its own process (convert_one.py), so Cancel works and a
converter crash can't close the window.

Modes: Fast = MarkItDown, Accurate = Docling (PDFs and images),
Amharic = Tesseract OCR (PDFs and images). Images always need OCR, so in Fast
mode they go through Docling.
"""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))
import convert_one  # noqa: E402  (shares the Tesseract lookup with the worker)
import packs  # noqa: E402

WORKER = APP_DIR / "convert_one.py"
UI = APP_DIR / "ui" / "index.html"
ICON = APP_DIR / "ui" / "app.ico"
APP_ID = "SolomonAwoke.DocToMarkdown"  # groups the taskbar button under the app's own icon
PYTHON = Path(sys.executable).with_name("python.exe")  # console python, run hidden
NO_WINDOW = 0x08000000
SETTINGS = packs.DATA / "settings.json"

SUPPORTED = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".html", ".htm", ".epub",
    ".csv", ".json", ".xml", ".msg", ".zip", ".txt",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}
MODES = {"fast", "accurate", "amharic"}


def unique_output(src: Path) -> Path:
    out = src.with_suffix(".md")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem} ({n}).md")
        n += 1
    return out


def engine_label(mode: str, ext: str) -> str:
    scan_like = ext == ".pdf" or ext in IMAGE_EXTS
    if mode == "amharic" and scan_like:
        return "Amharic"
    if (mode == "accurate" and ext == ".pdf") or ext in IMAGE_EXTS:
        return "Accurate"
    return "Fast"


# Seconds per page, measured on the author's PC; the app refines them as it runs.
DEFAULT_SPEED = {"accurate": 2.8, "amharic": 1.0}
DOCLING_STARTUP = 15.0  # Docling loads its models before the first page


def load_settings() -> dict:
    try:
        s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except Exception:
        s = {}
    speed = dict(DEFAULT_SPEED)
    for k, v in (s.get("speed") or {}).items():
        if k in speed and isinstance(v, (int, float)) and 0.05 < v < 120:
            speed[k] = float(v)
    return {"mode": s.get("mode") if s.get("mode") in MODES else "fast",
            "images": bool(s.get("images", False)), "speed": speed}


def estimate_for(mode: str, ext: str, pages: int, speed: dict) -> float:
    """Seconds a file is expected to take in a mode."""
    engine = engine_label(mode, ext)
    if engine == "Amharic":
        return 1.0 + pages * speed["amharic"]
    if engine == "Accurate":
        return DOCLING_STARTUP + (pages * speed["accurate"] if ext == ".pdf" else 6.0)
    return 2.0 + (0.05 * pages if ext == ".pdf" else 0.0)


def analyse(path: Path) -> dict:
    """Quick look before converting: page count, real text or scan, and the script.

    Text PDFs are recognised from their text layer (first 5 pages). For scans and
    images, Tesseract's script detection (OSD) looks at one page, about a second.
    """
    ext = path.suffix.lower()
    info = {"pages": 1, "text": False, "script": ""}
    if ext not in IMAGE_EXTS and ext != ".pdf":
        return info
    page_image = None
    try:
        if ext == ".pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(path))
            info["pages"] = max(1, len(pdf))
            sample = range(min(5, len(pdf)))
            chars = 0
            for i in sample:
                tp = pdf[i].get_textpage()
                chars += len("".join(tp.get_text_range().split()))
                tp.close()
            info["text"] = chars / max(1, len(sample)) >= 200
            if not info["text"] and len(pdf):
                middle = pdf[min(len(pdf) - 1, len(pdf) // 2 if len(pdf) > 2 else 0)]
                page_image = OUT_TMP / f"osd_{os.getpid()}_{threading.get_ident()}.png"
                middle.render(scale=150 / 72).to_pil().convert("L").save(page_image)
            pdf.close()
        else:
            page_image = path
        if page_image:
            info["script"] = detect_script(page_image)
    except Exception:
        pass
    finally:
        if page_image and page_image != path:
            try:
                page_image.unlink(missing_ok=True)
            except OSError:
                pass
    return info


def detect_script(image: Path) -> str:
    """'Ethiopic' or 'Latin' from reading one page with Amharic+English; '' if no text.

    (Tesseract's own script detection mistakes Ethiopic for Arabic, so it isn't used.)
    """
    try:
        tessdata = convert_one.find_tessdata()
        cmd = [convert_one.find_tesseract(), str(image), "stdout", "-l", "amh+eng", "--psm", "3"]
        if tessdata:
            cmd += ["--tessdata-dir", tessdata]
        out = subprocess.run(cmd, capture_output=True, timeout=60, creationflags=NO_WINDOW).stdout
        text = out.decode("utf-8", "replace")
    except Exception:
        return ""
    ethiopic = sum(1 for c in text if "\u1200" <= c <= "\u137f")
    latin = sum(1 for c in text if c.isascii() and c.isalpha())
    if ethiopic + latin < 40:
        return ""
    return "Ethiopic" if ethiopic >= 0.3 * (ethiopic + latin) else "Latin"


OUT_TMP = Path(os.environ.get("TEMP", "."))


class Job:
    _next = 1

    def __init__(self, path: Path, mode: str, images: bool):
        self.id = Job._next
        Job._next += 1
        self.path = path
        self.mode = mode
        self.images = images and mode == "accurate"
        self.state = "ready"  # ready, waiting, converting, done, failed, cancelled
        self.size = path.stat().st_size if path.exists() else 0
        self.analysed = False
        self.has_text = False
        self.script = ""
        self.tip_dismissed = False
        self.batch = 0
        self.note = ""
        self.output: Path | None = None
        self.started = 0.0
        self.page = 0
        self.pages = 0
        self.total_pages = 1
        self.estimate = 2.0  # seconds this file is expected to take
        self.finished = 0.0
        self.proc: subprocess.Popen | None = None
        self.cancel_requested = False

    def to_dict(self) -> dict:
        ext = self.path.suffix.lower()
        return {
            "id": self.id, "name": self.path.name, "ext": ext.lstrip("."),
            "state": self.state, "note": self.note,
            "engine": engine_label(self.mode, ext),
            "output": self.output.name if self.output else "",
            "started": self.started * 1000, "finished": self.finished * 1000,
            "page": self.page, "pages": self.pages,
            "total_pages": self.total_pages, "estimate": self.estimate,
            "mode": self.mode, "size": self.size, "analysed": self.analysed,
            "text": self.has_text, "script": self.script, "tip_dismissed": self.tip_dismissed,
            "batch": self.batch, "estimates": self.estimates,
        }

    def set_mode(self, mode: str, images: bool, speed: dict) -> None:
        self.mode = mode
        self.images = images and mode == "accurate"
        self.set_estimate(speed)

    def set_estimate(self, speed: dict) -> None:
        ext = self.path.suffix.lower()
        self.estimates = {m: round(estimate_for(m, ext, self.total_pages, speed), 1) for m in MODES}
        self.estimate = self.estimates[self.mode]


class Api:
    """Methods the page calls through window.pywebview.api."""

    def __init__(self):
        self._window: webview.Window | None = None
        self._jobs: list[Job] = []
        self._pending: "queue.Queue[Job]" = queue.Queue()
        self._settings = load_settings()
        self._last_output_dir: Path | None = None
        self._batch = 0  # number of the current run, for the progress panel
        self._analyse_q: "queue.Queue[Job]" = queue.Queue()
        self._settings_seq = 0
        self._lock = threading.Lock()
        threading.Thread(target=self._worker_loop, daemon=True).start()
        threading.Thread(target=self._analyse_loop, daemon=True).start()
        self._installers: dict[str, packs.Installer] = {}
        self._pack_status = {n: packs.status(n) for n in packs.INFO}

    # ----- page -> python -----
    def get_state(self):
        return {"settings": {"mode": self._settings["mode"], "images": self._settings["images"]},
                **self._snapshot()}

    def set_settings(self, mode, images, seq=0):
        # The page numbers its saves: pywebview runs calls on threads, so they can arrive out of order.
        with self._lock:
            if mode not in MODES or seq < self._settings_seq:
                return
            self._settings_seq = seq
            changed = (mode, bool(images)) != (self._settings["mode"], self._settings["images"])
            self._settings.update(mode=mode, images=bool(images))
            self._save_settings()
            if changed:  # files that haven't started follow the mode cards
                for j in self._jobs:
                    if j.state == "ready":
                        j.set_mode(mode, bool(images), self._settings["speed"])
        if changed:
            self._push()

    def _save_settings(self):
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(self._settings), encoding="utf-8")
        except OSError:
            pass

    # ----- one-time downloads -----
    def install_pack(self, name):
        if name not in packs.INFO or self._pack_status[name]["installed"]:
            return
        if name in self._installers and not self._installers[name].done and not self._installers[name].error:
            return  # already downloading
        inst = packs.Installer(name, PYTHON, lambda n=name: self._pack_changed(n))
        self._installers[name] = inst
        inst.start()
        self._push()

    def cancel_pack(self, name):
        inst = self._installers.get(name)
        if inst:
            inst.cancel()

    def remove_pack(self, name):
        busy = any(j.state in ("waiting", "converting") for j in self._jobs)
        if name in packs.INFO and self._pack_status[name]["source"] == "pack" and not busy:
            packs.remove(name)
            self._installers.pop(name, None)
            self._pack_status[name] = packs.status(name)
            self._push()

    def _pack_changed(self, name):
        inst = self._installers.get(name)
        if inst and (inst.done or inst.error):
            self._pack_status[name] = packs.status(name)
            if inst.error == "cancelled":
                self._installers.pop(name, None)
        self._push()

    def _packs_snapshot(self) -> dict:
        out = {}
        for name, info in packs.INFO.items():
            st, inst = self._pack_status[name], self._installers.get(name)
            state = "installed" if st["installed"] else "missing"
            if inst and not inst.done and not inst.error:
                state = "downloading"
            elif inst and inst.error and not st["installed"]:
                state = "error"
            out[name] = {"state": state, "source": st["source"], "size_mb": info["size_mb"],
                         "title": info["title"], "pct": inst.pct if inst else 0,
                         "left": inst.left if inst else None, "error": inst.error if inst else ""}
        return out

    def browse_files(self):
        paths = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True)
        if paths:
            self.add_paths(list(paths))

    def browse_folder(self):
        paths = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        if paths:
            self.add_paths(list(paths))

    def add_paths(self, raw_paths):
        files: list[Path] = []
        for raw in raw_paths:
            p = Path(raw)
            if p.is_dir():
                files += sorted(f for f in p.rglob("*")
                                if f.is_file() and f.suffix.lower() in SUPPORTED)
            elif p.is_file():
                files.append(p)
        known = {j.path for j in self._jobs if j.state == "ready"}
        with self._lock:
            for f in files:
                if f in known:
                    continue
                job = Job(f, self._settings["mode"], self._settings["images"])
                job.set_estimate(self._settings["speed"])
                self._jobs.append(job)
                if f.suffix.lower() not in SUPPORTED:
                    job.state, job.note = "failed", "This file type isn't supported"
                else:
                    self._analyse_q.put(job)  # wait for Convert; meanwhile look inside
        self._push()

    def convert(self):
        """Start every file that is ready."""
        with self._lock:
            ready = [j for j in self._jobs if j.state == "ready"]
            if not ready:
                return
            if not any(j.state in ("waiting", "converting") for j in self._jobs):
                self._batch += 1  # nothing running: these files start a new run
            for j in ready:
                j.state, j.batch = "waiting", self._batch
                self._pending.put(j)
        self._push()

    def remove(self, job_id):
        with self._lock:
            self._jobs = [j for j in self._jobs if not (j.id == job_id and j.state == "ready")]
        self._push()

    def clear_ready(self):
        with self._lock:
            self._jobs = [j for j in self._jobs if j.state != "ready"]
        self._push()

    def set_job_mode(self, job_id, mode):
        """A suggestion's button in the list: change one file's mode only."""
        job = self._find(job_id)
        if job and job.state == "ready" and mode in MODES:
            job.set_mode(mode, self._settings["images"], self._settings["speed"])
            self._push()

    def dismiss_tip(self, job_id):
        job = self._find(job_id)
        if job:
            job.tip_dismissed = True
            self._push()

    def cancel(self, job_id):
        job = self._find(job_id)
        if not job:
            return
        job.cancel_requested = True
        if job.state == "converting" and job.proc and job.proc.poll() is None:
            job.proc.kill()
        elif job.state == "waiting":
            job.state = "cancelled"
            self._push()

    def open_output(self, job_id):
        job = self._find(job_id)
        if job and job.output and job.output.exists():
            os.startfile(job.output)

    def open_folder(self):
        if self._last_output_dir and self._last_output_dir.exists():
            os.startfile(self._last_output_dir)

    def clear(self):
        with self._lock:
            self._jobs = [j for j in self._jobs if j.state in ("ready", "waiting", "converting")]
        self._push()

    # ----- python -> page -----
    def _find(self, job_id):
        return next((j for j in self._jobs if j.id == job_id), None)

    def _snapshot(self) -> dict:
        return {"jobs": [j.to_dict() for j in self._jobs], "batch": self._batch,
                "packs": self._packs_snapshot()}

    def _learn_speed(self, job: Job) -> None:
        """Refine seconds-per-page from a finished file, so later estimates fit this PC."""
        engine = engine_label(job.mode, job.path.suffix.lower())
        if job.path.suffix.lower() != ".pdf" or engine not in ("Accurate", "Amharic"):
            return
        took = job.finished - job.started
        if engine == "Accurate":
            took -= DOCLING_STARTUP
        if job.total_pages < 3 or took <= 0:
            return
        key = engine.lower()
        old = self._settings["speed"][key]
        self._settings["speed"][key] = round(0.6 * old + 0.4 * (took / job.total_pages), 3)
        self._save_settings()

    def _push(self):
        if self._window:
            data = json.dumps(self._snapshot())
            try:
                self._window.evaluate_js(f"window.renderJobs && window.renderJobs({data})")
            except Exception:
                pass

    # ----- background work -----
    def _analyse_loop(self):
        while True:
            job = self._analyse_q.get()
            if job.state != "ready" or job not in self._jobs:
                continue
            info = analyse(job.path)
            job.total_pages, job.has_text, job.script = info["pages"], info["text"], info["script"]
            job.analysed = True
            job.set_estimate(self._settings["speed"])
            self._push()

    def _worker_loop(self):
        while True:
            job = self._pending.get()
            if job.cancel_requested:
                continue
            out = unique_output(job.path)
            job.output = out
            job.started = time.time()
            job.state = "converting"
            self._push()
            code, note = 1, ""
            try:
                job.proc = subprocess.Popen(
                    [str(PYTHON), str(WORKER), job.mode, str(job.path), str(out),
                     "1" if job.images else "0"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=NO_WINDOW, cwd=str(APP_DIR),
                )
                err_lines: list[str] = []
                drain = threading.Thread(  # stderr can be chatty (Docling); read it alongside
                    target=lambda p=job.proc: err_lines.extend(
                        b.decode("utf-8", "replace").rstrip() for b in p.stderr),
                    daemon=True)
                drain.start()
                for raw in job.proc.stdout:  # "PROGRESS i n" lines from page-by-page modes
                    parts = raw.decode("utf-8", "replace").split()
                    if len(parts) == 3 and parts[0] == "PROGRESS":
                        job.page, job.pages = int(parts[1]), int(parts[2])
                        self._push()
                job.proc.wait()
                drain.join(timeout=5)
                code = job.proc.returncode
                err_text = [line for line in err_lines if line.strip()]
                note = err_text[-1] if err_text else ""
            except Exception as e:
                note = str(e)
            if job.cancel_requested:
                try:
                    out.unlink(missing_ok=True)
                except OSError:
                    pass
                job.state = "cancelled"
            elif code == 0 and out.exists():
                job.state = "done"
                job.finished = time.time()
                self._last_output_dir = out.parent
                self._learn_speed(job)
            else:
                job.state = "failed"
                job.note = note or f"The converter crashed (code {code})"
            if not job.finished:
                job.finished = time.time()
            self._push()


def windows_uses_dark_theme() -> bool:
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def main():
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass
    api = Api()
    window = webview.create_window(
        "Doc to Markdown", url=UI.as_uri(), js_api=api,
        width=820, height=800, min_size=(640, 600),
        background_color="#1b1b1a" if windows_uses_dark_theme() else "#f4f4f1",
    )
    api._window = window

    def on_loaded():
        def on_drop(e):
            files = e.get("dataTransfer", {}).get("files", [])
            paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
            if paths:
                api.add_paths(paths)

        # The page draws its own hover effect; Python only needs the dropped paths.
        doc = window.dom.document
        doc.events.dragover += DOMEventHandler(lambda e: None, prevent_default=True, debounce=500)
        doc.events.drop += DOMEventHandler(on_drop, prevent_default=True)

    window.events.loaded += on_loaded
    webview.start(icon=str(ICON) if ICON.exists() else None)


if __name__ == "__main__":
    main()
