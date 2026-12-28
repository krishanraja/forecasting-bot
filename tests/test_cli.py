import json

import pytest

from conftest import FIXTURES
from forecast_bot import config
from forecast_bot.cli import main
from forecast_bot.ledger import Ledger

QUESTIONS = str(FIXTURES / "metaculus" / "questions.json")
QUESTION_SET = str(FIXTURES / "forecastbench" / "2026-12-20-llm.excerpt.json")
ALLOWED = {config.VAR_ALLOW_SUBMISSION: "yes"}


@pytest.fixture(autouse=True)
def in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def metaculus(*extra, env=None):
    return main(["metaculus", "--questions-file", QUESTIONS, "--research", "fixture", *extra], env=env or {})


def test_the_default_is_a_dry_run_end_to_end_with_no_key_and_no_network(in_tmp, capsys):
    assert metaculus() == 0
    out = capsys.readouterr().out
    assert "dry run, nothing is posted" in out and out.count("DRY RUN https://www.metaculus.com/") == 3
    ledger = Ledger(in_tmp / "out" / "dry-run" / "ledger.jsonl")
    assert ledger.verify() == 3 and all(r["dry_run"] for r in ledger.records())
    assert not (in_tmp / "ledger" / "forecasts.jsonl").exists(), "a dry run never writes the real ledger"
    reports = sorted((in_tmp / "out" / "dry-run" / "reports").glob("*.md"))
    assert [r.name for r in reports] == ["800001.md", "800002.md", "800003.md"]
    assert "Probability: 50%" in reports[0].read_text()


def test_dry_run_false_without_the_variable_is_refused_and_does_nothing(in_tmp, capsys):
    assert metaculus("--dry-run", "false") == 2
    assert config.VAR_ALLOW_SUBMISSION in capsys.readouterr().err
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


def test_the_variable_alone_does_not_submit(in_tmp, capsys):
    assert metaculus(env=ALLOWED) == 0
    assert "dry run, nothing is posted" in capsys.readouterr().out


def test_both_switches_with_the_fixture_model_are_still_refused(in_tmp, capsys):
    assert metaculus("--dry-run", "false", env=ALLOWED) == 2
    assert "fixture model" in capsys.readouterr().err
    assert not (in_tmp / "ledger").exists()


def test_the_fleet_route_is_refused_until_its_shape_is_confirmed(in_tmp, capsys):
    env = {
        config.VAR_CONTROL_CENTER_URL: "https://control.example",
        config.VAR_FLEET_MODEL: "cheap-model",
        config.SECRET_FLEET_MODEL_TOKEN: "test-token-value-never-real",
        config.VAR_ALLOW_PAID_MODEL_CALLS: "true",
    }
    assert metaculus("--model-route", "fleet", env=env) == 2
    err = capsys.readouterr().err
    assert config.VAR_FLEET_ROUTE_CONFIRMED in err and "test-token-value-never-real" not in err
    assert not (in_tmp / "out").exists()


def test_reading_metaculus_without_a_token_is_refused_plainly(capsys):
    assert main(["metaculus", "--research", "fixture"], env={}) == 2
    assert config.SECRET_METACULUS_TOKEN in capsys.readouterr().err


def test_caps_past_the_hard_ceiling_are_refused(capsys):
    assert metaculus("--max-cost-usd", "50") == 2
    assert metaculus("--max-questions", "5000") == 2


def build(*extra, env=None):
    return main(
        [
            "forecastbench",
            "build",
            "--question-set",
            QUESTION_SET,
            "--research",
            "fixture",
            "--max-questions",
            "600",
            *extra,
        ],
        env=env or {},
    )


def test_a_forecastbench_dry_run_builds_a_set_marked_not_for_submission(in_tmp, capsys):
    assert build() == 0
    path = in_tmp / "out" / "forecastbench" / "dry-run" / "2026-12-20.dry-run-not-for-submission.1.json"
    forecast_set = json.loads(path.read_text())
    assert forecast_set["organization"] == "DRY RUN, NOT FOR SUBMISSION"
    assert len(forecast_set["forecasts"]) == 119
    assert not (in_tmp / "out" / "forecastbench" / "submission").exists()
    assert main(["forecastbench", "validate", "--question-set", QUESTION_SET, "--forecast-set", str(path)], env={}) == 0
    assert "Valid against the ForecastBench forecast set format" in capsys.readouterr().out


