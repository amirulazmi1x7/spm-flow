"""Marking cache: answers.marking_key

docs/plans/feedback-and-cache.md ("Marking cache"): the SHA-256 key of the inputs an answer
version was marked with, set together with its verdicts. A new answer with the same key reuses
those verdicts instead of calling the model. Nullable: drafts, failed and older answers have none.

Revision ID: 7c4d2e9f1a35
Revises: 5a1e0c3b9d21
Create Date: 2026-12-05 12:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "7c4d2e9f1a35"
down_revision: Union[str, Sequence[str], None] = "5a1e0c3b9d21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("answers") as batch:
        batch.add_column(sa.Column("marking_key", sa.String(length=64), nullable=True))
        batch.create_index(batch.f("ix_answers_marking_key"), ["marking_key"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("answers") as batch:
        batch.drop_index(batch.f("ix_answers_marking_key"))
        batch.drop_column("marking_key")
