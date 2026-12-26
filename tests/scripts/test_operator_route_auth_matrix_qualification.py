import asyncio
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "operator_route_auth_matrix_qualification.py"

spec = importlib.util.spec_from_file_location(
    "operator_route_auth_matrix_qualification",
    MODULE_PATH,
)
assert spec is not None and spec.loader is not None
qualification = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = qualification
spec.loader.exec_module(qualification)


def test_parse_args_defaults(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["operator_route_auth_matrix_qualification.py"])
    args = qualification.parse_args()
    assert args.base_url == "http://localhost:8200"
    assert args.orchestrator_url == "http://localhost:8201"
    assert args.compose_file == "deploy/docker-compose.yaml"
    assert args.auth_modes == ["api_key", "hybrid", "oidc"]
    assert args.compose_reconfigure is True
    assert args.restore_initial_mode is True
    assert args.build_gateway is True
    assert args.output_file == "docs/evidence/operator_route_oidc_matrix_latest.json"
    assert args.history_file == "docs/evidence/operator_route_oidc_matrix_history.jsonl"
    # No default credential is allowed (Phase 0/1 hardening): empty unless
    # INTERNAL_SERVICE_API_KEY happens to be set in the environment this runs in.
    assert args.operator_api_key in {
        "",
        "bf99cac84f380d705e4fbde69ba980667255280aeff3750f0cf7b633ed30621e",
    }
    assert args.oidc_shared_secret == ""
    assert args.execute is False
    assert args.oidc_issuer_url == "http://operator-matrix-test"


def test_expected_status_matrix() -> None:
    assert qualification._expected_status("api_key", "no_auth") == 401
    assert qualification._expected_status("api_key", "api_key") == 200
    assert qualification._expected_status("api_key", "bearer_mutate") == 401
    assert qualification._expected_status("api_key", "bearer_observe") == 401
    assert qualification._expected_status("hybrid", "no_auth") == 401
    assert qualification._expected_status("hybrid", "api_key") == 200
    assert qualification._expected_status("hybrid", "bearer_mutate") == 403
    assert qualification._expected_status("hybrid", "bearer_observe") == 200
    assert qualification._expected_status("oidc", "no_auth") == 401
    assert qualification._expected_status("oidc", "api_key") == 401
    assert qualification._expected_status("oidc", "bearer_mutate") == 403
    assert qualification._expected_status("oidc", "bearer_observe") == 200


def test_headers_for_scenario_with_stubbed_bearer(monkeypatch) -> None:
    monkeypatch.setattr(qualification, "_encode_bearer_token", lambda **_: "test-token")
    api_key_headers = qualification._headers_for_scenario(
        scenario="api_key",
        operator_api_key="operator-key",
        shared_secret="secret",
        issuer="",
        audience="",
        required_role="mutate",
        operator_role="observe",
    )
    assert api_key_headers == {"x-api-key": "operator-key"}

    mutate_headers = qualification._headers_for_scenario(
        scenario="bearer_mutate",
        operator_api_key="operator-key",
        shared_secret="secret",
        issuer="",
        audience="",
        required_role="mutate",
        operator_role="observe",
    )
    assert mutate_headers == {"Authorization": "Bearer test-token"}


def test_gateway_env_for_mode_defaults(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["operator_route_auth_matrix_qualification.py"])
    args = qualification.parse_args()
    env = qualification._gateway_env_for_mode(args, "oidc")
    assert env["AUTH_MODE"] == "oidc"
    assert env["OIDC_ENFORCE_OPERATOR_ROUTES"] == "true"
    assert env["OIDC_OPERATOR_ROLE"] == "observe"


