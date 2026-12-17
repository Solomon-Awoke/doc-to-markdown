# Doc to Markdown

A small desktop app for Windows that turns documents into Markdown, on your own PC.
Drop in files or a whole folder and get a `.md` file next to each original.
No account, no uploads, no size limit, and it works offline once set up.

![Doc to Markdown window](docs/screenshot.png)

It is a simple window around free open-source converters:

- **Fast mode:** [MarkItDown](https://github.com/microsoft/markitdown) from Microsoft. Quick and light; great for Word, PowerPoint, Excel and PDFs that have real text.
- **Accurate mode:** [Docling](https://github.com/docling-project/docling) from IBM. Slower, but much better on scanned PDFs, complex tables and multi-column pages. It reads the text in images (OCR).
- **Amharic mode:** [Tesseract](https://github.com/tesseract-ocr/tesseract) OCR with Amharic language data. Reads scanned PDFs and photos written in Ethiopic script (Amharic, with English mixed in), which the other two modes can't.

## Features

- Drag and drop files or folders (folders are searched recursively), or browse for files or a folder
- **Mode cards** for Fast, Accurate and Amharic, each showing what it's best for and how fast and accurate it is
- **Nothing starts until you press Convert.** Dropped files wait in a *Ready to convert* card that shows each file's pages, size, mode and estimated time. Remove files with ✕, or change the mode first
- **Mode suggestions:** the app looks inside each file in about a second. A PDF that already has real text gets a *Use Fast* tip; a scan on Fast gets *Use Accurate*; a scan or photo in Amharic gets *Use Amharic*. One click switches; ✕ keeps your choice
- **Save images** switch: keeps a document's pictures in a folder next to the `.md` and links them (Accurate mode)
- **Progress panel**: an overall progress ring, files done of total, time left, one strip segment per file and the page being read
- Every file shows its own percentage and time left. Amharic mode counts real pages; Accurate mode estimates from the page count and the speed measured on your PC, and gets better as you use it
- A summary when a run finishes: files converted, time taken, pages and failures
- Images (PNG, JPG, TIFF, BMP, WebP) go through Docling (or Tesseract in Amharic mode), so their text is read
- Amharic mode keeps paragraphs, turns large lines into `##` headings and fixes the sentence end `፡፡` to `።`
- **Cancel** stops a running conversion and leaves no half-written file
- Never overwrites: if `report.md` exists, the new file is `report (2).md`
- Follows Windows' light or dark theme, and remembers your mode and Save images choice

Supported: PDF, DOCX, PPTX, XLSX, XLS, HTML, EPUB, CSV, JSON, XML, MSG, ZIP, TXT and common image formats.
Not supported: old `.doc` / `.ppt` and `.rtf`. Save those as the newer formats first.

## Install

Needs Windows 10 or 11 and [Python 3.10+](https://www.python.org/downloads/). The window uses Microsoft Edge WebView2, which Windows 11 already has.

```powershell
git clone https://github.com/Solomon-Awoke/doc-to-markdown.git
cd doc-to-markdown
pip install -r requirements.txt
```

Docling downloads its models (about 1 to 2 GB) the first time you use Accurate mode.

### Amharic mode (optional)

Install Tesseract and download the Amharic language data (about 8 MB) from the official `tessdata_best` repository:

```powershell
winget install --id UB-Mannheim.TesseractOCR -e
$td = "$env:LOCALAPPDATA\DocToMarkdown\tessdata"
New-Item -ItemType Directory -Force $td | Out-Null
Copy-Item -Recurse "C:\Program Files\Tesseract-OCR\tessdata\*" $td
Invoke-WebRequest https://github.com/tesseract-ocr/tessdata_best/raw/main/amh.traineddata -OutFile "$td\amh.traineddata"
```

The app looks for `amh.traineddata` in `TESSDATA_PREFIX`, then `%LOCALAPPDATA%\DocToMarkdown\tessdata`, then Tesseract's own `tessdata` folder. The `configs` folder must sit next to it, which the copy above takes care of.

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

- `doc_to_markdown.pyw`: starts the window with pywebview, queues files and runs them one by one. It counts pages, estimates time and learns your PC's speed (saved in `%LOCALAPPDATA%\DocToMarkdown\settings.json`).
- `ui/index.html`: the whole interface (HTML, CSS and JavaScript, no internet needed). It follows Windows' light or dark theme.
- `convert_one.py`: converts a single file. Each file runs in its own process, so Cancel can stop it and a crash in a converter can't close the window. You can also use it from the command line:

```powershell
python convert_one.py fast "report.docx" "report.md" 0
python convert_one.py accurate "scan.pdf" "scan.md" 1   # last arg: save images
python convert_one.py amharic "amharic_scan.pdf" "amharic_scan.md" 0
```

## License

MIT. See [LICENSE](LICENSE). MarkItDown and Docling are MIT-licensed and Tesseract is Apache-2.0-licensed, by their own authors.
