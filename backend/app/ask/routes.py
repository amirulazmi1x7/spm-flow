"""Help on a sub-question: "Study this topic first" and "Ask about this question". Ask is a STUB."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ask import service
from app.ask.schemas import AskRequest, AskResponse, StudyPages
from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.stubs import fixture

router = APIRouter(tags=["ask"])
student = require_role("student")


@router.post("/sub-questions/{sub_question_id}/ask", response_model=AskResponse)
def ask_about_question(sub_question_id: int, body: AskRequest, user: CurrentUser = Depends(student)):
    """Answer from the textbook only. 429 `rate_limited` or `daily_limit_reached` when over a limit."""
    return fixture("ask")


@router.get("/sub-questions/{sub_question_id}/study-pages", response_model=StudyPages)
def get_study_pages(sub_question_id: int, user: CurrentUser = Depends(student),
                    db: Session = Depends(get_db)) -> StudyPages:
    """Textbook pages to read before answering, best first. 404 if the paper isn't published."""
    return service.study_pages(db, sub_question_id)
