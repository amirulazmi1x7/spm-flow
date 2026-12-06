"""Ask-box limits (design-notes §19, spec "Cost").

Counted from database rows (`ask_messages`, `llm_calls`), so they hold across processes.
"Day" is the last 24 hours. The site-wide spending ceiling is shared with marking:
`get_settings().site_daily_cost_usd`, checked with `app.llm.usage.site_spend_reached`.
"""

from datetime import timedelta

PER_STUDENT_BURST = 5  # model-backed asks per student per BURST_WINDOW → 429 rate_limited
BURST_WINDOW = timedelta(minutes=10)
PER_STUDENT_DAILY = 30  # model-backed asks per student per day → 429 daily_limit_reached
DAY = timedelta(hours=24)
