"""Paper library, paper structure and page images. STUB: fixture data (real version: Amirul, Dec 2).

Page images: the real routes look up `paper_pages.image_path` /
`textbook_pages.image_path` and serve `core.files.resolve(path)` with a
FileResponse. The stubs return a placeholder SVG for any page.
"""

from fastapi import APIRouter, Depends, Path, Response

from app.core.deps import CurrentUser, get_current_user
from app.papers.schemas import PaperDetail, PaperOut
from app.stubs import fixture, placeholder_page_svg

router = APIRouter(tags=["papers"])

IMAGE_RESPONSE = {200: {"content": {"image/*": {}}, "description": "The page image."}}


@router.get("/papers", response_model=list[PaperOut])
def list_papers(user: CurrentUser = Depends(get_current_user)):
    """Published papers, newest first."""
    return fixture("papers")


@router.get("/papers/{paper_id}", response_model=PaperDetail)
def get_paper(paper_id: int, user: CurrentUser = Depends(get_current_user)):
    """Questions and sub-questions of a published paper (no scheme). 404 if not published."""
    return fixture("paper_detail", id=paper_id)


@router.get("/papers/{paper_id}/pages/{page_no}", response_class=Response, responses=IMAGE_RESPONSE)
def get_paper_page(paper_id: int, page_no: int = Path(ge=1),
                   user: CurrentUser = Depends(get_current_user)) -> Response:
    """Page `page_no` (1-based) of the paper's question PDF, as an image."""
    svg = placeholder_page_svg(f"Question paper {paper_id}", f"page {page_no}")
    return Response(svg, media_type="image/svg+xml")


@router.get("/textbook/{form}/pages/{printed_page}", response_class=Response, responses=IMAGE_RESPONSE)
def get_textbook_page(form: int = Path(ge=4, le=5), printed_page: int = Path(ge=1),
                      user: CurrentUser = Depends(get_current_user)) -> Response:
    """A textbook page by its printed page number."""
    svg = placeholder_page_svg(f"Biology Form {form}", f"p. {printed_page}")
    return Response(svg, media_type="image/svg+xml")
