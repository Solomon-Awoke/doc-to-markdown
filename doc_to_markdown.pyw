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
WORKER = APP_DIR / "convert_one.py"
UI = APP_DIR / "ui" / "index.html"
PYTHON = Path(sys.executable).with_name("python.exe")  # console python, run hidden
NO_WINDOW = 0x08000000
SETTINGS = Path(os.path.expandvars(r"%LOCALAPPDATA%\DocToMarkdown\settings.json"))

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


def count_pages(path: Path) -> int:
    if path.suffix.lower() != ".pdf":
        return 1
    try:
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(str(path))
        n = len(pdf)
        pdf.close()
        return max(1, n)
    except Exception:
        return 1


class Job:
    _next = 1

    def __init__(self, path: Path, mode: str, images: bool):
        self.id = Job._next
        Job._next += 1
        self.path = path
        self.mode = mode
        self.images = images and mode == "accurate"
        self.state = "waiting"  # waiting, converting, done, failed, cancelled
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
        }

    def set_estimate(self, speed: dict) -> None:
        ext = self.path.suffix.lower()
        engine = engine_label(self.mode, ext)
        self.total_pages = count_pages(self.path)
        if engine == "Amharic":
            self.estimate = 1.0 + self.total_pages * speed["amharic"]
        elif engine == "Accurate":
            per_page = speed["accurate"] if ext == ".pdf" else 6.0
            self.estimate = DOCLING_STARTUP + self.total_pages * per_page
        else:
            self.estimate = 2.0 + 0.02 * self.total_pages


class Api:
    """Methods the page calls through window.pywebview.api."""

    def __init__(self):
        self._window: webview.Window | None = None
        self._jobs: list[Job] = []
        self._pending: "queue.Queue[Job]" = queue.Queue()
        self._settings = load_settings()
        self._last_output_dir: Path | None = None
        self._batch_start = 1  # first job id of the current run, for the progress panel
        self._settings_seq = 0
        self._lock = threading.Lock()
        threading.Thread(target=self._worker_loop, daemon=True).start()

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
            self._settings.update(mode=mode, images=bool(images))
            self._save_settings()

    def _save_settings(self):
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS.write_text(json.dumps(self._settings), encoding="utf-8")
        except OSError:
            pass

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
        with self._lock:
            if files and not any(j.state in ("waiting", "converting") for j in self._jobs):
                self._batch_start = Job._next  # nothing running: these files start a new run
            for f in files:
                job = Job(f, self._settings["mode"], self._settings["images"])
                job.set_estimate(self._settings["speed"])
                self._jobs.append(job)
                if f.suffix.lower() not in SUPPORTED:
                    job.state, job.note = "failed", "This file type isn't supported"
                else:
                    self._pending.put(job)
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
            self._jobs = [j for j in self._jobs if j.state in ("waiting", "converting")]
        self._push()

    # ----- python -> page -----
    def _find(self, job_id):
        return next((j for j in self._jobs if j.id == job_id), None)

    def _snapshot(self) -> dict:
        return {"jobs": [j.to_dict() for j in self._jobs], "batch": self._batch_start}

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
    webview.start()


if __name__ == "__main__":
    main()
