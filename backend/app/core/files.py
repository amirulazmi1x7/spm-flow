"""Where files live on the data volume (`FILES_DIR`, `/data` in docker-compose).

The database stores paths relative to `FILES_DIR` (e.g.
`paper_pages.image_path`), so the volume can move without a migration.
Readers turn a stored path into a real one with `resolve`, which refuses
anything outside the volume.

Layout:

    papers/{paper_id}/question.pdf, scheme.pdf          uploaded PDFs (generated names only)
    papers/{paper_id}/previews/{kind}-{page_no:03d}.png 50 dpi previews of an upload (page picker)
    papers/{paper_id}/pages/{kind}-{page_no:03d}.png    150 dpi pages, the ones extraction reads
                                                        (built-in papers: .webp/.png from the pack)
    papers/.incoming/{uuid}/                            an upload being checked; deleted afterwards
    textbook/form{form}/{printed_page:03d}.webp         textbook pages, by printed page number
    content/                                            the content pack, for `load_content`
"""

from pathlib import Path
from typing import Literal

from app.core.config import get_settings
from app.core.errors import NotFound

PAGE_IMAGE_SUFFIX = ".webp"


def files_root() -> Path:
    return get_settings().files_dir.resolve()


def resolve(relative_path: str) -> Path:
    """The absolute path of a stored relative path; 404 if it leaves the volume or is missing."""
    root = files_root()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise NotFound("File not found.")
    return path


def paper_pdf_path(paper_id: int, kind: Literal["question", "scheme"]) -> str:
    return f"papers/{paper_id}/{kind}.pdf"


def paper_page_path(paper_id: int, kind: Literal["question", "scheme"], page_no: int) -> str:
    return f"papers/{paper_id}/pages/{kind}-{page_no:03d}{PAGE_IMAGE_SUFFIX}"


def paper_dir(paper_id: int) -> str:
    return f"papers/{paper_id}"


def paper_full_page_path(paper_id: int, kind: str, page_no: int) -> str:
    """The 150 dpi PNG extraction sends to the model (docs/plans/admin-ingestion.md)."""
    return f"papers/{paper_id}/pages/{kind}-{page_no:03d}.png"


def paper_preview_path(paper_id: int, kind: str, page_no: int) -> str:
    """The low-resolution preview rendered at upload, for the page picker."""
    return f"papers/{paper_id}/previews/{kind}-{page_no:03d}.png"


INCOMING_DIR = "papers/.incoming"  # uploads being checked, one random folder each


def textbook_page_path(form: int, printed_page: int) -> str:
    return f"textbook/form{form}/{printed_page:03d}{PAGE_IMAGE_SUFFIX}"
