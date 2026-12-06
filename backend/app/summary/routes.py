"""Practice summary: scheme points by chapter, first try vs. after feedback (summary/service.py).

Spec: docs/plans/practice-summary.md.
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.summary import service
from app.summary.schemas import PracticeSummary

router = APIRouter(tags=["summary"])
student = require_role("student")


@router.get("/attempts/{attempt_id}/summary", response_model=PracticeSummary)
def get_attempt_summary(attempt_id: int, user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """One attempt's summary. 404 if the attempt isn't the student's."""
    return service.attempt_summary(db, user.id, attempt_id)


@router.get("/me/summary", response_model=PracticeSummary)
def get_my_summary(user: CurrentUser = Depends(student), db: Session = Depends(get_db)):
    """Chapter results across all my attempts."""
    return service.my_summary(db, user.id)
