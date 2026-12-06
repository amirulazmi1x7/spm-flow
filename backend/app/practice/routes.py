"""Attempts, answers, marking and results (HTTP only; the logic is in practice/service.py).

Real: attempts, autosave, Mark, Mark all written, status and results; marking runs in the
worker (marking/service.py, docs/plans/real-marking.md). The scheme-point reveal and the
explanation read prepared content only (docs/plans/feedback-and-cache.md). Another student's
record → 404.
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.practice import service
from app.practice.schemas import (
    AnswerOut,
    AnswerResult,
    AttemptDetail,
    AttemptOut,
    AttemptStatus,
    MarkQueued,
    MarkWrittenResponse,
    PointExplanation,
    SaveAnswerRequest,
    SchemePointReveal,
    StartAttemptRequest,
)

router = APIRouter(tags=["practice"])
student = require_role("student")


@router.post("/attempts", status_code=status.HTTP_201_CREATED, response_model=AttemptDetail)
def start_attempt(body: StartAttemptRequest, user: CurrentUser = Depends(student),
                  db: Session = Depends(get_db)):
    """Continue the active attempt on a paper, or start one; `start_fresh` closes the active one first."""
    return service.start_attempt(db, user.id, body.paper_id, start_fresh=body.start_fresh)


@router.get("/attempts", response_model=list[AttemptOut])
def list_attempts(user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """My attempts, newest first (for the library's "Continue" and "Review" cards)."""
    return service.list_attempts(db, user.id)


@router.get("/attempts/{attempt_id}", response_model=AttemptDetail)
def get_attempt(attempt_id: int, user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    return service.get_attempt(db, user.id, attempt_id)


@router.put("/attempts/{attempt_id}/answers/{sub_question_id}", response_model=AnswerOut)
def save_answer(attempt_id: int, sub_question_id: int, body: SaveAnswerRequest,
                user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """Autosave. Updates the draft; after marking, creates version n + 1. 409 while it is being marked."""
    return service.save_answer(db, user.id, attempt_id, sub_question_id, body.body)


@router.post("/attempts/{attempt_id}/sub-questions/{sub_question_id}/mark",
             status_code=status.HTTP_202_ACCEPTED, response_model=MarkQueued)
def request_marking(attempt_id: int, sub_question_id: int, user: CurrentUser = Depends(student),
                    db: Session = Depends(get_db)):
    """Queue marking for the latest version. 429 `daily_limit_reached` when the student's limit is used up."""
    # Repeated while queued or marking: the same job. 422 empty_answer / not_markable;
    # 409 already_marked / attempt_closed; 429 daily_limit_reached (allowance or site ceiling).
    return service.request_marking(db, user.id, attempt_id, sub_question_id)


@router.post("/attempts/{attempt_id}/mark-written", status_code=status.HTTP_202_ACCEPTED,
             response_model=MarkWrittenResponse)
def mark_written(attempt_id: int, user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """Queue marking for every answered, unmarked text sub-question (one job each)."""
    # Skips blank, non-text, marked and already queued answers; returns only the jobs it created.
    # Stops at the daily allowance or site ceiling; 429 daily_limit_reached if it could queue none.
    return service.mark_written(db, user.id, attempt_id)


@router.get("/attempts/{attempt_id}/status", response_model=AttemptStatus)
def get_attempt_status(attempt_id: int, user: CurrentUser = Depends(student),
                       db: Session = Depends(get_db)):
    return service.attempt_status(db, user.id, attempt_id)


@router.get("/answers/{answer_id}/result", response_model=AnswerResult)
def get_answer_result(answer_id: int, user: CurrentUser = Depends(require_role("student", "teacher")),
                      db: Session = Depends(get_db)):
    """Verdicts per scheme point. Students: their own answers. Teachers: answers under review."""
    return service.answer_result(db, user.id, user.role, answer_id)


@router.get("/verdicts/{verdict_id}/scheme-point", response_model=SchemePointReveal)
def reveal_scheme_point(verdict_id: int, user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """The full scheme point, after the student has seen the hint."""
    return service.reveal_scheme_point(db, user.id, verdict_id)


@router.get("/verdicts/{verdict_id}/explanation", response_model=PointExplanation)
def get_point_explanation(verdict_id: int, user: CurrentUser = Depends(student),
                          db: Session = Depends(get_db)):
    """The prepared explanation and textbook passages for a point (no model call)."""
    return service.point_explanation(db, user.id, verdict_id)
