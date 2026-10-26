from datetime import datetime

from afip_arca_sync.config.profile import Profile
from afip_arca_sync.orchestration import runner


def test_run_step_succeeds_on_first_try():
    calls = []

    result = runner.run_step("PASO", lambda: calls.append(1))

    assert result.ok
    assert result.attempts == 1
    assert calls == [1]


def test_run_step_retries_and_eventually_succeeds(monkeypatch):
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: None)

    attempts = {"count": 0}

    def flaky():
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise RuntimeError("fallo transitorio")

    result = runner.run_step("PASO", flaky, retries=2, retry_delay_seconds=0.01)

    assert result.ok
    assert result.attempts == 2


def test_run_step_fails_after_exhausting_retries(monkeypatch):
    monkeypatch.setattr(runner.time, "sleep", lambda seconds: None)

    def always_fails():
        raise RuntimeError("nunca funciona")

    result = runner.run_step("PASO", always_fails, retries=1, retry_delay_seconds=0.01)

    assert not result.ok
    assert result.attempts == 2
    assert "nunca funciona" in result.error


def test_is_within_operating_hours():
    profile = Profile(name="Demo")
    profile.operating_hours = {"start_hour": 8, "end_hour": 18}

    assert runner.is_within_operating_hours(profile, now=datetime(2026, 1, 1, 10, 0))
    assert not runner.is_within_operating_hours(profile, now=datetime(2026, 1, 1, 22, 0))


def test_run_all_skips_outside_operating_hours(monkeypatch):
    profile = Profile(name="Demo")
    profile.operating_hours = {"start_hour": 8, "end_hour": 18}

    monkeypatch.setattr(runner, "is_within_operating_hours", lambda profile, now=None: False)

    summary = runner.run_all(profile)

    assert summary.skipped_outside_hours
    assert summary.steps == []


def test_run_all_stops_on_first_failing_step(monkeypatch):
    profile = Profile(name="Demo")
    monkeypatch.setattr(runner, "is_within_operating_hours", lambda profile, now=None: True)
    monkeypatch.setattr(runner, "send_google_chat_alert", lambda **kwargs: True)

    from afip_arca_sync.orchestration import cpe_steps, lpg_steps, padron_steps

    monkeypatch.setattr(cpe_steps, "run_sync_cpe_auto", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    called = {"padron": False}
    monkeypatch.setattr(padron_steps, "run_sync_padron_cuit_from_cp", lambda *a, **k: called.update(padron=True))

    summary = runner.run_all(profile)

    assert not summary.ok
    assert summary.steps[0].name == "SYNC_CPE_AUTO"
    assert not summary.steps[0].ok
    assert len(summary.steps) == 1
    assert called["padron"] is False


def test_run_all_runs_cert_steps_after_existing_ones(monkeypatch):
    profile = Profile(name="Demo")
    monkeypatch.setattr(runner, "is_within_operating_hours", lambda profile, now=None: True)

    from afip_arca_sync.orchestration import cert_steps, cpe_steps, lpg_steps, padron_steps

    for module, name in [
        (cpe_steps, "run_sync_cpe_auto"),
        (padron_steps, "run_sync_padron_cuit_from_cp"),
        (lpg_steps, "run_sync_lpg_web_auto"),
        (padron_steps, "run_sync_padron_cuit_from_lpg"),
        (lpg_steps, "run_update_lpg_lector"),
        (cert_steps, "run_sync_cert_auto"),
        (padron_steps, "run_sync_padron_cuit_from_cert"),
        (cert_steps, "run_update_cert_lector"),
        (cert_steps, "run_update_trazabilidad"),
    ]:
        monkeypatch.setattr(module, name, lambda *a, **k: None)

    summary = runner.run_all(profile)

    assert summary.ok
    assert [step.name for step in summary.steps] == [
        "SYNC_CPE_AUTO",
        "SYNC_PADRON_CUIT_FROM_CP",
        "SYNC_LPG_WEB_AUTO",
        "SYNC_PADRON_CUIT_FROM_LPG",
        "UPDATE_LPG_LECTOR",
        "SYNC_CERT_AUTO",
        "SYNC_PADRON_CUIT_FROM_CERT",
        "UPDATE_CERT_LECTOR",
        "UPDATE_TRAZABILIDAD",
    ]
