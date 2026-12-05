"""Paper library, paper structure and page images (HTTP only; the queries are in papers/service.py).

Any signed-in user can read published papers; a student can also read a paper they have
an attempt on after it is unpublished. The answer scheme is never served here.
"""

from pathlib import Path as FilePath

from fastapi import APIRouter, Depends, Path
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, get_current_user
from app.papers import service
from app.papers.schemas import PaperDetail, PaperOut

router = APIRouter(tags=["papers"])

IMAGE_RESPONSE = {200: {"content": {"image/*": {}}, "description": "The page image."}}

# Page images come from our own volume, but SVG can carry script: never let one run as a page.
IMAGE_HEADERS = {
    "Cache-Control": "private, max-age=3600",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


def _image(path: FilePath) -> FileResponse:
    return FileResponse(path, headers=IMAGE_HEADERS)


@router.get("/papers", response_model=list[PaperOut])
def list_papers(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Published papers, newest first."""
    return service.list_papers(db)


@router.get("/papers/{paper_id}", response_model=PaperDetail)
def get_paper(paper_id: int, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Questions and sub-questions of a paper (no scheme). 404 if not published, unless the
    student has an attempt on it."""
    return service.get_paper(db, user, paper_id)


@router.get("/papers/{paper_id}/pages/{page_no}", response_class=FileResponse, responses=IMAGE_RESPONSE)
def get_paper_page(paper_id: int, page_no: int = Path(ge=1),
                   user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """Page `page_no` (1-based) of the paper's question PDF, as an image."""
    return _image(service.question_page_file(db, user, paper_id, page_no))


@router.get("/textbook/{form}/pages/{printed_page}", response_class=FileResponse, responses=IMAGE_RESPONSE)
def get_textbook_page(form: int = Path(ge=4, le=5), printed_page: int = Path(ge=1),
                      user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    """A textbook page by its printed page number."""
    return _image(service.textbook_page_file(db, form, printed_page))
