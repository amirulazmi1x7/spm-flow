"""Teacher reviews: students ask for a review of one point. (Teacher routes: next commit.)"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.reviews import service
from app.reviews.schemas import CreateReviewRequest, ReviewRequestOut

router = APIRouter(tags=["reviews"])
student = require_role("student")


@router.post("/verdicts/{verdict_id}/review-requests", status_code=status.HTTP_201_CREATED,
             response_model=ReviewRequestOut)
def request_review(verdict_id: int, body: CreateReviewRequest, user: CurrentUser = Depends(student),
                   db: Session = Depends(get_db)) -> ReviewRequestOut:
    """Ask a teacher to review one point. 409 `already_requested` if this point already has a request,
    409 `already_awarded` if the point was already given."""
    return service.create_request(db, user, verdict_id, body.reason)


@router.get("/me/review-requests", response_model=list[ReviewRequestOut])
def list_my_review_requests(user: CurrentUser = Depends(student),
                            db: Session = Depends(get_db)) -> list[ReviewRequestOut]:
    """My review requests and their decisions, newest first."""
    return service.my_requests(db, user)
