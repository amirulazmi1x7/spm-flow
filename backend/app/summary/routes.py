"""Practice summary. STUB: fixture data (real version: Amirul, Dec 4)."""

from fastapi import APIRouter, Depends

from app.core.deps import CurrentUser, require_role
from app.stubs import fixture
from app.summary.schemas import PracticeSummary

router = APIRouter(tags=["summary"])
student = require_role("student")


@router.get("/attempts/{attempt_id}/summary", response_model=PracticeSummary)
def get_attempt_summary(attempt_id: int, user: CurrentUser = Depends(student)):
    return fixture("summary", scope="attempt", attempt_id=attempt_id)


@router.get("/me/summary", response_model=PracticeSummary)
def get_my_summary(user: CurrentUser = Depends(student)):
    """Topic results across all my attempts."""
    return fixture("summary", scope="all", attempt_id=None)
