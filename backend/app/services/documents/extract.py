import csv
import io
from pathlib import Path


class ExtractionError(Exception):
    pass


def _text(b: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")


def _pdf(p: Path) -> str:
    from pypdf import PdfReader
    pages = [pg.extract_text() or "" for pg in PdfReader(io.BytesIO(p.read_bytes())).pages]
    t = "\n\n".join(x.strip() for x in pages if x.strip())
    if not t:
        raise ExtractionError("PDF sans texte extractible (OCR non disponible)")
    return t


def _docx(p: Path) -> str:
    import docx
    d = docx.Document(io.BytesIO(p.read_bytes()))
    parts = [x.text for x in d.paragraphs if x.text.strip()]
    for tb in d.tables:
        for row in tb.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def _xlsx(p: Path) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(p.read_bytes()), read_only=True, data_only=True)
    try:
        out = []
        for ws in wb.worksheets:
            out.append(f"## {ws.title}")
            for row in ws.iter_rows(values_only=True):
                if any(c is not None for c in row):
                    out.append(" | ".join("" if c is None else str(c) for c in row))
        return "\n".join(out)
    finally:
        wb.close()


def _pptx(p: Path) -> str:
    from pptx import Presentation
    out = []
    for i, sl in enumerate(Presentation(io.BytesIO(p.read_bytes())).slides, 1):
        out.append(f"## Diapositive {i}")
        for sh in sl.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip():
                out.append(sh.text_frame.text.strip())
    return "\n".join(out)


def _csv(p: Path) -> str:
    raw = p.read_bytes()
    rows = csv.reader(io.StringIO(_text(raw)), delimiter=";" if b";" in raw[:2000] else ",")
    return "\n".join(" | ".join(r) for r in rows if any(r))


def extract_text(p: Path) -> str:
    ext = p.suffix.lower()
    try:
        t = {".txt": lambda: _text(p.read_bytes()), ".csv": lambda: _csv(p), ".pdf": lambda: _pdf(p),
             ".docx": lambda: _docx(p), ".xlsx": lambda: _xlsx(p), ".pptx": lambda: _pptx(p)}[ext]()
    except ExtractionError:
        raise
    except KeyError:
        raise ExtractionError(f"Format non supporté: {ext}")
    except Exception as e:
        raise ExtractionError(f"Lecture impossible ({type(e).__name__})") from e
    if not t.strip():
        raise ExtractionError("Document vide")
    return t
