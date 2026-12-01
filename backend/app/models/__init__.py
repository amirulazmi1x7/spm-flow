"""All 20 tables. Importing this package registers every table on `Base.metadata`.

Only the migrations owner changes these files; each change ships with an
Alembic migration in `backend/migrations/versions/`. Features query these
models from their own `repository.py`.
"""

from app.models.accounts import User, UserSession
from app.models.base import Base
from app.models.content import (
    ExtractionRun,
    Paper,
    PaperPage,
    Question,
    SchemePoint,
    SubQuestion,
    Topic,
)
from app.models.ops import AskMessage, Job, LlmCall
from app.models.practice import Answer, Attempt, PointVerdict
from app.models.reviews import AcceptedWording, ReviewRequest
from app.models.textbook import SchemePointPage, TextbookChunk, TextbookPage

__all__ = [
    "AcceptedWording", "Answer", "AskMessage", "Attempt", "Base", "ExtractionRun", "Job",
    "LlmCall", "Paper", "PaperPage", "PointVerdict", "Question", "ReviewRequest", "SchemePoint",
    "SchemePointPage", "SubQuestion", "TextbookChunk", "TextbookPage", "Topic", "User", "UserSession",
]