def test_a_forecastbench_build_under_the_cap_is_refused_for_coverage(in_tmp, capsys):
    assert build("--max-questions", "10") == 2
    assert "coverage" in capsys.readouterr().err
    assert not list((in_tmp / "out").rglob("2026-12-20.*.json"))


def test_a_real_forecastbench_build_needs_the_variable_and_a_real_model(in_tmp, capsys):
    assert build("--dry-run", "false", "--organization", "Org", "--model-name", "m", "--confirm-model-name", "m") == 2
    assert build("--dry-run", "false", env=ALLOWED) == 2
    assert not (in_tmp / "out").exists()


def test_ledger_verify_and_score_speak_plainly(in_tmp, capsys):
    assert main(["ledger", "verify"], env={}) == 0
    assert "0 lines, chain consistent, head " + "0" * 64 in capsys.readouterr().out
    assert main(["score"], env={}) == 0
    assert "too few resolved questions: 0 resolved, 30 needed" in capsys.readouterr().out


def test_a_tampered_ledger_fails_verify_with_exit_2(in_tmp, capsys):
    metaculus()
    path = in_tmp / "out" / "dry-run" / "ledger.jsonl"
    path.write_text(path.read_text().replace("0.5", "0.6", 1))
    assert main(["ledger", "verify", "--ledger", str(path)], env={}) == 2


FLEET = {
    config.VAR_CONTROL_CENTER_URL: "https://control.example",
    config.SECRET_FLEET_MODEL_TOKEN: "test-token-value-never-real",
    config.VAR_FLEET_ROUTE_CONFIRMED: "2026-12-25",
    config.VAR_ALLOW_PAID_MODEL_CALLS: "true",
}

REAL = ["metaculus", "--questions-file", QUESTIONS, "--dry-run", "false"]  # live research: never reached here


def test_a_real_run_outside_the_workflow_is_refused_before_anything_is_written(in_tmp, capsys):
    """Both switches and a real model route: still refused, because the ledger cannot be checked against main."""
    assert main([*REAL, "--model-route", "fleet"], env={**ALLOWED, **FLEET}) == 2
    err = capsys.readouterr().err
    assert "DEFAULT_BRANCH is not set" in err and "test-token-value-never-real" not in err
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


def test_a_real_run_may_not_write_some_other_ledger_file(in_tmp, capsys):
    env = {**ALLOWED, **FLEET, "DEFAULT_BRANCH": "main", "GITHUB_REF_NAME": "main"}
    assert main([*REAL, "--model-route", "fleet", "--ledger", "elsewhere.jsonl"], env=env) == 2
    assert "ledger/forecasts.jsonl and no other file" in capsys.readouterr().err


