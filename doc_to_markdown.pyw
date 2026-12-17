"""Doc to Markdown: drop files or folders, get .md files next to the originals.

Fast mode uses Microsoft MarkItDown; Accurate mode uses Docling for PDFs.
Images always go through Docling (it reads the text in them).
Each file converts in its own process (convert_one.py), so Cancel works.
"""
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from tkinterdnd2 import DND_FILES, TkinterDnD

APP_DIR = Path(__file__).resolve().parent
WORKER = APP_DIR / "convert_one.py"
PYTHON = Path(sys.executable).with_name("python.exe")  # console python, run hidden
NO_WINDOW = 0x08000000

SUPPORTED = {
    ".pdf", ".docx", ".pptx", ".xlsx", ".xls", ".html", ".htm", ".epub",
    ".csv", ".json", ".xml", ".msg", ".zip", ".txt",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}

# Palette: clean and light
BG = "#f6f6f4"
CARD = "#ffffff"
BORDER = "#dcdcd8"
TEXT = "#1f1f1e"
MUTED = "#6b6b67"
ACCENT = "#2f6fdb"
SUCCESS = "#2e7d32"
DANGER = "#c62828"
FONT = "Segoe UI"


def unique_output(src: Path) -> Path:
    out = src.with_suffix(".md")
    n = 2
    while out.exists():
        out = src.with_name(f"{src.stem} ({n}).md")
        n += 1
    return out


def fmt_elapsed(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60} min {sec % 60:02d} s" if sec >= 60 else f"{sec} s"


class Job:
    def __init__(self, path: Path):
        self.path = path
        self.state = "waiting"  # waiting, converting, done, failed, cancelled
        self.output: Path | None = None
        self.started = 0.0
        self.engine = "fast"
        self.images = False
        self.progress = ""
        self.proc: subprocess.Popen | None = None
        self.cancel_requested = False
        self.row: dict = {}


