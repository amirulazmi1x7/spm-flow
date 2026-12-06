"""ingestion/pdf.py: checks and rendering with the real poppler tools on tiny synthetic PDFs.

Skipped where poppler isn't installed (CI's python image); the API tests fake this module.
"""

import shutil
import time
from pathlib import Path

import pytest

from app.ingestion import pdf

poppler = pytest.mark.skipif(shutil.which("pdfinfo") is None or shutil.which("pdftoppm") is None,
                             reason="needs poppler (pdfinfo, pdftoppm)")


def synthetic_pdf(pages: int, *, label: str = "Page") -> bytes:
    """A valid PDF with `pages` A4 pages, each showing "<label> n" (no real paper content)."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               "<< /Type /Pages /Kids [" + " ".join(f"{4 + 2 * i} 0 R" for i in range(pages))
               + f"] /Count {pages} >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i in range(pages):
        text = f"BT /F1 24 Tf 72 700 Td ({label} {i + 1}) Tj ET".encode()
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>")
        objects.append(f"<< /Length {len(text)} >>\nstream\n{text.decode()}\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


@poppler
def test_probe_counts_pages_and_previews_render_every_page(tmp_path):
    question = write(tmp_path, "q.pdf", synthetic_pdf(3))
    scheme = write(tmp_path, "s.pdf", synthetic_pdf(2))
    deadline = pdf.Deadline(30)
    assert pdf.probe(question, deadline) == 3
    out = tmp_path / "previews"
    pdf.render_previews([(question, out, "question", 3), (scheme, out, "scheme", 2)], deadline)
    assert sorted(p.name for p in out.iterdir()) == ["question-001.png", "question-002.png",
                                                     "question-003.png", "scheme-001.png", "scheme-002.png"]


@poppler
def test_an_unreadable_pdf_is_refused(tmp_path):
    broken = write(tmp_path, "b.pdf", b"%PDF-1.4\nthis is not really a pdf\n")
    with pytest.raises(pdf.PdfProblem) as problem:
        pdf.probe(broken, pdf.Deadline(30))
    assert problem.value.code == "pdf_unreadable"


@poppler
def test_too_many_pages_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf, "MAX_PAGES", 2)
    with pytest.raises(pdf.PdfProblem) as problem:
        pdf.probe(write(tmp_path, "q.pdf", synthetic_pdf(3)), pdf.Deadline(30))
    assert problem.value.code == "too_many_pages"


@poppler
def test_one_budget_covers_the_whole_operation(tmp_path):
    question = write(tmp_path, "q.pdf", synthetic_pdf(2))
    deadline = pdf.Deadline(0.05)
    time.sleep(0.1)  # the budget is spent before rendering starts: nothing is attempted
    with pytest.raises(pdf.PdfProblem) as problem:
        pdf.render_previews([(question, tmp_path / "out", "question", 2)], deadline)
    assert problem.value.code == "too_slow"


@poppler
def test_a_full_page_replaces_its_target_atomically_and_leaves_no_temporary_file(tmp_path):
    source = write(tmp_path, "q.pdf", synthetic_pdf(3))
    target = tmp_path / "pages" / "question-002.png"
    target.parent.mkdir()
    target.write_bytes(b"old")
    pdf.render_page(source, 2, target, timeout=30)
    assert target.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert [p.name for p in target.parent.iterdir()] == ["question-002.png"]


@poppler
def test_a_failed_render_keeps_the_previous_image(tmp_path):
    source = write(tmp_path, "q.pdf", synthetic_pdf(1))
    target = tmp_path / "question-005.png"
    target.write_bytes(b"old")
    with pytest.raises(pdf.PdfProblem):
        pdf.render_page(source, 5, target, timeout=30)  # no page 5
    assert target.read_bytes() == b"old"
    assert [p.name for p in tmp_path.iterdir() if p.suffix == ".png"] == ["question-005.png"]


def test_a_pdf_that_needs_a_password_is_named_as_such(tmp_path, monkeypatch):
    """pdfinfo's answer for a PDF with an open password (no poppler needed)."""
    import subprocess

    monkeypatch.setattr(pdf, "_run", lambda command, timeout: subprocess.CompletedProcess(
        command, 1, b"", b"Command Line Error: Incorrect password\n"))
    with pytest.raises(pdf.PdfProblem) as problem:
        pdf.probe(tmp_path / "locked.pdf", pdf.Deadline(30))
    assert problem.value.code == "pdf_password_protected"
