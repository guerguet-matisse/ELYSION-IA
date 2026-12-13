"""OCR (Tesseract) pour les PDF scannés et les images. Optionnel : sans Tesseract, une erreur claire est signalée."""
import io
import os
import shutil

LANG = os.environ.get("ELYSION_OCR_LANG", "fra+eng")
MAX_PAGES = int(os.environ.get("ELYSION_OCR_MAX_PAGES", "50"))
DPI = 200
MAX_PIXELS = 40_000_000  # garde-fou contre les images géantes (bombes de décompression)


class OcrUnavailable(Exception):
    pass


def available() -> bool:
    return shutil.which("tesseract") is not None


def _tess(img) -> str:
    import pytesseract
    if not available():
        raise OcrUnavailable("OCR non disponible (Tesseract non installé)")
    if img.width * img.height > MAX_PIXELS:
        img.thumbnail((6000, 6000))
    return pytesseract.image_to_string(img.convert("L"), lang=LANG, config="--psm 3", timeout=120)


def ocr_image(data: bytes) -> str:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS * 2
    with Image.open(io.BytesIO(data)) as im:
        frames = []
        for i in range(min(getattr(im, "n_frames", 1), MAX_PAGES)):  # TIFF multipage
            im.seek(i)
            frames.append(_tess(im.copy()).strip())
    return "\n\n".join(f for f in frames if f)


def ocr_pdf(data: bytes) -> str:
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(data)
    try:
        out = []
        for i in range(min(len(pdf), MAX_PAGES)):
            page = pdf[i]
            img = page.render(scale=DPI / 72).to_pil()
            page.close()
            t = _tess(img).strip()
            if t:
                out.append(t)
        return "\n\n".join(out)
    finally:
        pdf.close()
