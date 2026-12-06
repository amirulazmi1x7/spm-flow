"""Model spend from the usage log (`llm_calls`), for the site-wide daily ceiling.

docs/plans/marking-limits.md. Every gateway call is logged with its cost, whatever its purpose, so
this sum covers marking, Ask, explanations and extraction alike.
"""

from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LlmCall
from app.models.base import utcnow

DAY = timedelta(hours=24)


def cost_since(db: Session, since: datetime) -> Decimal:
    """Total `cost_usd` of the model calls logged since `since`."""
    return Decimal(db.scalar(select(func.coalesce(func.sum(LlmCall.cost_usd), 0))
                             .where(LlmCall.created_at >= since)) or 0)


def site_spend_reached(db: Session, ceiling: Decimal) -> bool:
    """True when the last 24 hours of model calls cost at least `ceiling`."""
    return cost_since(db, utcnow() - DAY) >= ceiling
