"""Student side of teacher reviews. STUB: fixture data (real version: Hazim, Dec 3)."""

from fastapi import APIRouter, Depends, status

from app.core.deps import CurrentUser, require_role
from app.reviews.schemas import CreateReviewRequest, ReviewRequestOut
from app.stubs import fixture

router = APIRouter(tags=["reviews"])
student = require_role("student")


@router.post("/verdicts/{verdict_id}/review-requests", status_code=status.HTTP_201_CREATED,
             response_model=ReviewRequestOut)
def request_review(verdict_id: int, body: CreateReviewRequest, user: CurrentUser = Depends(student)):
    """Ask a teacher to review one point. 409 `already_requested` if this point already has a request."""
    first = fixture("my_review_requests")[0]
    return first | {"verdict_id": verdict_id, "reason": body.reason, "status": "waiting",
                    "teacher_comment": None, "decided_at": None}


@router.get("/me/review-requests", response_model=list[ReviewRequestOut])
def list_my_review_requests(user: CurrentUser = Depends(student)):
    """My review requests and their decisions, newest first."""
    return fixture("my_review_requests")