def _run(monkeypatch, tmp_path, *flags, exits=(), wrong=(), observed=None):
    """One run against a stack that only this test plays. Returns what it did and wrote."""
    calls: list[tuple[str, dict | None]] = []
    modes = iter(observed or [])
    answers = iter(exits)

    def command(parts, env_overrides=None, **_more):
        calls.append((" ".join(parts), env_overrides))
        code = next(answers, 0)
        return qualification.CommandResult(parts, code, True, None, None)

    async def mode(_client, *, base_url):
        return next(modes, None)

    async def ready(_client, *, ready_urls, timeout_seconds, poll_seconds):
        return qualification.ReadinessProbe(True, 1, 0.1, 200, None)

    async def probe(_client, *, base_url, endpoint, headers):
        scenario = headers["scenario"]
        if (mode_now[0], scenario) in wrong:
            return 500, None
        return qualification._expected_status(mode_now[0], scenario), None

    mode_now = [""]
    expected = qualification._expected_status

    def remember(auth_mode, scenario):
        mode_now[0] = auth_mode
        return expected(auth_mode, scenario)

    monkeypatch.setattr(qualification, "_run_command", command)
    monkeypatch.setattr(qualification, "_health_mode", mode)
    monkeypatch.setattr(qualification, "_wait_ready", ready)
    monkeypatch.setattr(qualification, "_probe_operator_route", probe)
    monkeypatch.setattr(qualification, "_expected_status", remember)
    monkeypatch.setattr(
        qualification, "_headers_for_scenario", lambda **kw: {"scenario": kw["scenario"]}
    )
    out, history = tmp_path / "out.json", tmp_path / "history.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        ["x", "--output-file", str(out), "--history-file", str(history), *flags],
    )
    code = asyncio.run(qualification.run(qualification.parse_args()))
    return code, json.loads(out.read_text()), calls, history.exists()


def test_a_dry_run_changes_nothing_and_gives_no_verdict(monkeypatch, tmp_path, capsys) -> None:
    code, report, calls, history = _run(monkeypatch, tmp_path, observed=["hybrid"])
    assert (code, report["pass"], report["dry_run"], calls, history) == (0, None, True, [], False)
    assert [step["step"] for step in report["compose_steps"]] == [
        "bootstrap",
        "configure-api_key",
        "configure-hybrid",
        "configure-oidc",
        "restore-hybrid",
    ]
    assert all(step["dry_run"] for step in report["compose_steps"])
    assert report["matrix_rows"][0] == {
        "auth_mode": "api_key",
        "dry_run": True,
        "ready": None,
        "health_auth_mode": None,
        "checks": [],
    }
    shown = capsys.readouterr().out
    assert "would run bootstrap command" in shown and "to AUTH_MODE=oidc" in shown
    assert "would restore api-gateway to AUTH_MODE=hybrid" in shown


def test_a_real_run_checks_every_mode_and_puts_the_first_one_back(monkeypatch, tmp_path) -> None:
    modes = ["hybrid", "api_key", "hybrid", "oidc"]
    code, report, calls, history = _run(monkeypatch, tmp_path, "--execute", observed=modes)
    assert (code, report["pass"], report["failure_reasons"], history) == (0, True, [], True)
    assert [env and env["AUTH_MODE"] for _command, env in calls] == [
        None,
        "api_key",
        "hybrid",
        "oidc",
        "hybrid",
    ]
    checks = len(qualification.OPERATOR_ENDPOINTS) * len(qualification.SCENARIOS)
    assert [len(row["checks"]) for row in report["matrix_rows"]] == [checks] * 3
    assert report["initial_health_auth_mode"] == "hybrid"
    first = report["matrix_rows"][0]["checks"][0]
    assert sorted(first) == [
        "endpoint",
        "error",
        "expected_status",
        "passed",
        "scenario",
        "status_code",
    ]


def test_each_failure_is_named_and_the_other_modes_go_on(monkeypatch, tmp_path) -> None:
    code, report, _calls, _history = _run(
        monkeypatch,
        tmp_path,
        "--execute",
        exits=[0, 3],
        wrong={("oidc", "no_auth")},
        observed=["hybrid", "api_key", "oidc"],
    )
    assert (code, report["pass"]) == (1, False)
    reasons = report["failure_reasons"]
    assert reasons[0] == "gateway reconfigure failed for mode=api_key (exit=3)"
    assert reasons[1] == "health auth_mode mismatch for mode=hybrid observed=api_key"
    assert len(reasons) == 2 + len(qualification.OPERATOR_ENDPOINTS)
    assert reasons[2].endswith("scenario=no_auth expected=401 observed=500")
    failed = report["matrix_rows"][0]
    assert failed["ready"]["last_error"] == "compose reconfigure failed" and failed["checks"] == []


def test_without_a_stack_nothing_is_checked(monkeypatch, tmp_path) -> None:
    code, report, calls, history = _run(monkeypatch, tmp_path, "--execute", exits=[7])
    assert (code, len(calls), history, report["matrix_rows"]) == (1, 1, False, [])
    assert report["failure_reasons"] == ["bootstrap command failed with exit code 7"]


def test_a_read_only_run_starts_nothing(monkeypatch, tmp_path) -> None:
    code, report, calls, _history = _run(
        monkeypatch, tmp_path, "--compose-reconfigure", "false", "--auth-modes", "hybrid"
    )
    assert (code, report["dry_run"], calls, report["compose_steps"]) == (0, False, [], [])
