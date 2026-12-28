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


def test_there_are_exactly_the_five_workflows():
    assert [w.name for w in WORKFLOWS] == [
        "ci.yml",
        "compare.yml",
        "forecastbench-build.yml",
        "metaculus-run.yml",
        "read-daily.yml",
    ]


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_a_workflow_that_could_post_starts_only_by_hand(name):
    _, triggers = load(name)
    assert list(triggers) == ["workflow_dispatch"]


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_dry_run_is_an_input_and_defaults_to_true(name):
    _, triggers = load(name)
    dry_run = triggers["workflow_dispatch"]["inputs"]["dry_run"]
    assert dry_run["type"] == "boolean" and dry_run["default"] is True


def test_only_the_daily_reading_has_a_schedule_and_nothing_runs_on_a_push_or_a_merge():
    for workflow in WORKFLOWS:
        _, triggers = load(workflow.name)
        assert not {"push", "pull_request_target", "workflow_run", "release"} & set(triggers), workflow.name
        if workflow.name != "read-daily.yml":
            assert "schedule" not in triggers and "cron" not in workflow.read_text("utf-8"), workflow.name


def test_the_daily_reading_holds_nothing_that_could_post_or_spend():
    """Ruling (Krish, 2026-12-28): a daily reading of public sources, no forecast posted, no paid model call."""
    document, triggers = load("read-daily.yml")
    text = (REPO / ".github" / "workflows" / "read-daily.yml").read_text("utf-8")
    assert triggers == {"schedule": [{"cron": "37 5 * * *"}], "workflow_dispatch": None}, "once a day, and no inputs"
    assert document["permissions"] == {"contents": "read"}
    assert document["concurrency"] == {"group": "read-daily", "cancel-in-progress": False}
    for word in ("secrets", "vars.", "github.token", "GITHUB_TOKEN", "GH_TOKEN", "ALLOW_", "FLEET", "METACULUS"):
        assert word not in text, word
    (job,) = document["jobs"].values()
    assert set(job) == {"runs-on", "timeout-minutes", "steps"}, "no permissions, environment or env of its own"
    assert not any("env" in step for step in job["steps"])
    runs = [step["run"] for step in job["steps"] if "run" in step]
    assert [run for run in runs if "forecast-bot" in run] == ["uv run forecast-bot read-daily"]
    assert not any(word in run for run in runs for word in ("git ", "gh ", "curl"))
    assert job["steps"][0]["with"]["persist-credentials"] is False
    kept = next(step for step in job["steps"] if "upload-artifact" in step.get("uses", ""))
    assert kept["if"] == "always()" and 14 <= kept["with"]["retention-days"] <= 30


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


# Ways a step can put a secret into the runner log, which is public. Each has a planted example below.
_DUMPS = [
    (r"\bprintenv\b", "printenv prints the environment"),
    (r"(?m)(^|[;&|(]|\bdo|\bthen)\s*env\s*($|[|>;&)])", "a bare env prints the environment"),
    (r"(?m)(^|[;&|(])\s*(export|declare|typeset)\s+-[a-z]*p\b", "export -p or declare -p prints the environment"),
    (r"(?m)(^|[;&|(])\s*(declare|typeset)\s+-x\s*($|[|>;&)])", "declare -x prints the exported variables"),
    (r"(?m)(^|[;&|(])\s*(set|export|compgen\s+-[ev])\s*($|[|>;&)])", "a bare set or export prints every variable"),
    (r"/proc/[^\s/]+/environ", "reading a process's environment"),
]
_TRACES = [
    (r"\bset\s+-[a-wyzA-Z]*x", "set -x echoes each command with its values"),
    (r"\bset\s+-o\s+xtrace", "set -o xtrace echoes each command with its values"),
    (r"\b(bash|sh|dash|zsh)\s+(-[a-zA-Z]+\s+)*-[a-wyzA-Z]*x\b", "a shell started with -x echoes each command"),
]
_PRINTERS = r"\b(echo|printf|print|cat|tee|logger|jq|base64|xxd|od|hexdump|rev)\b"
_SECRET_SHAPED = r"TOKEN|BEARER|SECRET|PASSWORD|API_?KEY|CREDENTIAL"
_WHOLE_CONTEXT = r"(?i)tojson\s*\(\s*(secrets|env|github)\s*\)|\bsecrets\s*\[|\bsecrets\.\*"


def _holds_a_secret(value):
    return isinstance(value, str) and bool(re.search(r"\$\{\{[^}]*\b(secrets\.|github\.token)", value))


