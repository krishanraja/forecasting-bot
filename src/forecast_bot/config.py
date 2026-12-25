"""Every number and name a guardrail rests on, in one place.

A change to METHOD_VERSION, the probability band or the prompt is a new method: bump METHOD_VERSION, and a
forecast keeps the version it was made under.
"""

from __future__ import annotations

METHOD_VERSION = "method-v1"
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

# The fleet model route (model_client.FleetRouteModelClient). "draft" is the route's job for long text.
FLEET_JOB = "draft"
FLEET_LABEL = "forecast"
FLEET_MAX_TOKENS = 1500

# Names only. Values live in GitHub and are never printed, logged or written.
SECRET_METACULUS_TOKEN = "METACULUS_TOKEN"
SECRET_FLEET_BEARER = "FORECAST_BOT_FLEET_BEARER"
VAR_CONTROL_CENTER_URL = "CONTROL_CENTER_URL"
VAR_FLEET_CALLER = "FORECAST_BOT_FLEET_CALLER"
VAR_FLEET_MODEL = "FORECAST_BOT_FLEET_MODEL"
VAR_FLEET_ROUTE_CONFIRMED = "FLEET_ROUTE_SHAPE_CONFIRMED"
# The repository variable only Krish sets. Absent by default. A real submission needs it AND dry_run false.
VAR_ALLOW_SUBMISSION = "ALLOW_REAL_SUBMISSION"
ALLOW_SUBMISSION_VALUE = "yes"

SMOKE_TEST_TOURNAMENT = "bot-testing-area"
