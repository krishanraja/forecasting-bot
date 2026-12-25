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
        config.VAR_FLEET_CALLER: "forecasting-bot",
        config.VAR_FLEET_MODEL: "cheap-model",
        config.SECRET_FLEET_BEARER: "test-bearer-value-never-real",
    }
    assert metaculus("--model-route", "fleet", env=env) == 2
    err = capsys.readouterr().err
    assert "unverified" in err and "test-bearer-value-never-real" not in err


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
    assert "0 lines, chain intact" in capsys.readouterr().out
    assert main(["score"], env={}) == 0
    assert "too few resolved questions: 0 resolved, 30 needed" in capsys.readouterr().out


def test_a_tampered_ledger_fails_verify_with_exit_2(in_tmp, capsys):
    metaculus()
    path = in_tmp / "out" / "dry-run" / "ledger.jsonl"
    path.write_text(path.read_text().replace("0.5", "0.6", 1))
    assert main(["ledger", "verify", "--ledger", str(path)], env={}) == 2