def secret_printing_faults(text):
    """Every way the workflow in `text` could print a secret, as plain sentences. An empty list is a pass."""
    document = yaml.safe_load(text)
    faults = []
    if re.search(_WHOLE_CONTEXT, text):
        faults.append("a whole context that holds secrets is turned to text")
    if re.search(r"ACTIONS_(STEP|RUNNER)_DEBUG", text):
        faults.append("debug logging is switched on in the file")
    workflow_env = document.get("env") or {}
    for job_name, job in (document.get("jobs") or {}).items():
        job_env = job.get("env") or {}
        for step in job.get("steps") or []:
            where = f"{job_name} / {step.get('name', step.get('uses', 'a step'))}"
            env = {**workflow_env, **job_env, **(step.get("env") or {})}
            secret_names = {name for name, value in env.items() if _holds_a_secret(value)}
            run = step.get("run", "")
            shell = step.get("shell", "") + " " + str((job.get("defaults") or {}).get("run", {}).get("shell", ""))
            if "${{ secrets." in run or re.search(r"\$\{\{\s*(secrets\.|github\.token)", run):
                faults.append(f"{where}: a secret is pasted into the script")
            for pattern, why in _DUMPS:
                if re.search(pattern, run):
                    faults.append(f"{where}: {why}")
            for pattern, why in _TRACES:
                if re.search(pattern, run) or re.search(pattern, shell):
                    faults.append(f"{where}: {why}" + (", in a step that holds a secret" if secret_names else ""))
            for line in run.splitlines():
                names = set(re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", line))
                named = {n for n in names if n in secret_names or re.search(_SECRET_SHAPED, n)}
                if named and re.search(_PRINTERS, line):
                    faults.append(f"{where}: prints {sorted(named)}")
                if named and re.search(r"(>>?|\btee\b)[^\n]*\$\{?GITHUB_(OUTPUT|ENV|STEP_SUMMARY|STATE)", line):
                    faults.append(f"{where}: writes {sorted(named)} where a later step or the summary shows it")
    return faults


def test_no_workflow_prints_a_secret():
    for workflow in WORKFLOWS:
        text = workflow.read_text("utf-8")
        assert secret_printing_faults(text) == [], workflow.name
        assert not re.search(r"echo[^\n]*(TOKEN|BEARER|secrets\.)", text), workflow.name
        assert "set -x" not in text


def _workflow_with(run, env="FLEET_MODEL_TOKEN: ${{ secrets.FLEET_MODEL_TOKEN }}", extra=""):
    script = "\n".join("          " + line for line in run.splitlines())
    return (
        "on: workflow_dispatch\njobs:\n  forecast:\n    runs-on: ubuntu-latest\n    steps:\n"
        f"      - name: Forecast\n        env:\n          {env}\n{extra}        run: |\n{script}\n"
    )


@pytest.mark.parametrize(
    "run",
    [
        'echo "$FLEET_MODEL_TOKEN"',
        "echo token is ${METACULUS_TOKEN}",
        "printenv",
        "printenv FLEET_MODEL_TOKEN",
        "env",
        "env | sort",
        "uv sync && env > env.txt",
        "export -p",
        "declare -p",
        "declare -x",
        "set",
        "set | grep TOKEN",
        "cat /proc/self/environ",
        'cat <<< "$FLEET_MODEL_TOKEN"',
        "printf '%s' \"$FLEET_MODEL_TOKEN\" | base64",
        'echo "token=$FLEET_MODEL_TOKEN" >> "$GITHUB_OUTPUT"',
        "echo '${{ toJSON(secrets) }}'",
        "cat <<'EOF'\n${{ toJson(secrets) }}\nEOF",
        "echo '${{ toJSON(env) }}'",
        'curl -H "Authorization: Bearer ${{ secrets.FLEET_MODEL_TOKEN }}" https://example.invalid',
        "set -x\nuv run forecast-bot metaculus",
        "set -euxo pipefail\nuv run forecast-bot metaculus",
        "set -o xtrace\nuv run forecast-bot metaculus",
        "bash -x scripts/run.sh",
        "bash -e -x scripts/run.sh",
    ],
)
def test_the_secret_printing_check_catches_each_way_of_printing_one(run):
    assert secret_printing_faults(_workflow_with(run)), run


def test_the_secret_printing_check_sees_a_trace_set_by_the_steps_shell_and_a_secret_under_another_name():
    assert secret_printing_faults(_workflow_with("uv run forecast-bot metaculus", extra="        shell: bash -x {0}\n"))
    renamed = _workflow_with('echo "$CALLER_PASS"', env="CALLER_PASS: ${{ secrets.FLEET_MODEL_TOKEN }}")
    assert secret_printing_faults(renamed), "the variable's name hides nothing: its value comes from secrets"
    gh = _workflow_with('echo "$GH"', env="GH: ${{ github.token }}")
    assert secret_printing_faults(gh)


@pytest.mark.parametrize(
    "run",
    [
        'uv run forecast-bot metaculus --dry-run "$DRY_RUN" --max-questions "$MAX_QUESTIONS"',
        'set -- --question-set "out/question-sets/$QUESTION_SET" --max-questions "$MAX_QUESTIONS"\nset -euo pipefail',
        'echo "No real forecast was written. Nothing to record."',
        'if [ -z "$FLEET_MODEL_TOKEN" ]; then exit 2; fi',
        "uv run --env-file none forecast-bot ledger verify",
    ],
)
def test_the_secret_printing_check_leaves_an_honest_step_alone(run):
    assert secret_printing_faults(_workflow_with(run)) == [], run


def test_no_provider_key_is_a_path_anywhere_in_code_or_workflows():
    for name, text in tracked_text():
        if name.startswith(("src/", ".github/")):
            for key in PROVIDER_KEYS:
                assert key not in text, f"{name} names {key}"


def test_the_only_secrets_the_workflows_read_are_the_two_named_ones():
    found = set()
    for workflow in WORKFLOWS:
        found |= set(re.findall(r"secrets\.([A-Z_]+)", workflow.read_text("utf-8")))
    assert found == {"METACULUS_TOKEN", "FLEET_MODEL_TOKEN"}


def test_the_fleet_token_and_caller_go_by_their_registered_names_everywhere():
    """The secret is FLEET_MODEL_TOKEN and the caller is forecasting-bot. No earlier name is left to set by mistake."""
    old = ["FORECAST_BOT_FLEET_" + "BEARER", "FORECAST_BOT_FLEET_" + "CALLER", "SECRET_FLEET_" + "BEARER"]
    for name, text in tracked_text():
        if name.startswith(("docs/history/", "now-notes/")):
            continue
        for gone in old:
            assert gone not in text, f"{name} still names {gone}"


@pytest.mark.parametrize("name", DISPATCH_ONLY)
def test_paid_model_calls_need_their_own_variable_which_no_workflow_sets_for_itself(name):
    document, triggers = load(name)
    text = (REPO / ".github" / "workflows" / name).read_text("utf-8")
    first = next(job for key, job in document["jobs"].items() if key != "record")
    run_step = next(s for s in first["steps"] if "ALLOW_REAL_SUBMISSION" in s.get("env", {}))
    assert run_step["env"]["ALLOW_PAID_MODEL_CALLS"] == "${{ vars.ALLOW_PAID_MODEL_CALLS }}"
    assert text.count("ALLOW_PAID_MODEL_CALLS:") == 1, "set in one place, from the repository's variables only"
    assert not re.search(r"ALLOW_PAID_MODEL_CALLS['\"]?\s*[:=]\s*['\"]?true", text), "never hard-coded"
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert not [key for key in inputs if "paid" in key.lower()], "not an input someone can tick on a run"
    assert triggers["workflow_dispatch"]["inputs"]["model_route"]["default"] == "fixture"


def test_the_comparison_starts_by_hand_cannot_post_or_write_and_needs_the_spending_switch():
    document, triggers = load("compare.yml")
    text = (REPO / ".github" / "workflows" / "compare.yml").read_text("utf-8")
    assert list(triggers) == ["workflow_dispatch"] and list(document["jobs"]) == ["compare"]
    assert document["permissions"] == {"contents": "read"} and "permissions" not in document["jobs"]["compare"]
    assert "ALLOW_REAL_SUBMISSION" not in text and "dry-run" not in text, "it has no posting switch to get wrong"
    step = next(s for s in document["jobs"]["compare"]["steps"] if s.get("name") == "Compare")
    assert step["env"]["ALLOW_PAID_MODEL_CALLS"] == "${{ vars.ALLOW_PAID_MODEL_CALLS }}"
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert inputs["model_route"]["default"] == "fixture" and float(inputs["max_cost_usd"]["default"]) <= 0.25
    assert document["concurrency"]["group"] == load("metaculus-run.yml")[0]["concurrency"]["group"]
    assert "${{ inputs." not in step["run"]


def test_every_action_is_pinned_to_a_full_commit_sha_with_its_tag_in_a_comment():
    used = []
    for workflow in WORKFLOWS:
        for line in workflow.read_text("utf-8").splitlines():
            if re.match(r"\s*(- )?uses:", line):
                used.append((workflow.name, line.strip()))
                assert re.search(r"uses: [\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+(\.\d+)*$", line), (workflow.name, line)
    assert len(used) >= 16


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
