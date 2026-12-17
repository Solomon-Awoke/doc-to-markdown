# Doc to Markdown

A small desktop app for Windows that turns documents into Markdown, on your own PC.
Drop in files or a whole folder and get a `.md` file next to each original.
No account, no uploads, no size limit, and it works offline once set up.

![Doc to Markdown window](docs/screenshot.png)

It is a simple window around two free open-source converters:

- **Fast mode:** [MarkItDown](https://github.com/microsoft/markitdown) from Microsoft. Quick and light; great for Word, PowerPoint, Excel and PDFs that have real text.
- **Accurate mode:** [Docling](https://github.com/docling-project/docling) from IBM. Slower, but much better on scanned PDFs, complex tables and multi-column pages. It reads the text in images (OCR).

## Features

- Drag and drop files or folders (folders are searched recursively), or click to browse
- PDF mode switch: Fast (MarkItDown) or Accurate (Docling)
- Optional: save a document's pictures and link them from the Markdown (Docling)
- Images (PNG, JPG, TIFF, BMP, WebP) always go through Docling, so their text is read
- One file at a time, with a live timer, **Open** button when done and a short reason when it fails
- **Cancel** stops a running conversion and leaves no half-written file
- Never overwrites: if `report.md` exists, the new file is `report (2).md`
- Sharp on high-DPI (scaled) displays

Supported: PDF, DOCX, PPTX, XLSX, XLS, HTML, EPUB, CSV, JSON, XML, MSG, ZIP, TXT and common image formats.
Not supported: old `.doc` / `.ppt` and `.rtf`. Save those as the newer formats first.

## Install

Needs Windows and [Python 3.10+](https://www.python.org/downloads/) (with Tkinter, which the standard installer includes).

```powershell
git clone https://github.com/Solomon-Awoke/doc-to-markdown.git
cd doc-to-markdown
pip install -r requirements.txt
```

Docling downloads its models (about 1 to 2 GB) the first time you use Accurate mode.

## Run

```powershell
pythonw doc_to_markdown.pyw
```

Or double-click `doc_to_markdown.pyw`. To make a desktop shortcut, point it at `pythonw.exe` with the full path to `doc_to_markdown.pyw` as the argument.

## Troubleshooting

**Accurate mode fails with "The converter crashed" and no other message.**
An old `pyarrow` (before 17) can crash `onnxruntime`, which Docling uses, on Windows. Fix:

```powershell
pip install -U pyarrow
```

## How it works

- `doc_to_markdown.pyw`: the window (Tkinter + tkinterdnd2). It queues files and runs them one by one.
- `convert_one.py`: converts a single file. Each file runs in its own process, so Cancel can stop it and a crash in a converter can't close the window. You can also use it from the command line:

```powershell
python convert_one.py fast "report.docx" "report.md" 0
python convert_one.py accurate "scan.pdf" "scan.md" 1   # last arg: save images
```

## License

MIT. See [LICENSE](LICENSE). MarkItDown and Docling are MIT-licensed by their own authors.
