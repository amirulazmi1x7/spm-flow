"""Help on a sub-question: "Study this topic first" and "Ask about this question"."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.ask import service
from app.ask.schemas import AskRequest, AskResponse, StudyPages
from app.core.db import get_db
from app.core.deps import CurrentUser, require_role
from app.llm.gateway import LlmGateway, get_llm_gateway
from app.retrieval.index import search_textbook

router = APIRouter(tags=["ask"])
student = require_role("student")


def get_search() -> service.Search:
    return search_textbook


def get_ask_gateway() -> LlmGateway:
    return get_llm_gateway()


@router.post("/sub-questions/{sub_question_id}/ask", response_model=AskResponse)
def ask_about_question(sub_question_id: int, body: AskRequest, user: CurrentUser = Depends(student),
                       db: Session = Depends(get_db), search: service.Search = Depends(get_search),
                       gateway: LlmGateway = Depends(get_ask_gateway)) -> AskResponse:
    """Answer from the textbook only, each sentence citing a passage whose quote was checked.

    `covered: false` with `message` and `pages` when the textbook doesn't cover it or the question
    is off-topic. 404 if the paper isn't published; 429 `rate_limited` or `daily_limit_reached`
    when over a limit; 503 `unavailable` when the model fails.
    """
    return service.ask(db, user.id, sub_question_id, body.question, search=search, gateway=gateway)


@router.get("/sub-questions/{sub_question_id}/study-pages", response_model=StudyPages)
def get_study_pages(sub_question_id: int, user: CurrentUser = Depends(student),
                    db: Session = Depends(get_db)) -> StudyPages:
    """Textbook pages to read before answering, best first. 404 if the paper isn't published."""
    return service.study_pages(db, sub_question_id)
