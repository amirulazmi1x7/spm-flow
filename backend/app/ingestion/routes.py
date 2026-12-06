"""Admin paper ingestion over HTTP (docs/plans/admin-ingestion.md); the work is in
`ingestion/uploads.py` and `ingestion/admin.py`.

Every route requires the admin role. Page images are served only here (for admins) and through
`papers/` once published; the uploaded PDFs themselves are never served.
"""

from fastapi import APIRouter, Depends, File, Form, Path, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.ingestion import admin as service
from app.ingestion import uploads
from app.ingestion.schemas import (
    AdminPaper,
    DraftPoint,
    DraftQuestionText,
    DraftSubQuestion,
    ExtractionReview,
    ExtractRequest,
    NewSchemePoint,
    PageMapOut,
    PageMapRow,
    QuestionPatch,
    SchemePointPatch,
    StartOut,
    SubQuestionPatch,
)
from app.papers.routes import IMAGE_HEADERS, IMAGE_RESPONSE

router = APIRouter(prefix="/admin", tags=["admin"])
admin = require_role("admin")
# The same URL shows a different image once a page is rendered at full size or the PDFs are
# replaced, and the admin checks the draft against these scans: never serve a cached copy.
ADMIN_IMAGE_HEADERS = {**IMAGE_HEADERS, "Cache-Control": "private, no-store"}


def _upload(file: UploadFile) -> uploads.Upload:
    return uploads.Upload(filename=file.filename, file=file.file)


