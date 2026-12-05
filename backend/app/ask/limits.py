"""Ask-box limits (design-notes §19, spec "Cost").

Counted from database rows (`ask_messages`, `llm_calls`), so they hold across processes.
"Day" is the last 24 hours. Kept here rather than in `core/config.py` (owned by the platform);
move them to settings if they need changing per environment.
"""

from datetime import timedelta
from decimal import Decimal

PER_STUDENT_BURST = 5  # model-backed asks per student per BURST_WINDOW → 429 rate_limited
BURST_WINDOW = timedelta(minutes=10)
PER_STUDENT_DAILY = 30  # model-backed asks per student per day → 429 daily_limit_reached
SITE_DAILY_COST_USD = Decimal("2.00")  # all model calls on the site (any purpose) per day
DAY = timedelta(hours=24)
