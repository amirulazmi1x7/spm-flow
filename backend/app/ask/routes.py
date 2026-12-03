"""Help on a sub-question. STUB: fixture data (real version: Hazim, Dec 5)."""

from fastapi import APIRouter, Depends

from app.ask.schemas import AskRequest, AskResponse, StudyPages
from app.core.deps import CurrentUser, require_role
from app.stubs import fixture

router = APIRouter(tags=["ask"])
student = require_role("student")


@router.post("/sub-questions/{sub_question_id}/ask", response_model=AskResponse)
def ask_about_question(sub_question_id: int, body: AskRequest, user: CurrentUser = Depends(student)):
    """Answer from the textbook only. 429 `rate_limited` or `daily_limit_reached` when over a limit."""
    return fixture("ask")


@router.get("/sub-questions/{sub_question_id}/study-pages", response_model=StudyPages)
def get_study_pages(sub_question_id: int, user: CurrentUser = Depends(student)):
    return fixture("study_pages", sub_question_id=sub_question_id)
