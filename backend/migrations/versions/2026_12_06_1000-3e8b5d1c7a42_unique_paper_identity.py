"""Unique paper identity: papers (source, year, paper_code, section)

docs/plans/admin-ingestion.md ("Upload"): a second upload of the same paper, including a
double-clicked one, is refused (409) instead of creating a copy. `load_content` already treats
this tuple as a paper's identity, so existing databases hold no duplicates.

Revision ID: 3e8b5d1c7a42
Revises: 7c4d2e9f1a35
Create Date: 2026-12-06 10:00:00
"""
from typing import Sequence, Union

from alembic import op

revision: str = "3e8b5d1c7a42"
down_revision: Union[str, Sequence[str], None] = "7c4d2e9f1a35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = ["source", "year", "paper_code", "section"]


def upgrade() -> None:
    with op.batch_alter_table("papers") as batch:
        batch.drop_index(batch.f("ix_papers_source"))
        batch.create_index(batch.f("ix_papers_source"), COLUMNS, unique=True)


def downgrade() -> None:
    with op.batch_alter_table("papers") as batch:
        batch.drop_index(batch.f("ix_papers_source"))
        batch.create_index(batch.f("ix_papers_source"), COLUMNS, unique=False)