def test_a_question_refused_for_no_source_is_said_plainly_and_does_not_fail_the_run(in_tmp, capsys, monkeypatch):
    from forecast_bot import cli
    from forecast_bot.research import Source

    class Patchy:
        name = "patchy"

        def research(self, question_text):
            if "NEPA" in question_text:
                return []
            return [Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z")]

    monkeypatch.setattr(cli, "make_research", lambda *_: Patchy())
    assert metaculus() == 0
    out = capsys.readouterr().out
    assert out.count("NO SOURCE https://www.metaculus.com/") == 1
    assert "forecast 2, refused for no source 1, failed for another reason 0" in out
    assert Ledger(in_tmp / "out" / "dry-run" / "ledger.jsonl").verify() == 2


def test_a_run_where_every_question_lacks_a_source_fails(in_tmp, capsys, monkeypatch):
    from forecast_bot import cli

    class Empty:
        name = "empty"

        def research(self, question_text):
            return []

    monkeypatch.setattr(cli, "make_research", lambda *_: Empty())
    assert metaculus() == 1
    assert "forecast 0, refused for no source 3" in capsys.readouterr().out


def test_a_fault_that_is_not_a_missing_source_still_fails_the_run(in_tmp, capsys, monkeypatch):
    from forecast_bot import cli
    from forecast_bot.research import ResearchError, Source

    class Flaky:
        name = "flaky"

        def research(self, question_text):
            if "NEPA" in question_text:
                raise ResearchError("en.wikipedia.org answered HTTP 429")
            return [Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z")]

    monkeypatch.setattr(cli, "make_research", lambda *_: Flaky())
    assert metaculus() == 1
    assert "refused for no source 0, failed for another reason 1" in capsys.readouterr().out


def test_the_run_prints_the_ledger_head_so_the_public_log_anchors_it(in_tmp, capsys):
    assert metaculus() == 0
    head = Ledger(in_tmp / "out" / "dry-run" / "ledger.jsonl").head()
    assert f"head {head}." in capsys.readouterr().out and head != "0" * 64


def _real_ledger(path):
    from forecast_bot.ledger import ForecastEntry

    ledger = Ledger(path)
    record = ledger.append_forecast(
        ForecastEntry(
            platform="metaculus",
            question_id="800001",
            question_text_sha256="h",
            probability=0.3,
            model="m",
            sources=[{"url": "https://en.wikipedia.org/wiki/Example", "title": "E", "retrieved_at": "t"}],
            created_at="2026-12-25T00:00:00Z",
            method_version=config.METHOD_VERSION,
            dry_run=False,
            run_id="r",
        )
    )
    return ledger, record


def test_a_forecast_seen_on_metaculus_can_be_marked_posted_by_hand(in_tmp, capsys):
    ledger, _ = _real_ledger(in_tmp / "ledger" / "forecasts.jsonl")
    base = ["ledger", "mark-posted", "--question-id", "800001", "--posted-at", "2027-01-03T18:00:00Z"]
    assert main([*base, "--probability", "0.9"], env={}) == 2, "the number must match what the ledger holds"
    assert "nothing was marked" in capsys.readouterr().err and ledger.posted_forecasts() == []
    assert main([*base[:3], "999", *base[4:], "--probability", "0.3"], env={}) == 2
    assert main([*base, "--probability", "0.30"], env={}) == 0
    posted = [r for r in Ledger(in_tmp / "ledger" / "forecasts.jsonl").records() if r["kind"] == "posted"]
    assert len(posted) == 1 and posted[0]["via"] == "metaculus-seen-by-hand"
    assert main([*base, "--probability", "0.30"], env={}) == 2, "a posted forecast is never marked twice"


def test_a_dry_run_forecast_cannot_be_marked_posted_by_hand(in_tmp, capsys):
    metaculus()
    path = in_tmp / "out" / "dry-run" / "ledger.jsonl"
    args = ["--question-id", "800001", "--probability", "0.5", "--posted-at", "2027-01-03T18:00:00Z"]
    assert main(["ledger", "mark-posted", "--ledger", str(path), *args], env={}) == 2


def test_check_append_is_a_command_and_refuses_a_shortened_ledger(in_tmp, capsys):
    ledger, record = _real_ledger(in_tmp / "ledger" / "forecasts.jsonl")
    base = in_tmp / "base.jsonl"
    base.write_bytes(ledger.path.read_bytes())
    ledger.append_posted(record["entry_id"], posted_at="2027-01-03T18:00:00Z", via="test")
    assert main(["ledger", "check-append", "--base", str(base)], env={}) == 0
    assert "adds 1 lines" in capsys.readouterr().out
    longer = in_tmp / "longer.jsonl"
    longer.write_bytes(ledger.path.read_bytes())
    ledger.path.write_bytes(base.read_bytes())
    assert main(["ledger", "verify"], env={}) == 0, "verify alone accepts the shortened file"
    assert main(["ledger", "check-append", "--base", str(longer)], env={}) == 2
    assert "lines were removed" in capsys.readouterr().err


# The walls a reviewer found with no test (review finding 9), and the paid-call switch (finding 12).


class _Answer:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return (FIXTURES / "fleet" / "answer-from-document.json").read_bytes()


@pytest.mark.parametrize("value", [None, "", "yes", "True", " true", "1"])
@pytest.mark.parametrize("command", ["metaculus", "forecastbench"])
def test_a_dry_run_on_the_fleet_route_is_refused_before_any_call_without_the_paid_calls_variable(
    in_tmp, capsys, monkeypatch, value, command
):
    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: pytest.fail("a paid model call was made"))
    env = {k: v for k, v in FLEET.items() if k != config.VAR_ALLOW_PAID_MODEL_CALLS}
    if value is not None:
        env[config.VAR_ALLOW_PAID_MODEL_CALLS] = value
    run = metaculus if command == "metaculus" else build
    assert run("--model-route", "fleet", env=env) == 2, "dry_run is true and the route still costs money"
    err = capsys.readouterr().err
    assert config.VAR_ALLOW_PAID_MODEL_CALLS in err and "No model call was made" in err
    assert ("is missing" in err) is (value is None)
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


def test_the_submission_variable_does_not_stand_in_for_the_paid_calls_variable(in_tmp, capsys):
    env = {k: v for k, v in FLEET.items() if k != config.VAR_ALLOW_PAID_MODEL_CALLS}
    assert metaculus("--model-route", "fleet", "--dry-run", "false", env={**env, **ALLOWED}) == 2
    assert config.VAR_ALLOW_PAID_MODEL_CALLS in capsys.readouterr().err


def test_a_fleet_dry_run_with_the_variable_calls_the_route_and_counts_the_cost_it_reports(in_tmp, capsys, monkeypatch):
    import urllib.request

    requests = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: (requests.append(request), _Answer())[1])
    assert metaculus("--model-route", "fleet", env=FLEET) == 0
    out = capsys.readouterr().out
    assert "dry run, nothing is posted" in out and "Model calls 3, counted cost 0.0060 USD of 0.25." in out
    assert {r.full_url for r in requests} == {"https://control.example/api/models/forecasting-bot"}
    assert requests[0].get_header("Authorization") == "Bearer test-token-value-never-real"
    assert json.loads(requests[0].data)["job"] == "draft"
    assert "test-token-value-never-real" not in out


