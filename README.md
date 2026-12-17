# Doc to Markdown

A small desktop app for Windows that turns documents into Markdown, on your own PC.
Drop in files or a whole folder and get a `.md` file next to each original.
No account, no uploads, no size limit, and it works offline once set up.

**Download:** [latest release](https://github.com/Solomon-Awoke/doc-to-markdown/releases/latest)
**Built by:** [Solomon Awoke](https://soulluos.netlify.app)

![Doc to Markdown window](docs/screenshot.png)

## Why I built it

Most document converters assume every file is a clean English PDF. Here in Ethiopia that is rarely true. A lot of what we need to convert is scanned, or in Amharic, or both, and generic tools fall apart: broken characters, messy layouts, or nothing at all.

So this app looks at each file for a second before converting it. It checks whether a PDF has real text or is just a scan, and whether it is in Amharic, then suggests the right mode. The big AI models only download if you actually pick a mode that needs them, which matters when internet is slow or expensive.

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

**Download the installer** from the [Releases page](https://github.com/Solomon-Awoke/doc-to-markdown/releases/latest) and run `DocToMarkdown-Setup-1.0.0.exe`. No Python needed, and no admin rights: it installs for your user, adds *Doc to Markdown* to the Start menu (and the desktop if you like), and can be removed from **Settings → Apps**.

Windows may show "Windows protected your PC" because the installer isn't code-signed. Click **More info → Run anyway**.

### One-time downloads

The installer includes Fast mode (about 66 MB to download). The other two modes are downloaded **once**, the first time you pick them, and then work offline for good:

| Mode | One-time download | What it brings |
|---|---|---|
| Amharic | 180 MB on disk (67 MB download) | Tesseract OCR with Amharic and English data, from this repo's release |
| Accurate | 2.3 GB on disk (about 1.6 GB download, roughly 5 minutes) | Docling and its AI engine (PyTorch) from PyPI, and its models from Hugging Face |

Downloaded modes live in `%LOCALAPPDATA%\DocToMarkdown\packs`. **Modes & downloads** at the bottom of the window shows them and can remove one to free space. Uninstalling asks whether to remove them too.

## Run from source

Needs Windows 10 or 11 and [Python 3.10+](https://www.python.org/downloads/). The window uses Microsoft Edge WebView2, which Windows 11 already has.

```powershell
git clone https://github.com/Solomon-Awoke/doc-to-markdown.git
cd doc-to-markdown
pip install -r requirements.txt
pythonw doc_to_markdown.pyw
```

If Docling (`pip install docling`) or Tesseract with Amharic data is already on your PC, the app uses them and offers no download. Otherwise it downloads the modes as above.

### Build the installer

```powershell
python build\build_app.py                        # dist\DocToMarkdown: the app with its own Python
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" build\DocToMarkdown.iss   # dist\DocToMarkdown-Setup-1.0.0.exe
python build\make_amharic_pack.py                 # dist\packs\amharic-pack.zip, for the packs-v1 release
```

## Troubleshooting

**Accurate mode fails with "The converter crashed" and no other message.**
An old `pyarrow` (before 17) can crash `onnxruntime`, which Docling uses, on Windows. Fix:

```powershell
pip install -U pyarrow
```

## How it works

- `doc_to_markdown.pyw`: starts the window with pywebview, queues files and runs them one by one. It counts pages, estimates time and learns your PC's speed (saved in `%LOCALAPPDATA%\DocToMarkdown\settings.json`).
- `packs.py`: the one-time downloads: where each mode lives, whether it's installed, and downloading, installing and removing it.
- `ui/index.html`: the whole interface (HTML, CSS and JavaScript, no internet needed). It follows Windows' light or dark theme.
- `convert_one.py`: converts a single file. Each file runs in its own process, so Cancel can stop it and a crash in a converter can't close the window. You can also use it from the command line:

```powershell
python convert_one.py fast "report.docx" "report.md" 0
python convert_one.py accurate "scan.pdf" "scan.md" 1   # last arg: save images
python convert_one.py amharic "amharic_scan.pdf" "amharic_scan.md" 0
```

## The tricky parts

- **Spotting Amharic.** Tesseract's own script detection mistakes Ethiopic for Arabic. So the app reads one page and counts Ethiopic characters (Unicode U+1200 to U+137F) against Latin ones instead.
- **Rebuilding the page.** OCR gives back a flat pile of words. Amharic mode rebuilds them into lines, paragraphs and `##` headings, and fixes punctuation like `፡፡` back into `።`.
- **Staying responsive.** Each file converts in its own process, so Cancel works right away and a crashing converter can't take the window down with it.

## Author

Solomon Awoke. See more of my work at [soulluos.netlify.app](https://soulluos.netlify.app) or on [GitHub](https://github.com/Solomon-Awoke).

## License

MIT. See [LICENSE](LICENSE). MarkItDown and Docling are MIT-licensed and Tesseract is Apache-2.0-licensed, by their own authors.
