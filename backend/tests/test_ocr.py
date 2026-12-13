"""OCR réel avec Tesseract (ignoré si Tesseract n'est pas installé)."""
import io
import shutil
import pytest
from PIL import Image, ImageDraw, ImageFont
from app.services.documents import ocr
from app.services.documents.extract import ExtractionError, extract_text

needs = pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract non installé")
TEXT = ["Procédure de maintenance", "Graisser les axes chaque mois", "Facture numéro 2025-042"]


def font(size):
    for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def scan(lines=TEXT, size=(1700, 900)):
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    for i, l in enumerate(lines):
        d.text((90, 90 + i * 120), l, fill="black", font=font(56))
    return im


def norm(t):
    return " ".join(t.lower().split())


@needs
@pytest.mark.parametrize("ext,fmt", [(".png", "PNG"), (".jpg", "JPEG"), (".tiff", "TIFF")])
def test_image_ocr(tmp_path, ext, fmt):
    p = tmp_path / f"scan{ext}"; scan().save(p, fmt)
    t = norm(extract_text(p))
    assert t.startswith("[texte reconnu par ocr]") and "maintenance" in t and "graisser les axes" in t and "2025-042" in t


@needs
def test_scanned_pdf_ocr_multipage_and_text_pdf_untouched(tmp_path):
    p = tmp_path / "scan.pdf"
    scan().save(p, "PDF", resolution=150, save_all=True, append_images=[scan(["Deuxième page signée"])])
    t = norm(extract_text(p))
    assert "graisser les axes" in t and "deuxième page" in t.replace("deuxieme", "deuxième")
    from test_documents import make_pdf
    q = tmp_path / "texte.pdf"; make_pdf(q, "Rapport annuel 2025")
    assert not extract_text(q).startswith("[Texte reconnu")  # un PDF avec du texte ne passe pas par l'OCR


@needs
def test_blank_and_broken_images(tmp_path):
    p = tmp_path / "blanc.png"; Image.new("RGB", (800, 600), "white").save(p)
    with pytest.raises(ExtractionError, match="aucun texte"):
        extract_text(p)
    q = tmp_path / "casse.png"; q.write_bytes(b"\x89PNG pas une image")
    with pytest.raises(ExtractionError):
        extract_text(q)


def test_ocr_unavailable_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)
    p = tmp_path / "scan.png"; scan().save(p)
    with pytest.raises(ExtractionError, match="OCR non disponible"):
        extract_text(p)
    s = tmp_path / "scan.pdf"; scan().save(s, "PDF")
    with pytest.raises(ExtractionError, match="PDF scanné.*OCR non disponible"):
        extract_text(s)


@needs
def test_indexing_a_scanned_document_makes_it_searchable(client, db, tmp_path):
    from fakes import FakeEmbedder
    from app.cli import create_tenant
    from app.core.config import Settings, get_settings
    from app.services.ai.embeddings import get_embedder
    root = tmp_path / "docs"; root.mkdir(); scan().save(root / "procedure_scannee.pdf", "PDF")
    client.app.dependency_overrides[get_settings] = lambda: Settings(secret_key="k" * 40, fs_allowed_roots=[str(tmp_path)])
    client.app.dependency_overrides[get_embedder] = lambda: FakeEmbedder()
    create_tenant(db, "Acme", "a@acme.fr", "S3cret!pass")
    h = {"Authorization": "Bearer " + client.post("/api/v1/auth/login", json={"tenant": "Acme", "email": "a@acme.fr", "password": "S3cret!pass"}).json()["access_token"]}
    sid = client.post("/api/v1/data-sources", headers=h, json={"name": "Scans", "root": str(root)}).json()["id"]
    assert client.post(f"/api/v1/data-sources/{sid}/index", headers=h).json()["stats"]["indexed"] == 1
    hits = client.get("/api/v1/search", headers=h, params={"q": "graisser les axes"}).json()["hits"]
    assert hits and hits[0]["path"] == "procedure_scannee.pdf"
