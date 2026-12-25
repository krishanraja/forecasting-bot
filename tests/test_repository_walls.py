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
    assert "secrets." not in yaml.safe_dump(document["jobs"]["record"]), "the job that can write holds no secret"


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


def test_ci_compares_the_ledger_with_the_base_branch_not_only_with_itself():
    document, _ = load("ci.yml")
    steps = document["jobs"]["verify"]["steps"]
    assert steps[0]["with"]["fetch-depth"] == 0, "the base branch must be there to compare with"
    step = next(s for s in steps if s.get("name") == "The ledger only grows")
    assert step["env"] == {"BASE_REF": "${{ github.base_ref }}"}
    assert 'git rev-parse --verify --quiet "origin/$BASE_REF^{commit}"' in step["run"], "no base branch must fail"
    assert 'git show "origin/$BASE_REF:ledger/forecasts.jsonl"' in step["run"]
    assert "forecast-bot ledger check-append --base" in step["run"]


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_the_record_job_checks_append_only_against_the_live_default_branch_before_it_pushes(name):
    document, _ = load(name)
    steps = document["jobs"]["record"]["steps"]
    assert steps[0]["with"]["ref"] == "${{ github.event.repository.default_branch }}"
    script = steps[-1]["run"]
    check = script.index('forecast-bot ledger check-append --base ledger/forecasts.jsonl --ledger "$found"')
    assert check < script.index("cp ") < script.index("git push"), "check first, then copy, then push"
    assert "CI fails if any earlier line changed" not in script, "CI does not run on a workflow's own pull request"
    assert "close and reopen this pull request" in script


def test_both_workflows_share_one_queue_and_pass_the_default_branch_to_the_run():
    groups = set()
    for name in DISPATCH_ONLY:
        document, _ = load(name)
        groups.add(document["concurrency"]["group"])
        assert document["concurrency"]["cancel-in-progress"] is False
        first = next(job for key, job in document["jobs"].items() if key != "record")
        run_step = next(s for s in first["steps"] if "ALLOW_REAL_SUBMISSION" in s.get("env", {}))
        assert run_step["env"]["DEFAULT_BRANCH"] == "${{ github.event.repository.default_branch }}"
    assert len(groups) == 1, "two real runs at once would both extend the same last ledger line"


def test_the_forecastbench_dry_run_defaults_to_fixture_research_and_passes_the_choice_on():
    document, triggers = load("forecastbench-build.yml")
    research = triggers["workflow_dispatch"]["inputs"]["research"]
    assert research["default"] == "fixture" and research["options"] == ["fixture", "wikipedia"]
    build = next(s for s in document["jobs"]["build"]["steps"] if s.get("name") == "Forecast and build")
    assert build["env"]["RESEARCH"] == "${{ inputs.research }}" and '--research "$RESEARCH"' in build["run"]


def test_the_default_cost_caps_are_small():
    for name in DISPATCH_ONLY:
        _, triggers = load(name)
        assert float(triggers["workflow_dispatch"]["inputs"]["max_cost_usd"]["default"]) <= 0.25


def test_the_docs_do_not_claim_the_chain_alone_catches_a_rewrite():
    for name, text in tracked_text():
        if name.endswith(".md") and not name.startswith(("docs/history/", "now-notes/")):
            assert "CI fails if any earlier line changed" not in text, name
            assert "so changing, removing or reordering a line breaks the chain" not in text, name
