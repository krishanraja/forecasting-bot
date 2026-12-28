"""Command line. Every command that could post is a dry run unless told otherwise AND allowed by the variable."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

from . import compare, config, crowd, forecastbench, pending, scorer
from .guardrails import GuardrailError, RunBudget, require_coverage, submission_allowed
from .ledger import Ledger, LedgerError, utc_now
from .model_client import FixtureModelClient, FleetRouteModelClient, ModelClient, ModelError
from .official import OfficialSeries, series_for
from .planning import PlannedResearch
from .research import FixtureResearch, ResearchError, ResearchProvider, Source, WikipediaResearch

DEFAULT_LEDGER = "ledger/forecasts.jsonl"
DRY_RUN_LEDGER = "out/dry-run/ledger.jsonl"
DEFAULT_RESOLUTIONS = "ledger/resolutions.jsonl"
_DATE = re.compile(r"^(\d{4}-\d{2}-\d{2}): NN%$", re.MULTILINE)


def _fixture_reply(prompt: str) -> str:
    dates = _DATE.findall(prompt)
    return "\n".join(f"{day}: 50%" for day in dates) if dates else "Fixture reply.\nProbability: 50%"


def _truthy(value: str) -> bool:
    if value.lower() in ("true", "1", "yes"):
        return True
    if value.lower() in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError("use true or false")


def make_model(route: str, env: Mapping[str, str]) -> ModelClient:
    """The fixture costs nothing. The fleet route costs money in a dry run too, so `from_env` refuses it, before
    any call, unless the variable ALLOW_PAID_MODEL_CALLS is exactly "true"."""
    if route == "fixture":
        return FixtureModelClient(_fixture_reply)
    return FleetRouteModelClient.from_env(env)


def make_research(name: str, model: ModelClient, budget: RunBudget) -> ResearchProvider:
    """"wikipedia" is planned research: one model call names the searches, so a question costs two calls."""
    if name == "fixture":
        return FixtureResearch([Source("https://example.invalid/fixture", "Fixture source", utc_now())])
    return PlannedResearch(model, budget)


def make_official(name: str, question_set: forecastbench.QuestionSet) -> OfficialSeries | None:
    """The central banks' own figures, for a run with live research. A fixture run reads nothing."""
    if name == "fixture":
        return None
    figures = OfficialSeries()
    wanted = [series_for(question.source, question.id) for question in question_set.questions]
    figures.plan([series for series in wanted if series is not None])
    return figures


def run_id(env: Mapping[str, str]) -> str:
    return env.get("GITHUB_RUN_ID") or "local-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _decide(args: argparse.Namespace, env: Mapping[str, str], model: ModelClient) -> bool:
    submit = submission_allowed(dry_run=args.dry_run, env=env, model_is_fixture=model.is_fixture)
    if submit and args.research == "fixture":
        raise GuardrailError("forecasts made from fixture research are never submitted")
    if submit:
        if args.ledger not in (None, DEFAULT_LEDGER):
            raise GuardrailError(f"a real run writes {DEFAULT_LEDGER} and no other file")
        checked = pending.refuse_if_pending(
            Path.cwd(),
            default_branch=env.get("DEFAULT_BRANCH", ""),
            current_branch=env.get("GITHUB_REF_NAME", ""),
            ledger_path=DEFAULT_LEDGER,
        )
        print(f"Ledger: on the default branch, which has not moved; {checked} earlier run branches, all merged.")
    print(f"Mode: {'REAL SUBMISSION' if submit else 'dry run, nothing is posted'}. Model: {model.model_name}.")
    return submit