@router.get("/papers", response_model=list[AdminPaper])
def list_admin_papers(user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Every paper with its status, page counts and latest extraction job, newest first."""
    return service.list_papers(db)


@router.post("/papers", response_model=AdminPaper, status_code=status.HTTP_201_CREATED,
             responses={409: {"description": "duplicate_paper or ref_prefix_clash"},
                        413: {"description": "pdf_too_large"}})
def upload_paper(source: str = Form(min_length=1, max_length=100), year: int = Form(ge=2000, le=2100),
                 paper_code: str = Form("4551/2", min_length=1, max_length=20),
                 total_marks: int = Form(60, ge=1, le=200),
                 question_pdf: UploadFile = File(), scheme_pdf: UploadFile = File(),
                 user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Upload one paper (question PDF + scheme PDF). Both are checked and previewed; the paper
    starts in `needs_pages` with no job. 422 codes: not_a_pdf, pdf_unreadable,
    pdf_password_protected, too_many_pages, upload_too_slow."""
    paper = uploads.upload_paper(db, user_id=user.id, source=source.strip(), year=year,
                                 paper_code=paper_code.strip(), total_marks=total_marks,
                                 question=_upload(question_pdf), scheme=_upload(scheme_pdf))
    return service.paper_out(db, paper)


@router.put("/papers/{paper_id}/files", response_model=AdminPaper,
            responses={409: {"description": "not_replaceable"}, 413: {"description": "pdf_too_large"}})
def replace_paper_files(paper_id: int, question_pdf: UploadFile = File(), scheme_pdf: UploadFile = File(),
                        user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Replace both PDFs of an upload nothing depends on yet (no saved results, draft, job or
    attempts; never published). The page map and pages start again; a failure keeps the original."""
    paper = uploads.replace_files(db, paper_id, question=_upload(question_pdf), scheme=_upload(scheme_pdf))
    return service.paper_out(db, paper)


@router.get("/papers/{paper_id}/pages/{kind}/{page_no}", response_class=FileResponse,
            responses={**IMAGE_RESPONSE, 503: {"description": "busy: try again"}})
def get_admin_paper_page(paper_id: int, kind: str = Path(pattern="^(question|scheme)$"),
                         page_no: int = Path(ge=1), size: str = Query("preview", pattern="^(preview|full)$"),
                         user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """A page of the question or scheme PDF. `preview`: the best image so far (low resolution
    until the page is extracted); `full`: the 150 dpi page, rendered now if needed."""
    return FileResponse(service.page_image(db, paper_id, kind, page_no, full=size == "full"),
                        headers=ADMIN_IMAGE_HEADERS)


@router.put("/papers/{paper_id}/page-map", response_model=PageMapOut,
            responses={409: {"description": "extraction_running or paper_frozen"}})
def save_page_map(paper_id: int, body: dict[str, PageMapRow], user: CurrentUser = Depends(admin),
                  db: Session = Depends(get_db)):
    """Save the Section A page map: rows "1"–"8", empty lists allowed while working."""
    return service.save_page_map(db, paper_id, {n: row.model_dump() for n, row in body.items()})


@router.post("/papers/{paper_id}/extract", response_model=StartOut, status_code=status.HTTP_202_ACCEPTED,
             responses={409: {"description": "extraction_running, paper_frozen, confirmation_required, "
                                             "ref_prefix_clash"},
                        429: {"description": "daily_limit_reached"}})
def start_extraction(paper_id: int, body: ExtractRequest, user: CurrentUser = Depends(admin),
                     db: Session = Depends(get_db)):
    """Start, resume or re-extract (`questions`). Saved results whose pages still match are reused.
    Poll `GET /admin/papers/{id}` for the job's progress."""
    return service.start_extraction(db, paper_id, questions=body.questions,
                                    confirm_replace=body.confirm_replace)


@router.get("/papers/{paper_id}", response_model=AdminPaper)
def get_admin_paper(paper_id: int, user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """One paper's status and latest job (for polling)."""
    return service.get_paper(db, paper_id)


@router.get("/papers/{paper_id}/extraction", response_model=ExtractionReview)
def get_extraction(paper_id: int, user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """The extraction check: page map, estimate, each question's run states, the draft with each
    point's printed wording, what blocks publishing and the review warnings."""
    return service.review(db, paper_id)


@router.patch("/questions/{question_id}", response_model=DraftQuestionText)
def correct_question(question_id: int, body: QuestionPatch, user: CurrentUser = Depends(admin),
                     db: Session = Depends(get_db)):
    """Correct a draft question's stem or diagram description."""
    return service.correct_question(db, question_id, body.model_dump(exclude_unset=True))


@router.patch("/sub-questions/{sub_question_id}", response_model=DraftSubQuestion)
def correct_sub_question(sub_question_id: int, body: SubQuestionPatch, user: CurrentUser = Depends(admin),
                         db: Session = Depends(get_db)):
    """Correct a draft sub-question (prompt, marks, task, answer type, scheme kind, rule, notes)."""
    return service.correct_sub_question(db, sub_question_id, body.model_dump(exclude_unset=True))


@router.delete("/sub-questions/{sub_question_id}", status_code=status.HTTP_204_NO_CONTENT,
               response_class=Response, responses={409: {"description": "in_use or not_editable"}})
def delete_sub_question(sub_question_id: int, user: CurrentUser = Depends(admin),
                        db: Session = Depends(get_db)):
    """Delete a sub-question the extraction invented, with its points (draft only)."""
    service.delete_sub_question(db, sub_question_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sub-questions/{sub_question_id}/scheme-points", response_model=DraftPoint,
             status_code=status.HTTP_201_CREATED, responses={409: {"description": "duplicate_code"}})
def add_scheme_point(sub_question_id: int, body: NewSchemePoint, user: CurrentUser = Depends(admin),
                     db: Session = Depends(get_db)):
    """Add a missing scheme point to a draft sub-question."""
    return service.add_point(db, sub_question_id, body.model_dump())


@router.patch("/scheme-points/{point_id}", response_model=DraftPoint)
def correct_scheme_point(point_id: int, body: SchemePointPatch, user: CurrentUser = Depends(admin),
                         db: Session = Depends(get_db)):
    """Correct a draft scheme point; renaming its code updates the pairs and notes that name it."""
    return service.correct_point(db, point_id, body.model_dump(exclude_unset=True))


@router.delete("/scheme-points/{point_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response,
               responses={409: {"description": "in_use or not_editable"}})
def delete_scheme_point(point_id: int, user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Delete a draft scheme point (refused while a pair or note names it)."""
    service.delete_point(db, point_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/papers/{paper_id}/publish", response_model=AdminPaper,
             responses={409: {"description": "not_ready"}})
def publish_paper(paper_id: int, user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Publish a checked paper (or an unpublished one again). 422 `publish_blocked` while anything
    in the extraction check's `problems` remains."""
    return service.publish(db, paper_id)


@router.post("/papers/{paper_id}/unpublish", response_model=AdminPaper,
             responses={409: {"description": "not_published"}})
def unpublish_paper(paper_id: int, user: CurrentUser = Depends(admin), db: Session = Depends(get_db)):
    """Hide a paper from the library. Students' answers, verdicts and reviews stay."""
    return service.unpublish(db, paper_id)