class App:
    def __init__(self, root: TkinterDnD.Tk):
        self.root = root
        self.jobs: list[Job] = []
        self.pending: "queue.Queue[Job]" = queue.Queue()
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.last_output_dir: Path | None = None

        root.title("Doc to Markdown")
        self.k = k = root.winfo_fpixels("1i") / 96  # display scaling (1.0 at 100%)
        root.geometry(f"{int(760 * k)}x{int(640 * k)}")
        root.minsize(int(620 * k), int(520 * k))
        root.configure(bg=BG)
        self._styles()
        self._build()

        threading.Thread(target=self._worker_loop, daemon=True).start()
        self.root.after(150, self._poll_events)
        self.root.after(1000, self._tick)

    # ---------- look ----------
    def _styles(self):
        s = ttk.Style()
        s.theme_use("clam")
        s.configure(".", font=(FONT, 10), background=CARD, foreground=TEXT)
        s.configure("TButton", padding=(12, 5), background=CARD, bordercolor=BORDER,
                    lightcolor=CARD, darkcolor=CARD, relief="flat")
        s.map("TButton", background=[("active", "#eeeeeb")])
        s.configure("Small.TButton", padding=(8, 2), font=(FONT, 9))
        s.configure("Seg.TRadiobutton", padding=(12, 5), background=CARD, indicatoron=False,
                    bordercolor=BORDER, relief="flat")
        s.map("Seg.TRadiobutton",
              background=[("selected", "#e6e6e2"), ("active", "#f0f0ed")],
              foreground=[("selected", TEXT), ("!selected", MUTED)])
        s.configure("TCheckbutton", background=CARD, foreground=MUTED)
        s.map("TCheckbutton", background=[("active", CARD)])
        s.configure("Horizontal.TProgressbar", troughcolor="#ececea", background=ACCENT,
                    bordercolor="#ececea", lightcolor=ACCENT, darkcolor=ACCENT, thickness=4)

    def _build(self):
        outer = tk.Frame(self.root, bg=BG, padx=16, pady=16)
        outer.pack(fill="both", expand=True)
        card = tk.Frame(outer, bg=CARD, highlightbackground=BORDER, highlightthickness=1,
                        padx=20, pady=18)
        card.pack(fill="both", expand=True)

        # Drop zone (dashed look via canvas)
        self.drop = tk.Canvas(card, height=int(150 * self.k), bg=CARD, highlightthickness=0, cursor="hand2")
        self.drop.pack(fill="x")
        self.drop.bind("<Configure>", self._draw_drop)
        self.drop.bind("<Button-1>", lambda e: self._browse_files())
        self.drop.drop_target_register(DND_FILES)
        self.drop.dnd_bind("<<DropEnter>>", lambda e: self._drop_hover(True))
        self.drop.dnd_bind("<<DropLeave>>", lambda e: self._drop_hover(False))
        self.drop.dnd_bind("<<Drop>>", self._on_drop)
        self._hover = False

        # Options row
        opts = tk.Frame(card, bg=CARD)
        opts.pack(fill="x", pady=(14, 12))
        tk.Label(opts, text="Mode", bg=CARD, fg=MUTED, font=(FONT, 10)).pack(side="left")
        seg = tk.Frame(opts, bg=BORDER, padx=1, pady=1)
        seg.pack(side="left", padx=(10, 18))
        self.mode = tk.StringVar(value="fast")
        for i, (label, value) in enumerate((("Fast", "fast"), ("Accurate (Docling)", "accurate"),
                                            ("Amharic (Tesseract)", "amharic"))):
            tk.Radiobutton(seg, text=label, value=value, variable=self.mode, indicatoron=False,
                           font=(FONT, 10), bg=CARD, fg=MUTED, selectcolor="#e6e6e2",
                           activebackground="#f0f0ed", relief="flat", bd=0, padx=12, pady=4,
                           offrelief="flat", cursor="hand2").pack(side="left", padx=(1 if i else 0, 0))
        self.images = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text="Save images", variable=self.images).pack(side="left")
        tk.Label(opts, text="Saved next to the original", bg=CARD, fg=MUTED,
                 font=(FONT, 9)).pack(side="right")

        # File list (scrollable)
        list_wrap = tk.Frame(card, bg=BORDER, padx=1, pady=1)
        list_wrap.pack(fill="both", expand=True)
        self.list_canvas = tk.Canvas(list_wrap, bg=CARD, highlightthickness=0)
        sb = ttk.Scrollbar(list_wrap, orient="vertical", command=self.list_canvas.yview)
        self.list_canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.list_canvas.pack(side="left", fill="both", expand=True)
        self.list_frame = tk.Frame(self.list_canvas, bg=CARD)
        self._list_win = self.list_canvas.create_window((0, 0), window=self.list_frame, anchor="nw")
        self.list_frame.bind("<Configure>", lambda e: self.list_canvas.configure(
            scrollregion=self.list_canvas.bbox("all")))
        self.list_canvas.bind("<Configure>", lambda e: self.list_canvas.itemconfigure(
            self._list_win, width=e.width))
        self.list_canvas.bind_all("<MouseWheel>", lambda e: self.list_canvas.yview_scroll(
            int(-e.delta / 120), "units"))
        self.empty_label = tk.Label(self.list_frame, text="Your converted files will show up here.",
                                    bg=CARD, fg=MUTED, font=(FONT, 10), pady=28)
        self.empty_label.pack(fill="x")

        # Footer
        foot = tk.Frame(card, bg=CARD)
        foot.pack(fill="x", pady=(12, 0))
        self.summary = tk.Label(foot, text="", bg=CARD, fg=MUTED, font=(FONT, 10))
        self.summary.pack(side="left")
        ttk.Button(foot, text="Open output folder", command=self._open_output_folder).pack(side="right")
        ttk.Button(foot, text="Clear list", command=self._clear_list).pack(side="right", padx=(0, 8))

    def _draw_drop(self, _e=None):
        c = self.drop
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        color = ACCENT if self._hover else "#b9b9b4"
        c.create_rectangle(2, 2, w - 2, h - 2, outline=color, dash=(6, 4), width=2)
        if self._hover:
            c.create_rectangle(4, 4, w - 4, h - 4, outline="", fill="#f1f5fd")
        s = self.k
        c.create_text(w / 2, 42 * s, text="⬆", font=(FONT, 20), fill=MUTED)
        c.create_text(w / 2, 80 * s, text="Drop files or a folder here", font=(FONT, 12, "bold"), fill=TEXT)
        c.create_text(w / 2, 104 * s, text="PDF, Word, PowerPoint, Excel, HTML, EPUB, images. No size limit.",
                      font=(FONT, 9), fill=MUTED)
        c.create_text(w / 2, 128 * s, text="or click to browse", font=(FONT, 9, "underline"), fill=ACCENT)

    def _drop_hover(self, on: bool):
        self._hover = on
        self._draw_drop()
        return "copy"

    # ---------- adding files ----------
    def _on_drop(self, event):
        self._drop_hover(False)
        self._add_paths(self.root.tk.splitlist(event.data))

    def _browse_files(self):
        paths = filedialog.askopenfilenames(title="Choose files to convert")
        if paths:
            self._add_paths(paths)

    def _add_paths(self, raw_paths):
        files: list[Path] = []
        for raw in raw_paths:
            p = Path(raw)
            if p.is_dir():
                files += sorted(f for f in p.rglob("*") if f.is_file() and f.suffix.lower() in SUPPORTED)
            elif p.is_file():
                files.append(p)
        if self.empty_label.winfo_ismapped() and files:
            self.empty_label.pack_forget()
        for f in files:
            job = Job(f)
            self.jobs.append(job)
            self._make_row(job)
            if f.suffix.lower() not in SUPPORTED:
                self._set_state(job, "failed", "This file type isn't supported")
                continue
            job.engine = self.mode.get()
            job.images = self.images.get()
            self.pending.put(job)
        self._update_summary()

    # ---------- rows ----------
    def _make_row(self, job: Job):
        row = tk.Frame(self.list_frame, bg=CARD, padx=12, pady=9)
        row.pack(fill="x")
        tk.Frame(self.list_frame, bg="#ececea", height=1).pack(fill="x")
        ext = job.path.suffix.lower().lstrip(".").upper()[:4] or "FILE"
        tk.Label(row, text=ext, width=5, bg="#f0f0ed", fg=MUTED, font=(FONT, 8, "bold")).pack(side="left")
        mid = tk.Frame(row, bg=CARD)
        mid.pack(side="left", fill="x", expand=True, padx=10)
        name = tk.Label(mid, text=job.path.name, bg=CARD, fg=TEXT, font=(FONT, 10), anchor="w")
        name.pack(fill="x")
        detail = tk.Label(mid, text="", bg=CARD, fg=MUTED, font=(FONT, 8), anchor="w")
        bar = ttk.Progressbar(mid, mode="indeterminate", style="Horizontal.TProgressbar")
        btn = ttk.Button(row, text="Cancel", style="Small.TButton", command=lambda j=job: self._cancel(j))
        btn.pack(side="right")
        status = tk.Label(row, text="Waiting", bg=CARD, fg=MUTED, font=(FONT, 9))
        status.pack(side="right", padx=10)
        job.row = {"detail": detail, "bar": bar, "btn": btn, "status": status}

    def _set_state(self, job: Job, state: str, note: str = ""):
        job.state = state
        r = job.row
        if not r:
            return
        r["bar"].stop()
        r["bar"].pack_forget()
        if state == "converting":
            ext = job.path.suffix.lower()
            scan_like = ext == ".pdf" or ext in IMAGE_EXTS
            if job.engine == "amharic" and scan_like:
                label = "Amharic (Tesseract)"
            elif (job.engine == "accurate" and ext == ".pdf") or ext in IMAGE_EXTS:
                label = "Accurate (Docling)"
            else:
                label = "Fast"
            r["detail"].configure(text=label)
            r["detail"].pack(fill="x")
            r["bar"].pack(fill="x", pady=(4, 0))
            r["bar"].start(12)
            r["status"].configure(text="Converting… 0 s", fg=ACCENT)
        elif state == "done":
            r["detail"].configure(text=str(job.output.name))
            r["detail"].pack(fill="x")
            r["status"].configure(text="✓ Done", fg=SUCCESS)
            r["btn"].configure(text="Open", command=lambda p=job.output: os.startfile(p))
        elif state == "failed":
            r["detail"].configure(text=note or "Couldn't convert this file", fg=DANGER)
            r["detail"].pack(fill="x")
            r["status"].configure(text="Failed", fg=DANGER)
            r["btn"].pack_forget()
        elif state == "cancelled":
            r["status"].configure(text="Cancelled", fg=MUTED)
            r["detail"].pack_forget()
            r["btn"].pack_forget()
        self._update_summary()

    def _update_summary(self):
        counts = {s: sum(j.state == s for j in self.jobs)
                  for s in ("done", "converting", "waiting", "failed")}
        parts = [f"{counts['done']} done"]
        if counts["converting"]:
            parts.append(f"{counts['converting']} converting")
        if counts["waiting"]:
            parts.append(f"{counts['waiting']} waiting")
        if counts["failed"]:
            parts.append(f"{counts['failed']} failed")
        self.summary.configure(text=" · ".join(parts) if self.jobs else "")

    # ---------- actions ----------
    def _cancel(self, job: Job):
        job.cancel_requested = True
        if job.state == "converting" and job.proc and job.proc.poll() is None:
            job.proc.kill()
        elif job.state == "waiting":
            self._set_state(job, "cancelled")

    def _clear_list(self):
        keep = [j for j in self.jobs if j.state in ("waiting", "converting")]
        for child in self.list_frame.winfo_children():
            if child is not self.empty_label:
                child.destroy()
        self.jobs = []
        for j in keep:
            self.jobs.append(j)
            self._make_row(j)
            self._set_state(j, j.state)
        if not self.jobs:
            self.empty_label.pack(fill="x")
        self._update_summary()

    def _open_output_folder(self):
        target = self.last_output_dir
        if target and target.exists():
            os.startfile(target)

    # ---------- background work ----------
    def _worker_loop(self):
        while True:
            job = self.pending.get()
            if job.cancel_requested:
                continue
            out = unique_output(job.path)
            job.output = out
            job.started = time.time()
            self.events.put(("start", job, ""))
            try:
                job.proc = subprocess.Popen(
                    [str(PYTHON), str(WORKER), job.engine, str(job.path), str(out),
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
                        job.progress = f"Page {parts[1]} of {parts[2]}"
                job.proc.wait()
                drain.join(timeout=5)
                code = job.proc.returncode
                err_text = [line for line in err_lines if line.strip()]
                note = err_text[-1] if err_text else ""
            except Exception as e:
                code, note = 1, str(e)
            if job.cancel_requested:
                if out.exists():
                    try:
                        out.unlink()
                    except OSError:
                        pass
                self.events.put(("cancelled", job, ""))
            elif code == 0 and out.exists():
                self.events.put(("done", job, ""))
            else:
                if not note and code not in (0, 1):
                    note = f"The converter crashed (code {code})"
                self.events.put(("failed", job, note))

    def _poll_events(self):
        try:
            while True:
                kind, job, note = self.events.get_nowait()
                if kind == "start":
                    self._set_state(job, "converting")
                elif kind == "done":
                    self.last_output_dir = job.output.parent
                    self._set_state(job, "done")
                elif kind == "failed":
                    self._set_state(job, "failed", note)
                else:
                    self._set_state(job, "cancelled")
        except queue.Empty:
            pass
        self.root.after(150, self._poll_events)

    def _tick(self):
        for j in self.jobs:
            if j.state == "converting" and j.row:
                where = f"{j.progress} · " if j.progress else "Converting… "
                j.row["status"].configure(text=f"{where}{fmt_elapsed(time.time() - j.started)}")
        self.root.after(1000, self._tick)


def main():
    try:  # sharp text on scaled displays
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = TkinterDnD.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
