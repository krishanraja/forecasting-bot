"""The walls that live outside the Python: the workflows, the tree and the words."""

import re
import subprocess

import pytest
import yaml

from conftest import REPO

WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
DISPATCH_ONLY = ["metaculus-run.yml", "forecastbench-build.yml"]
PROVIDER_KEYS = ["OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "PERPLEXITY_API_KEY", "EXA_API_KEY"]


def load(name):
    document = yaml.safe_load((REPO / ".github" / "workflows" / name).read_text("utf-8"))
    return document, document.get("on", document.get(True))  # YAML reads a bare `on` as true


def tracked_text():
    names = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True, text=True, check=True
    )
    for name in names.stdout.splitlines():
        path = REPO / name
        if path.suffix in {".lock", ".png"} or not path.is_file():
            continue
        yield name, path.read_text("utf-8")


def test_there_are_exactly_the_three_workflows():
    assert [w.name for w in WORKFLOWS] == ["ci.yml", "forecastbench-build.yml", "metaculus-run.yml"]


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_a_workflow_that_could_post_starts_only_by_hand(name):
    _, triggers = load(name)
    assert list(triggers) == ["workflow_dispatch"]


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_dry_run_is_an_input_and_defaults_to_true(name):
    _, triggers = load(name)
    dry_run = triggers["workflow_dispatch"]["inputs"]["dry_run"]
    assert dry_run["type"] == "boolean" and dry_run["default"] is True


def test_no_workflow_has_a_schedule_or_runs_on_a_push_or_a_merge():
    for workflow in WORKFLOWS:
        _, triggers = load(workflow.name)
        assert not {"schedule", "push", "pull_request_target", "workflow_run", "release"} & set(triggers), workflow.name
        assert "cron" not in workflow.read_text("utf-8")


def test_ci_runs_on_pull_requests_only_and_reads_no_secret():
    document, triggers = load("ci.yml")
    assert list(triggers) == ["pull_request"]
    assert "secrets." not in (REPO / ".github" / "workflows" / "ci.yml").read_text("utf-8")
    assert document["permissions"] == {"contents": "read"}


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_the_run_gets_the_variable_from_the_repository_and_the_record_job_needs_both_switches(name):
    document, _ = load(name)
    text = (REPO / ".github" / "workflows" / name).read_text("utf-8")
    assert "ALLOW_REAL_SUBMISSION: ${{ vars.ALLOW_REAL_SUBMISSION }}" in text
    assert "inputs.dry_run == false && vars.ALLOW_REAL_SUBMISSION == 'yes'" in document["jobs"]["record"]["if"]
    assert document["permissions"] == {"contents": "read"}
    first = next(job for key, job in document["jobs"].items() if key != "record")
    assert "permissions" not in first, "the job that holds the secrets must not be able to write"


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_inputs_reach_the_shell_through_the_environment_never_by_pasting(name):
    document, _ = load(name)
    for job in document["jobs"].values():
        for step in job["steps"]:
            assert "${{ inputs." not in step.get("run", ""), step.get("name")
            assert "${{ secrets." not in step.get("run", ""), step.get("name")


def test_no_workflow_prints_a_secret():
    for workflow in WORKFLOWS:
        text = workflow.read_text("utf-8")
        assert not re.search(r"echo[^\n]*(TOKEN|BEARER|secrets\.)", text), workflow.name
        assert "set -x" not in text


def test_no_provider_key_is_a_path_anywhere_in_code_or_workflows():
    for name, text in tracked_text():
        if name.startswith(("src/", ".github/")):
            for key in PROVIDER_KEYS:
                assert key not in text, f"{name} names {key}"


def test_the_only_secrets_the_workflows_read_are_the_two_named_ones():
    found = set()
    for workflow in WORKFLOWS:
        found |= set(re.findall(r"secrets\.([A-Z_]+)", workflow.read_text("utf-8")))
    assert found == {"METACULUS_TOKEN", "FORECAST_BOT_FLEET_BEARER"}


def test_no_em_dash_anywhere():
    for name, text in tracked_text():
        assert "\u2014" not in text, f"{name} has an em dash"


def test_nothing_private_is_named_as_a_source_of_data():
    for name, text in tracked_text():
        if name.startswith("src/"):
            assert "ai-observatory" not in text and "trend_" not in text, name


def test_the_north_star_is_a_proposal_and_says_who_sets_it():
    text = (REPO / "docs" / "NORTH_STAR.md").read_text("utf-8")
    assert "PROPOSAL" in text.splitlines()[0] or "PROPOSAL" in text.splitlines()[2]
    assert "Only Krish sets it" in text