def cmd_metaculus(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    from forecasting_tools import BinaryQuestion, MetaculusClient
    from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager

    from .metaculus_bot import LedgerFirstBot, status_of

    model = make_model(args.model_route, env)
    submit = _decide(args, env, model)
    if submit and args.questions_file:
        raise GuardrailError("questions read from a file are never submitted")
    budget = RunBudget(max_questions=args.max_questions, max_cost_usd=args.max_cost_usd)
    bot = LedgerFirstBot(
        model=model,
        researcher=make_research(args.research, model, budget),
        ledger=ledger_for(args, submit),
        budget=budget,
        submit=submit,
        run_id=run_id(env),
        reports_dir="out/reports" if submit else "out/dry-run/reports",
    )
    if args.questions_file:
        questions = [BinaryQuestion(**item) for item in json.loads(Path(args.questions_file).read_text("utf-8"))]
    else:
        if not env.get(config.SECRET_METACULUS_TOKEN):
            raise GuardrailError(f"{config.SECRET_METACULUS_TOKEN} is not set; Metaculus questions cannot be read")
        try:
            questions = MetaculusClient().get_all_open_questions_from_tournament(args.tournament)
        except Exception as error:  # noqa: BLE001 - its text may repeat Metaculus's answer, so it is not printed
            raise GuardrailError(
                f"Metaculus could not be read ({status_of(error)}). Nothing was forecast. "
                "The body of its answer is not printed"
            ) from None
    with MonetaryCostManager(args.max_cost_usd):
        reports = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
    failed = [r for r in reports if isinstance(r, BaseException)]
    for report in reports:
        if isinstance(report, BaseException):
            print(f"FAILED: {type(report).__name__}: {report}")
        else:
            print(f"{'POSTED' if submit else 'DRY RUN'} {report.question.page_url}: {report.prediction:.2f}")
    for line in bot.skipped:
        print(f"SKIPPED {line}")
    for line in bot.no_source:
        print(f"NO SOURCE {line}: no forecast is made without a research source")
    for line in bot.warnings:
        print(f"WARNING {line}")
    forecast = len(reports) - len(failed)
    other_failures = len(failed) - len(bot.no_source)
    print(
        f"Questions read {len(questions)}, forecast {forecast}, refused for no source {len(bot.no_source)}, "
        f"failed for another reason {other_failures}, skipped {len(bot.skipped)}. Model calls {budget.model_calls}, "
        f"counted cost {budget.cost_usd:.4f} USD of {budget.max_cost_usd:.2f}."
    )
    if budget.closed_reason:
        print(f"STOPPED EARLY: {budget.closed_reason}.")
    print(f"Ledger {bot.ledger_path}: head {bot.ledger_head()}.")
    # A question refused for want of a source is the guardrail working; the run says so and is not marked failed
    # for it. Any other failure, or a run that read questions and forecast none, is a failure.
    return 1 if other_failures > 0 or (questions and forecast == 0) else 0


def _crowd_questions(count: int, question_set: str) -> list:
    from forecasting_tools import BinaryQuestion

    return [
        BinaryQuestion(
            question_text=item.text,
            id_of_post=number,
            id_of_question=number,
            page_url=item.url,
            resolution_criteria=item.criteria,
            close_time=item.closes,
            community_prediction_at_access_time=item.crowd,
        )
        for number, item in enumerate(crowd.questions(count, question_set), start=1)
    ]


def cmd_compare(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    """Rehearsal only: `submit` is False in the code, not an option, so no switch can make this post."""
    from forecasting_tools import BinaryQuestion
    from forecasting_tools.ai_models.resource_managers.monetary_cost_manager import MonetaryCostManager

    from .metaculus_bot import LedgerFirstBot, question_key

    model = make_model(args.model_route, env)
    budget = RunBudget(max_questions=2 * args.questions, max_cost_usd=args.max_cost_usd)
    if args.questions_file:
        questions = [BinaryQuestion(**item) for item in json.loads(Path(args.questions_file).read_text("utf-8"))]
    else:
        questions = _crowd_questions(args.questions, args.question_set)
    questions = [q for q in questions if q.community_prediction_at_access_time is not None][: args.questions]
    print(f"Mode: comparison with the crowd, nothing is posted. Model: {model.model_name}.")
    print(f"Questions with a crowd forecast: {len(questions)} of {args.questions} asked for.")
    out = Path(args.out_dir)
    stamp = run_id(env)
    answers: dict[str, dict[str, float]] = {}
    with MonetaryCostManager(args.max_cost_usd):
        for way in ("plain", "planned"):
            plain = WikipediaResearch() if args.research == "wikipedia" else make_research("fixture", model, budget)
            bot = LedgerFirstBot(
                model=model,
                researcher=plain if way == "plain" else make_research(args.research, model, budget),
                ledger=Ledger(out / f"{way}-{stamp}.jsonl"),
                budget=budget,
                submit=False,
                run_id=stamp,
                reports_dir=out / way,
            )
            results = asyncio.run(bot.forecast_questions(questions, return_exceptions=True))
            done = [r for r in results if not isinstance(r, BaseException)]
            answers[way] = {question_key(r.question): r.prediction for r in done}
            print(f"{way}: forecast {len(done)}, not forecast {len(results) - len(done)}.")
    rows = [
        compare.Row(
            question_id=question_key(q),
            url=q.page_url,
            text=q.question_text,
            crowd=q.community_prediction_at_access_time,
            plain=answers["plain"].get(question_key(q)),
            planned=answers["planned"].get(question_key(q)),
        )
        for q in questions
    ]
    word, lines = compare.verdict(rows)
    why = "\n".join(f"- {line}" for line in lines)
    report = f"# Compared with the crowd: {word}\n\n{why}\n\n{compare.table(rows)}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.md").write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"Model calls {budget.model_calls}, counted cost {budget.cost_usd:.4f} USD of {budget.max_cost_usd:.2f}.")
    if budget.closed_reason:
        print(f"STOPPED EARLY: {budget.closed_reason}.")
    return 0 if any(answers.values()) else 1


