"""Convert one file to Markdown. Run as its own process so the app can cancel it.

Usage: python convert_one.py <engine: fast|accurate|amharic> <input> <output.md> <images: 0|1>
Exit code 0 on success; on failure, prints a short reason to stderr.
"""
import os
import sys
from pathlib import Path

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def convert_fast(src: Path, dst: Path) -> None:
    from markitdown import MarkItDown

    result = MarkItDown().convert(str(src))
    dst.write_text(result.text_content, encoding="utf-8")


def convert_accurate(src: Path, dst: Path, images: bool) -> None:
    # pyarrow must not load before onnxruntime on this PC (old crash); import it first.
    try:
        import onnxruntime  # noqa: F401
    except Exception:
        pass
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling_core.types.doc import ImageRefMode

    opts = PdfPipelineOptions()
    if images:
        opts.generate_picture_images = True
        opts.images_scale = 2.0
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )
    doc = converter.convert(str(src)).document
    mode = ImageRefMode.REFERENCED if images else ImageRefMode.PLACEHOLDER
    doc.save_as_markdown(dst, image_mode=mode)


def find_tesseract() -> str:
    import shutil

    for p in (
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
    ):
        if p and os.path.exists(p):
            return p
    raise RuntimeError("Tesseract isn't installed. See the README, Amharic mode.")


def find_tessdata() -> str | None:
    """The first tessdata folder that has amh.traineddata."""
    for d in (
        os.environ.get("TESSDATA_PREFIX"),
        os.path.expandvars(r"%LOCALAPPDATA%\DocToMarkdown\tessdata"),
        r"C:\Program Files\Tesseract-OCR\tessdata",
    ):
        if d and os.path.exists(os.path.join(d, "amh.traineddata")):
            return d
    raise RuntimeError("Amharic language data (amh.traineddata) is missing. See the README, Amharic mode.")


def ocr_page_markdown(tesseract: str, tessdata: str, image_path: str) -> str:
    """OCR one page image with Tesseract (Amharic + English) and rebuild paragraphs and headings."""
    import csv
    import io
    import statistics
    import subprocess

    tsv = subprocess.run(
        [tesseract, image_path, "-", "--tessdata-dir", tessdata, "-l", "amh+eng", "--psm", "3", "tsv"],
        capture_output=True, creationflags=0x08000000,
    )
    if tsv.returncode != 0:
        raise RuntimeError(tsv.stderr.decode("utf-8", "replace").strip().splitlines()[-1])
    rows = csv.DictReader(io.StringIO(tsv.stdout.decode("utf-8", "replace")), delimiter="\t",
                          quoting=csv.QUOTE_NONE)
    lines: dict[tuple, dict] = {}
    for r in rows:
        text = (r.get("text") or "").strip()
        if r.get("level") != "5" or not text:
            continue
        key = (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))
        ln = lines.setdefault(key, {"words": [], "h": 0})
        ln["words"].append(text)
        ln["h"] = max(ln["h"], int(r["height"]))
    if not lines:
        return ""
    median_h = statistics.median(ln["h"] for ln in lines.values())
    out: list[str] = []
    para: list[str] = []
    prev_par = None
    for key in sorted(lines):
        ln = lines[key]
        text = " ".join(ln["words"])
        if ln["h"] > 1.35 * median_h and len(ln["words"]) <= 12:  # big short line = heading
            if para:
                out.append(" ".join(para))
                para = []
            out.append("## " + text)
            prev_par = None
            continue
        if prev_par is not None and key[:2] != prev_par and para:
            out.append(" ".join(para))
            para = []
        para.append(text)
        prev_par = key[:2]
    if para:
        out.append(" ".join(para))
    md = "\n\n".join(out)
    return md.replace("፡፡", "።").replace("፡ ፡", "።")


def convert_amharic(src: Path, dst: Path) -> None:
    """Tesseract OCR for Ethiopic script. Prints 'PROGRESS i n' per page for the app."""
    import tempfile

    tesseract, tessdata = find_tesseract(), find_tessdata()
    parts: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        if src.suffix.lower() == ".pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(src))
            n = len(pdf)
            for i in range(n):
                print(f"PROGRESS {i + 1} {n}", flush=True)
                img = os.path.join(tmp, "page.png")
                pdf[i].render(scale=300 / 72).to_pil().save(img)
                text = ocr_page_markdown(tesseract, tessdata, img)
                parts.append(f"<!-- page {i + 1} -->\n\n{text}" if n > 1 else text)
            pdf.close()
        else:
            print("PROGRESS 1 1", flush=True)
            parts.append(ocr_page_markdown(tesseract, tessdata, str(src)))
    dst.write_text("\n\n".join(parts).strip() + "\n", encoding="utf-8")


def main() -> int:
    engine, src, dst, images = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] == "1"
    try:
        ext = src.suffix.lower()
        if engine == "amharic" and (ext == ".pdf" or ext in IMAGE_EXTS):
            convert_amharic(src, dst)
        # Images always need Docling: MarkItDown only reads their metadata.
        elif ext in IMAGE_EXTS or (engine == "accurate" and ext == ".pdf"):
            convert_accurate(src, dst, images)
        else:
            convert_fast(src, dst)
    except Exception as e:  # report a short reason, not a traceback
        msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        print(f"{type(e).__name__}: {msg}"[:300], file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
