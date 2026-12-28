"""Every number and name a guardrail rests on, in one place.

A change to METHOD_VERSION, the probability band or the prompt is a new method: bump METHOD_VERSION, and a
forecast keeps the version it was made under.
"""

from __future__ import annotations

# v4: ForecastBench questions about a central bank's own figure are given that figure (official.py), and an error
# inside a 200 answer is an error. v3: the model plans its searches, recent news is read, days left are counted.
METHOD_VERSION = "method-v4"
LEDGER_SCHEMA = "forecast-ledger/1"

# Probabilities are clipped to this band before they are written or posted. A forecast of 0 or 1 that
# turns out wrong costs the whole Brier score for that question, and a cheap model is not that sure.
PROBABILITY_MIN = 0.02
PROBABILITY_MAX = 0.98

# Per-run caps. A workflow input may lower them; nothing may raise them above the hard ceilings.
DEFAULT_MAX_QUESTIONS = 10
HARD_MAX_QUESTIONS = 600
DEFAULT_MAX_COST_USD = 0.25
HARD_MAX_COST_USD = 5.00
# Used when the model route does not report what a call cost. Deliberately high for a cheap model.
ASSUMED_COST_PER_CALL_USD = 0.01

# ForecastBench: "at least 95% of market questions and at least 95% of dataset questions".
FORECASTBENCH_MIN_COVERAGE = 0.95
FORECASTBENCH_MAX_SETS_PER_ROUND = 3

# The scorer says "too few resolved questions" below this many resolved, posted questions.
MIN_RESOLVED_TO_SCORE = 30
BOOTSTRAP_ITERATIONS = 2000
BOOTSTRAP_SEED = "forecasting-bot-score-v1"
BOOTSTRAP_LEVEL = 0.90
# The scorer gives no skill figure when more than this share of the forecasts that are due have no outcome.
# Outcomes are typed in by hand, and a score over only the outcomes someone chose to type in can flatter.
MAX_DUE_WITHOUT_OUTCOME = 0.10

# The fleet model route (model_client.FleetRouteModelClient). "draft" is the route's job for long text.
# The caller name is fixed: it is the name Control Center registers for this repository, and part of the URL.
FLEET_CALLER = "forecasting-bot"
FLEET_JOB = "draft"
FLEET_LABEL = "forecast"
# The model's private thinking counts towards this. On the first live run (2026-12-27) one reply used 1,444 of
# the 1,500 then allowed, so there was almost no room left for the answer line.
FLEET_MAX_TOKENS = 3000

# Names only. Values live in GitHub and are never printed, logged or written.
SECRET_METACULUS_TOKEN = "METACULUS_TOKEN"
SECRET_FLEET_MODEL_TOKEN = "FLEET_MODEL_TOKEN"
VAR_CONTROL_CENTER_URL = "CONTROL_CENTER_URL"
VAR_FLEET_MODEL = "FORECAST_BOT_FLEET_MODEL"
VAR_FLEET_ROUTE_CONFIRMED = "FLEET_ROUTE_SHAPE_CONFIRMED"
# The repository variable only Krish sets. Absent by default. A real submission needs it AND dry_run false.
VAR_ALLOW_SUBMISSION = "ALLOW_REAL_SUBMISSION"
ALLOW_SUBMISSION_VALUE = "yes"
# A second repository variable, apart from the one above. Any run on the fleet route spends money, a dry run
# too, so the fleet route is refused unless this holds exactly this value. Absent by default.
VAR_ALLOW_PAID_MODEL_CALLS = "ALLOW_PAID_MODEL_CALLS"
ALLOW_PAID_MODEL_CALLS_VALUE = "true"

SMOKE_TEST_TOURNAMENT = "bot-testing-area"
