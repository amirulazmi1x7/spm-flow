"""Teacher reviews: students ask for a review of one point; approved teachers keep or award it."""

from typing import Literal

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.reviews import service
from app.reviews.schemas import (
    AcceptedWordingOut,
    CreateReviewRequest,
    DecisionRequest,
    ReviewDetail,
    ReviewQueueItem,
    ReviewRequestOut,
    WordingDecisionRequest,
    WordingStatus,
)

router = APIRouter(tags=["reviews"])
student = require_role("student")
teacher = require_role("teacher")  # approved teachers only (require_role checks)
admin = require_role("admin")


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


@router.get("/teacher/review-requests", response_model=list[ReviewQueueItem])
def list_review_queue(status: Literal["waiting", "kept", "awarded"] | None = None,
                      user: CurrentUser = Depends(teacher),
                      db: Session = Depends(get_db)) -> list[ReviewQueueItem]:
    """The review queue. Waiting requests oldest first; decided ones newest first."""
    return service.queue(db, status)


@router.get("/teacher/review-requests/{request_id}", response_model=ReviewDetail)
def get_review_request(request_id: int, user: CurrentUser = Depends(teacher),
                       db: Session = Depends(get_db)) -> ReviewDetail:
    """Everything needed to decide one request: question, answer, every point's AI verdict, passages."""
    return service.detail(db, request_id)


@router.post("/teacher/review-requests/{request_id}/decision", response_model=ReviewDetail)
def decide_review_request(request_id: int, body: DecisionRequest, user: CurrentUser = Depends(teacher),
                          db: Session = Depends(get_db)) -> ReviewDetail:
    """Keep or award the point, with a comment. Award recounts the answer's marks; the AI verdict is kept.
    409 `already_decided` if the request is not waiting."""
    return service.decide(db, user, request_id, body)


# --- admin: accepted wordings ------------------------------------------------------


@router.get("/admin/accepted-wordings", response_model=list[AcceptedWordingOut], tags=["admin"])
def list_accepted_wordings(status: WordingStatus = "pending", user: CurrentUser = Depends(admin),
                           db: Session = Depends(get_db)) -> list[AcceptedWordingOut]:
    """Wordings teachers suggested, with their scheme point. Pending ones (the default) oldest first;
    approved or rejected ones newest first. `wording` is the exact text: show it as plain text."""
    return service.list_wordings(db, status)


@router.post("/admin/accepted-wordings/{wording_id}/decision", response_model=AcceptedWordingOut,
             tags=["admin"])
def decide_accepted_wording(wording_id: int, body: WordingDecisionRequest, user: CurrentUser = Depends(admin),
                            db: Session = Depends(get_db)) -> AcceptedWordingOut:
    """Approve or reject a pending wording. Only approved wordings are used in marking.
    409 `already_decided` if it is not pending."""
    return service.decide_wording(db, user, wording_id, body)