@pytest.fixture
def as_a_real_run(monkeypatch):
    """Everything a real run needs short of the wall under test: a model that is not a fixture, research that
    finds a source, and a ledger with nothing pending. Each test then removes exactly one thing."""
    from forecast_bot import cli
    from forecast_bot.model_client import FixtureModelClient
    from forecast_bot.research import Source

    class RealishModel(FixtureModelClient):
        is_fixture = False

    class Found:
        name = "found"

        def research(self, question_text):
            return [Source("https://en.wikipedia.org/wiki/Example", "Example", "2026-12-25T00:00:00Z")]

    model = RealishModel(cli._fixture_reply, model_name="realish")
    monkeypatch.setattr(cli, "make_model", lambda route, env: model)
    monkeypatch.setattr(cli, "make_research", lambda *_: Found())
    monkeypatch.setattr(cli, "make_official", lambda *_: None)
    monkeypatch.setattr(cli.pending, "refuse_if_pending", lambda *a, **k: 0)
    return model


NAMED = [
    "--organization",
    "Org",
    "--model-organization",
    "Org",
    "--model-name",
    "alpha",
    "--confirm-model-name",
    "alpha",
]
SUBMISSION = "out/forecastbench/submission/2026-12-20.org.1.json"


def real_build(*extra):
    return build("--dry-run", "false", "--research", "wikipedia", *extra, env=ALLOWED)


def test_a_real_run_on_fixture_research_is_refused_on_both_commands(in_tmp, capsys, as_a_real_run):
    assert build("--dry-run", "false", *NAMED, env=ALLOWED) == 2, "build() asks for fixture research"
    assert "fixture research are never submitted" in capsys.readouterr().err
    real = ["metaculus", "--dry-run", "false", "--research", "fixture", "--tournament", "bot-testing-area"]
    assert main(real, env={**ALLOWED, config.SECRET_METACULUS_TOKEN: "t"}) == 2
    assert "fixture research are never submitted" in capsys.readouterr().err
    assert as_a_real_run.prompts == [], "the model is never asked"
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


def test_a_real_run_from_a_questions_file_is_refused_and_writes_nothing(in_tmp, capsys, as_a_real_run):
    args = ["metaculus", "--questions-file", QUESTIONS, "--dry-run", "false", "--research", "wikipedia"]
    assert main(args, env=ALLOWED) == 2
    assert "questions read from a file are never submitted" in capsys.readouterr().err
    assert as_a_real_run.prompts == []
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


