"""Practice summary: scheme points by chapter, first try vs. after feedback.

Spec: docs/plans/practice-summary.md. In short:
- An *answer group* is one sub-question in one attempt (all its `Answer` rows / versions).
  First try = its lowest marked version; latest = its highest marked version.
- Earned = the stored `answers.marks_awarded` (what Results shows, teacher awards included);
  total = `sub_questions.marks`.
- Each sub-question's chapter: its own topic, else a vote over its points' rank-1 textbook links.
- Issues, pages and wording come from first-try verdicts that were not counted. Wording comes
  only from `close` verdicts, never from misses (a missed point's wording stays hidden).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.schemas import TextbookPageRef, TopicOut
from app.models import Answer, SchemePoint
from app.practice import repository as practice_repo
from app.summary import repository as repo
from app.summary.schemas import IssueCount, PointCount, PracticeSummary, TopicResult, WordingToPractise

ENOUGH_PRACTICE_POINTS = 5
MAX_ISSUES = 3
MAX_PAGES = 3
MAX_WORDINGS = 5
WORDING_ISSUES = ("loose_wording", "missing_qualifier", "wrong_term", "misspelled_key_term")
DISCLAIMER = (
    "Marks follow the published answer scheme. Real SPM examiners can differ, and F + P marking here "
    "is slightly more lenient than SPM. Topic results are based on few questions: they suggest where "
    "to look, not a final judgement."
)

Chapter = tuple[int, int]  # (form, chapter)


def chapter_of(own: Chapter | None, points: Sequence[SchemePoint],
               links: dict[int, tuple[int, int, int]]) -> Chapter | None:
    """The sub-question's chapter: its own topic's, else the most common chapter among its points'
    rank-1 links (a tie goes to the chapter of the earliest point). None if neither exists."""
    if own is not None:
        return own
    votes: Counter[Chapter] = Counter()
    first_seen: dict[Chapter, int] = {}
    for point in sorted(points, key=lambda p: (p.position, p.id)):
        link = links.get(point.id)
        if link is None:
            continue
        chapter = (link[0], link[1])
        votes[chapter] += 1
        first_seen.setdefault(chapter, point.position)
    if not votes:
        return None
    return min(votes, key=lambda c: (-votes[c], first_seen[c]))


@dataclass
class _Group:
    """One answer group: a sub-question in one attempt."""

    first: Answer
    latest: Answer
    paper_id: int
    marks: int
    rewritten: bool


@dataclass
class _Topic:
    first_earned: int = 0
    first_total: int = 0
    latest_earned: int = 0
    latest_total: int = 0
    rewritten: bool = False
    papers: set[int] = field(default_factory=set)
    issues: Counter[str] = field(default_factory=Counter)
    pages: Counter[tuple[int, int]] = field(default_factory=Counter)


def _groups(rows: list[tuple[Answer, int]]) -> dict[tuple[int, int], list[tuple[Answer, int]]]:
    groups: dict[tuple[int, int], list[tuple[Answer, int]]] = {}
    for answer, paper_id in rows:
        groups.setdefault((answer.attempt_id, answer.sub_question_id), []).append((answer, paper_id))
    return groups


def build_summary(db: Session, rows: list[tuple[Answer, int]], *, scope: str,
                  attempt_id: int | None) -> PracticeSummary:
    subs = repo.sub_questions_with_topics(db, {a.sub_question_id for a, _ in rows})

    groups: list[_Group] = []
    for versions in _groups(rows).values():
        sub, _topic = subs[versions[0][0].sub_question_id]
        if sub.marks is None:  # only in an unpublished draft
            continue
        ordered = sorted(versions, key=lambda v: v[0].version)
        groups.append(_Group(first=ordered[0][0], latest=ordered[-1][0], paper_id=ordered[0][1],
                             marks=sub.marks, rewritten=len(ordered) > 1))

    sub_ids = {g.first.sub_question_id for g in groups}
    points = repo.points_by_sub(db, sub_ids)
    links = repo.rank1_links(db, {p.id for ps in points.values() for p in ps})
    chapters: dict[int, Chapter | None] = {}
    for sub_id in sub_ids:
        sub, topic = subs[sub_id]
        own = (topic.form, topic.chapter) if topic is not None else None
        chapters[sub_id] = chapter_of(own, points.get(sub_id, []), links)

    # First-try verdicts that weren't counted (not awarded by the AI or by a teacher).
    first_ids = {g.first.id for g in groups}
    missed = [(v, p) for v, p, review in repo.verdicts_for(db, first_ids)
              if not v.awarded and not (review is not None and review.status == "awarded")]
    missed_by_answer: dict[int, list] = {}
    for verdict, point in missed:
        missed_by_answer.setdefault(verdict.answer_id, []).append((verdict, point))

    topics: dict[Chapter, _Topic] = {}
    for g in groups:
        chapter = chapters[g.first.sub_question_id]
        if chapter is None:
            continue
        t = topics.setdefault(chapter, _Topic())
        t.first_earned += g.first.marks_awarded or 0
        t.first_total += g.marks
        t.latest_earned += g.latest.marks_awarded or 0
        t.latest_total += g.marks
        t.rewritten = t.rewritten or g.rewritten
        t.papers.add(g.paper_id)
        for verdict, point in missed_by_answer.get(g.first.id, []):
            if verdict.verdict in ("close", "miss") and verdict.issue != "none":
                t.issues[verdict.issue] += 1
            link = links.get(point.id)
            if link is not None:
                t.pages[(link[0], link[2])] += 1

    titles = repo.chapter_titles(db)
    results = []
    for (form, chapter) in sorted(topics):
        t = topics[(form, chapter)]
        title = titles.get((form, chapter), f"Chapter {chapter}")
        results.append(TopicResult(
            topic=TopicOut(form=form, chapter=chapter, chapter_title=title, section_code=str(chapter),
                           title=title),
            first_try=PointCount(earned=t.first_earned, total=t.first_total),
            after_feedback=PointCount(earned=t.latest_earned, total=t.latest_total) if t.rewritten else None,
            paper_count=len(t.papers),
            enough_practice=t.first_total >= ENOUGH_PRACTICE_POINTS,
            common_issues=[IssueCount(issue=i, count=n) for i, n in
                           sorted(t.issues.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_ISSUES]],
            pages_to_read=[TextbookPageRef(form=f, printed_page=pg) for (f, pg), _n in
                           sorted(t.pages.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1]))[:MAX_PAGES]],
        ))

    return PracticeSummary(scope=scope, attempt_id=attempt_id, topics=results,
                           wording_to_practise=_wordings(groups, missed_by_answer),
                           disclaimer=DISCLAIMER)


def _wordings(groups: list[_Group], missed_by_answer: dict[int, list]) -> list[WordingToPractise]:
    """Close verdicts only: what the student wrote and what the scheme expects. Never misses."""
    candidates = []
    for g in groups:
        for verdict, point in missed_by_answer.get(g.first.id, []):
            if verdict.verdict == "close" and verdict.quote and verdict.issue in WORDING_ISSUES:
                expects = verdict.intended_term if verdict.issue == "misspelled_key_term" else point.text
                if expects:
                    candidates.append((g.first.marked_at, verdict.id, verdict.quote, expects))
    candidates.sort(key=lambda c: (c[0] is not None, c[0], c[1]), reverse=True)
    seen: set[str] = set()
    out = []
    for _when, _vid, quote, expects in candidates:
        key = quote.strip().lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(WordingToPractise(you_wrote=quote, scheme_expects=expects))
        if len(out) == MAX_WORDINGS:
            break
    return out


def attempt_summary(db: Session, student_id: int, attempt_id: int) -> PracticeSummary:
    attempt = practice_repo.owned_attempt(db, attempt_id, student_id)  # 404 if not theirs
    return build_summary(db, repo.marked_rows(db, student_id, attempt.id), scope="attempt",
                         attempt_id=attempt.id)


def my_summary(db: Session, student_id: int) -> PracticeSummary:
    return build_summary(db, repo.marked_rows(db, student_id, None), scope="all", attempt_id=None)
