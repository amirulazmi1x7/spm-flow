"""Section A page map, question-by-question extraction runs, blank marks in drafts

docs/plans/section-a-extraction.md:
- papers.page_map (JSON) and the status "needs_pages";
- sub_questions.marks may be blank in a draft (publishing requires it);
- extraction_runs: one row per paper, kind and question (was per page), with
  the pages sent, status "not_found" and updated_at. The old per-page table
  held no data worth keeping, so it is dropped and recreated.

Revision ID: 5a1e0c3b9d21
Revises: fcb9ce520911
Create Date: 2026-12-02 10:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5a1e0c3b9d21"
down_revision: Union[str, Sequence[str], None] = "fcb9ce520911"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD_PAPER_STATUSES = ("extracting", "needs_check", "published", "unpublished", "failed")
NEW_PAPER_STATUSES = ("needs_pages",) + OLD_PAPER_STATUSES


def paper_status(values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name="paper_status", native_enum=False, create_constraint=True,
                   length=max(len(v) for v in values))


def extraction_runs(per_question: bool) -> None:
    statuses = ("done", "not_found", "failed") if per_question else ("done", "failed")
    where = "question_number" if per_question else "page_no"
    columns = [
        sa.Column("paper_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.Enum("question", "scheme", name="extraction_page_kind", native_enum=False,
                                  create_constraint=True), nullable=False),
        sa.Column(where, sa.SmallInteger(), nullable=False),
    ]
    if per_question:
        columns.append(sa.Column("pages", sa.JSON(), nullable=False))
    columns += [
        sa.Column("status", sa.Enum(*statuses, name="extraction_status", native_enum=False,
                                    create_constraint=True, length=max(len(s) for s in statuses)),
                  nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("model", sa.String(length=100), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
    ]
    if per_question:
        columns.append(sa.Column("updated_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"),
                                 nullable=False))
    columns += [
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("(CURRENT_TIMESTAMP)"), nullable=False),
    ]
    op.create_table(
        "extraction_runs", *columns,
        sa.ForeignKeyConstraint(["paper_id"], ["papers.id"], name=op.f("fk_extraction_runs_paper_id_papers"),
                                ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_extraction_runs")),
        sa.UniqueConstraint("paper_id", "kind", where, name=op.f("uq_extraction_runs_paper_id")),
    )


def drop_status_check_on_mysql() -> None:
    """MySQL keeps the old CHECK when the type changes, so it is dropped first (SQLite rebuilds the table)."""
    if op.get_bind().dialect.name == "mysql":
        op.drop_constraint(op.f("ck_papers_paper_status"), "papers", type_="check")


def upgrade() -> None:
    drop_status_check_on_mysql()
    with op.batch_alter_table("papers") as batch:
        batch.add_column(sa.Column("page_map", sa.JSON(), nullable=True))
        batch.alter_column("status", existing_type=paper_status(OLD_PAPER_STATUSES),
                           type_=paper_status(NEW_PAPER_STATUSES), existing_nullable=False)
    with op.batch_alter_table("sub_questions") as batch:
        batch.alter_column("marks", existing_type=sa.SmallInteger(), nullable=True)
    op.drop_table("extraction_runs")
    extraction_runs(per_question=True)


def downgrade() -> None:
    op.drop_table("extraction_runs")
    extraction_runs(per_question=False)
    with op.batch_alter_table("sub_questions") as batch:
        batch.alter_column("marks", existing_type=sa.SmallInteger(), nullable=False)
    drop_status_check_on_mysql()
    with op.batch_alter_table("papers") as batch:
        batch.alter_column("status", existing_type=paper_status(NEW_PAPER_STATUSES),
                           type_=paper_status(OLD_PAPER_STATUSES), existing_nullable=False)
        batch.drop_column("page_map")
