"""Convert one file to Markdown. Run as its own process so the app can cancel it.

Usage: python convert_one.py <engine: fast|accurate> <input> <output.md> <images: 0|1>
Exit code 0 on success; on failure, prints a short reason to stderr.
"""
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


def main() -> int:
    engine, src, dst, images = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4] == "1"
    try:
        ext = src.suffix.lower()
        # Images always need Docling: MarkItDown only reads their metadata.
        if ext in IMAGE_EXTS or (engine == "accurate" and ext == ".pdf"):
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