def cmd_fb_build(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    model = make_model(args.model_route, env)
    submit = _decide(args, env, model)
    question_set = forecastbench.load_question_set(args.question_set)
    out_dir = Path(args.out_dir) / ("submission" if submit else "dry-run")
    if submit:
        if args.confirm_model_name != args.model_name or not args.model_name:
            raise GuardrailError("the model name is permanent once posted: give it twice, identically")
        organization, model_organization, anonymous = args.organization, args.model_organization, args.anonymous_number
    else:
        organization = model_organization = "DRY RUN, NOT FOR SUBMISSION"
        anonymous = None
    budget = RunBudget(max_questions=args.max_questions, max_cost_usd=args.max_cost_usd)
    forecasts, problems = forecastbench.forecast_question_set(
        question_set,
        model=model,
        researcher=make_research(args.research, model, budget),
        ledger=ledger_for(args, submit),
        budget=budget,
        dry_run=not submit,
        run_id=run_id(env),
        today=datetime.now(UTC).date(),
        official=make_official(args.research, question_set),
    )
    for line in problems:
        print(f"PROBLEM {line}")
    for label, (covered, requested) in forecastbench.coverage(question_set, forecasts).items():
        print(f"Coverage, {label} questions: {covered} of {requested}.")
    print(f"Model calls {budget.model_calls}, counted cost {budget.cost_usd:.4f} USD of {budget.max_cost_usd:.2f}.")
    if budget.closed_reason:
        print(f"STOPPED EARLY: {budget.closed_reason}.")
    ledger = ledger_for(args, submit)
    print(f"Ledger {ledger.path}: head {ledger.head()}.")
    if submit and anonymous is not None:
        print(
            "Anonymous set: ForecastBench does not show it on the website leaderboard, does not treat it as "
            "official, and cannot attach it to a named set later. The model name must not be one used in public."
        )
    name, forecast_set = forecastbench.build_forecast_set(
        question_set,
        forecasts,
        organization=organization,
        model=args.model_name or model.model_name,
        model_organization=model_organization,
        number=args.number,
        anonymous_number=anonymous,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    forecastbench.check_round([p.name for p in out_dir.glob("*.json")], name)
    (out_dir / name).write_text(json.dumps(forecast_set, indent=1) + "\n", encoding="utf-8")
    print(
        f"Wrote {out_dir / name} with {len(forecasts)} forecasts. Uploading it is a person's step; see docs/RUNBOOK.md."
    )
    return 0


def cmd_fb_validate(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    question_set = forecastbench.load_question_set(args.question_set)
    forecast_set = json.loads(Path(args.forecast_set).read_text("utf-8"))
    forecastbench.validate_forecast_set(forecast_set, question_set)
    counts = forecastbench.coverage(question_set, forecast_set["forecasts"])
    for label, (covered, requested) in counts.items():
        print(f"Coverage, {label} questions: {covered} of {requested}.")
    # The same requirement the build holds itself to. A set that is well formed and too short is not valid:
    # ForecastBench would score every missing forecast as 0.5.
    for label, (covered, requested) in counts.items():
        require_coverage(covered, requested, f"{label} question")
    print("Valid against the ForecastBench forecast set format, and both question types are covered.")
    return 0


def cmd_fb_mark_posted(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    """After Krish has uploaded a set: record each of its forecasts as posted. Never run for a dry-run set."""
    question_set = forecastbench.load_question_set(args.question_set)
    forecast_set = json.loads(Path(args.forecast_set).read_text("utf-8"))
    forecastbench.validate_forecast_set(forecast_set, question_set)
    ledger = Ledger(args.ledger)
    latest = {}
    for record in ledger.forecasts(dry_run=False):
        if record["platform"] == forecastbench.PLATFORM:
            latest[(record["question_id"], record["resolution_date"])] = record
    # Check every forecast before anything is written. One that does not match means the file is not the one
    # the ledger knows, so none of it is marked: all or none.
    entry_ids = []
    for forecast in forecast_set["forecasts"]:
        record = latest.get((f"{forecast['source']}:{forecast['id']}", forecast["resolution_date"]))
        if record is None or record["probability"] != forecast["forecast"]:
            raise LedgerError(
                f"{forecast['source']}:{forecast['id']} is not in the ledger with this probability. Nothing was marked"
            )
        entry_ids.append(record["entry_id"])
    marked = ledger.append_posted_many(entry_ids, posted_at=args.posted_at, via="forecastbench-upload-by-hand")
    print(f"Marked {len(marked)} forecasts as posted at {args.posted_at}.")
    print("Commit the ledger on a branch named ledger/run-posted-<due date>, push it and open a pull request.")
    return 0


def cmd_ledger_verify(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    ledger = Ledger(args.ledger)
    print(f"Ledger {args.ledger}: {ledger.verify()} lines, chain consistent, head {ledger.head()}.")
    print("This checks the file against itself only. `ledger check-append` checks it against an earlier copy.")
    return 0


def cmd_ledger_check_append(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    added = Ledger(args.ledger).check_extends(args.base)
    print(f"Ledger {args.ledger} starts with {args.base}, byte for byte, and adds {added} lines.")
    return 0


def cmd_ledger_mark_posted(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    """For a forecast a person has SEEN on the platform that has no posted line. Never run on a guess."""
    ledger = Ledger(args.ledger)
    matches = [
        record
        for record in ledger.forecasts(dry_run=False)
        if record["platform"] == args.platform
        and record["question_id"] == args.question_id
        and record["resolution_date"] is None
    ]
    if not matches:
        raise LedgerError(f"no real forecast for {args.platform} question {args.question_id} is in the ledger")
    record = matches[-1]
    if abs(record["probability"] - args.probability) > 0.005:
        raise LedgerError(
            f"the ledger's latest forecast for this question is {record['probability']}, not {args.probability}. "
            "Read the number on the platform again; nothing was marked"
        )
    ledger.append_posted(record["entry_id"], posted_at=args.posted_at, via=f"{args.platform}-seen-by-hand")
    print(f"Marked {args.platform} question {args.question_id} ({record['probability']}) posted at {args.posted_at}.")
    print(f"Commit the ledger on a branch named ledger/run-posted-{args.question_id}, push it and open a pull request.")
    return 0


def cmd_score(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    result = scorer.score_ledger(
        Ledger(args.ledger),
        scorer.load_resolutions(args.resolutions),
        include_dry_run=args.include_dry_run,
        today=datetime.now(UTC).date(),
    )
    print(scorer.render(result))
    return 0


def _run_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", type=_truthy, default=True, help="true (the default) posts nothing")
    parser.add_argument("--model-route", choices=["fixture", "fleet"], default="fixture")
    parser.add_argument("--research", choices=["wikipedia", "fixture"], default="wikipedia")
    parser.add_argument("--max-questions", type=int, default=config.DEFAULT_MAX_QUESTIONS)
    parser.add_argument("--max-cost-usd", type=float, default=config.DEFAULT_MAX_COST_USD)
    parser.add_argument("--ledger", default=None, help=f"default: {DEFAULT_LEDGER}; in a dry run {DRY_RUN_LEDGER}")


def ledger_for(args: argparse.Namespace, submit: bool) -> Ledger:
    """A dry run writes its own ledger file, so the committed ledger only ever holds real forecasts."""
    return Ledger(args.ledger or (DEFAULT_LEDGER if submit else DRY_RUN_LEDGER))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forecast-bot",
        description=__doc__,
        epilog="One more command, `forecast-bot read-daily`, reads the public sources and does nothing else. It is "
        "not in this file on purpose: it runs without loading any code that can post, spend or write the ledger.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    metaculus = commands.add_parser("metaculus", help="forecast a Metaculus tournament")
    _run_options(metaculus)
    metaculus.add_argument("--tournament", default=config.SMOKE_TEST_TOURNAMENT)
    metaculus.add_argument(
        "--questions-file", help="read questions from a JSON file instead of Metaculus (never posted)"
    )
    metaculus.set_defaults(run=cmd_metaculus)

    versus = commands.add_parser("compare", help="forecast questions the crowd has forecast; never posts")
    versus.add_argument("--model-route", choices=["fixture", "fleet"], default="fixture")
    versus.add_argument("--research", choices=["wikipedia", "fixture"], default="wikipedia")
    versus.add_argument("--questions", type=int, default=25)
    versus.add_argument("--questions-file", help="read questions from a JSON file instead")
    versus.add_argument("--question-set", default=compare.DEFAULT_QUESTION_SET, help="a ForecastBench set's file name")
    versus.add_argument("--max-cost-usd", type=float, default=0.20)
    versus.add_argument("--out-dir", default="out/compare")
    versus.set_defaults(run=cmd_compare)

    fb = commands.add_parser("forecastbench", help="ForecastBench question sets and forecast sets")
    fb_commands = fb.add_subparsers(dest="fb_command", required=True)
    build = fb_commands.add_parser("build", help="forecast a question set and build the forecast set")
    _run_options(build)
    build.add_argument("--question-set", required=True)
    build.add_argument("--out-dir", default="out/forecastbench")
    build.add_argument("--organization", default="")
    build.add_argument("--model-organization", default="")
    build.add_argument("--model-name", default="")
    build.add_argument("--confirm-model-name", default="")
    build.add_argument("--number", type=int, default=1)
    build.add_argument("--anonymous-number", type=int, default=None)
    build.set_defaults(run=cmd_fb_build)
    validate = fb_commands.add_parser("validate", help="check a forecast set against the format and its question set")
    validate.add_argument("--question-set", required=True)
    validate.add_argument("--forecast-set", required=True)
    validate.set_defaults(run=cmd_fb_validate)
    mark = fb_commands.add_parser("mark-posted", help="record an uploaded forecast set as posted")
    mark.add_argument("--question-set", required=True)
    mark.add_argument("--forecast-set", required=True)
    mark.add_argument("--posted-at", required=True, help="UTC time of the upload, like 2027-01-03T18:00:00Z")
    mark.add_argument("--ledger", default=DEFAULT_LEDGER)
    mark.set_defaults(run=cmd_fb_mark_posted)

    ledger = commands.add_parser("ledger", help="the append-only ledger")
    ledger_commands = ledger.add_subparsers(dest="ledger_command", required=True)
    verify = ledger_commands.add_parser("verify", help="check the chain and each line's rules, within this file")
    verify.add_argument("--ledger", default=DEFAULT_LEDGER)
    verify.set_defaults(run=cmd_ledger_verify)
    check = ledger_commands.add_parser("check-append", help="fail unless an earlier copy is the exact start of this")
    check.add_argument("--base", required=True, help="the earlier copy, such as the default branch's file")
    check.add_argument("--ledger", default=DEFAULT_LEDGER)
    check.set_defaults(run=cmd_ledger_check_append)
    posted = ledger_commands.add_parser("mark-posted", help="record a forecast seen on Metaculus as posted")
    posted.add_argument("--platform", choices=["metaculus"], default="metaculus")
    posted.add_argument("--question-id", required=True)
    posted.add_argument("--probability", type=float, required=True, help="as the platform shows it, like 0.30")
    posted.add_argument("--posted-at", required=True, help="UTC time, like 2027-01-03T18:00:00Z")
    posted.add_argument("--ledger", default=DEFAULT_LEDGER)
    posted.set_defaults(run=cmd_ledger_mark_posted)

    score = commands.add_parser("score", help="Brier score against the baselines, with a seeded interval")
    score.add_argument("--ledger", default=DEFAULT_LEDGER)
    score.add_argument("--resolutions", default=DEFAULT_RESOLUTIONS)
    score.add_argument("--include-dry-run", action="store_true")
    score.set_defaults(run=cmd_score)
    return parser


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args, os.environ if env is None else env)
    except (GuardrailError, LedgerError, ModelError, ResearchError, forecastbench.FormatError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
