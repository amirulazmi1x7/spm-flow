"""Paper library and paper structure, as students see them (never the answer scheme)."""

from typing import Literal

from app.core.schemas import ApiModel, TopicOut


class PaperOut(ApiModel):
    id: int
    source: str  # e.g. "Selangor"
    year: int
    paper_code: str  # e.g. "4551/2"
    section: str  # "A"
    total_marks: int | None
    question_count: int
    question_page_count: int  # pages in the question PDF: GET /papers/{id}/pages/1..n


class SubQuestionOut(ApiModel):
    id: int
    ref: str  # stable public ID, e.g. "sel25-2a-iii"
    label: str  # "a(iii)"
    position: int
    prompt: str
    marks: int
    task: str  # command word: name, state, explain, compare, …
    answer_type: Literal["text", "drawing", "table", "graph", "calculation"]
    markable: bool  # only "text" answers are marked; the others are shown but not marked
    topic: TopicOut | None


class QuestionOut(ApiModel):
    id: int
    number: int
    stem: str
    question_pages: list[int]  # pages of the question PDF this question is on
    sub_questions: list[SubQuestionOut]


class PaperDetail(PaperOut):
    questions: list[QuestionOut]