@pytest.mark.parametrize(
    "names",
    [
        ["--model-name", "alpha", "--confirm-model-name", "alpha-2"],
        ["--model-name", "alpha", "--confirm-model-name", "Alpha"],
        ["--model-name", "alpha"],
        ["--confirm-model-name", "alpha"],
        [],
    ],
)
def test_a_real_build_needs_the_permanent_model_name_twice_identically(in_tmp, capsys, as_a_real_run, names):
    assert real_build("--organization", "Org", "--model-organization", "Org", *names) == 2
    assert "give it twice, identically" in capsys.readouterr().err
    assert as_a_real_run.prompts == [], "nothing is forecast under a name that was not confirmed"
    assert not (in_tmp / "out").exists() and not (in_tmp / "ledger").exists()


def test_a_real_build_with_the_name_given_twice_carries_exactly_that_name(in_tmp, capsys, as_a_real_run):
    assert real_build(*NAMED) == 0
    forecast_set = json.loads((in_tmp / SUBMISSION).read_text())
    assert forecast_set["model"] == "alpha" and forecast_set["organization"] == "Org"
    assert Ledger(in_tmp / "ledger" / "forecasts.jsonl").verify() == 119


def _without_market_forecasts(path, count):
    forecast_set = json.loads(path.read_text())
    drop = [f for f in forecast_set["forecasts"] if f["resolution_date"] is None][:count]
    forecast_set["forecasts"] = [f for f in forecast_set["forecasts"] if f not in drop]
    short = path.parent.parent / f"short-by-{count}.json"
    short.write_text(json.dumps(forecast_set))
    return str(short)


def test_validate_refuses_a_well_formed_set_that_is_under_coverage(in_tmp, capsys):
    assert build() == 0
    path = in_tmp / "out" / "forecastbench" / "dry-run" / "2026-12-20.dry-run-not-for-submission.1.json"
    validate = ["forecastbench", "validate", "--question-set", QUESTION_SET, "--forecast-set"]
    capsys.readouterr()
    assert main([*validate, _without_market_forecasts(path, 2)], env={}) == 2, "18 of 20 is 90%"
    said = capsys.readouterr()
    assert "Coverage, market questions: 18 of 20." in said.out and "Valid" not in said.out
    assert "market question coverage is 90.0%" in said.err
    assert main([*validate, _without_market_forecasts(path, 1)], env={}) == 0, "19 of 20 is 95%, the floor"
    assert "Valid against the ForecastBench forecast set format" in capsys.readouterr().out


def test_marking_a_forecast_set_posted_marks_all_of_it_or_none_of_it(in_tmp, capsys, as_a_real_run):
    assert real_build(*NAMED) == 0
    ledger_path = in_tmp / "ledger" / "forecasts.jsonl"
    before = ledger_path.read_bytes()
    forecast_set = json.loads((in_tmp / SUBMISSION).read_text())
    forecast_set["forecasts"][-1]["forecast"] = 0.6  # the last one: every forecast before it matches the ledger
    wrong = in_tmp / "wrong.json"
    wrong.write_text(json.dumps(forecast_set))
    mark = ["forecastbench", "mark-posted", "--question-set", QUESTION_SET, "--posted-at", "2027-01-03T18:00:00Z"]
    assert main([*mark, "--forecast-set", str(wrong)], env={}) == 2
    assert "Nothing was marked" in capsys.readouterr().err
    assert ledger_path.read_bytes() == before, "118 forecasts matched, and none of them may be marked"
    assert main([*mark, "--forecast-set", str(in_tmp / SUBMISSION)], env={}) == 0
    out = capsys.readouterr().out
    assert "Marked 119 forecasts" in out and "open a pull request" in out
    ledger = Ledger(ledger_path)
    assert ledger.verify() == 238 and len(ledger.posted_forecasts()) == 119
    assert ledger_path.read_bytes().startswith(before)
    after = ledger_path.read_bytes()
    assert main([*mark, "--forecast-set", str(in_tmp / SUBMISSION)], env={}) == 2, "never marked twice"
    assert ledger_path.read_bytes() == after
