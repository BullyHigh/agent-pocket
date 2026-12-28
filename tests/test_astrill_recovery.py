from unittest.mock import Mock

import pytest

from scripts import astrill_recovery as recovery


@pytest.mark.parametrize(
    "code, reachable", [(0, True), (6, False), (28, False), (35, False)]
)
def test_probe_distinguishes_http_from_connection_errors(monkeypatch, code, reachable):
    # curl must accept HTTP errors such as 401 and 429 as proof of reachability.
    run = Mock(return_value=Mock(returncode=code))
    monkeypatch.setattr(recovery.subprocess, "run", run)
    assert recovery.reachable(recovery.MODEL) is reachable


def test_certificate_error_is_inconclusive(monkeypatch):
    monkeypatch.setattr(
        recovery.subprocess, "run", Mock(return_value=Mock(returncode=60))
    )
    with pytest.raises(RuntimeError):
        recovery.reachable(recovery.MODEL)


@pytest.fixture
def host(monkeypatch):
    host = Mock()
    host.time.monotonic.return_value = 1000.0
    for name in ("time", "reachable", "vpn_off", "connect"):
        monkeypatch.setattr(recovery, name, getattr(host, name))
    return host


@pytest.mark.parametrize(
    "model,control,vpn_off,status",
    [
        ([True], True, [], "reachable"),
        ([False], True, [False], "vpn-present"),
        ([False], False, [True], "offline"),
        ([False, True], True, [True], "reachable"),
        ([False, False], True, [True, False], "vpn-present"),
    ],
)
def test_recheck_before_connecting(tmp_path, host, model, control, vpn_off, status):
    results = iter(model)
    host.reachable.side_effect = lambda url: (
        next(results) if url == recovery.MODEL else control
    )
    host.vpn_off.side_effect = vpn_off
    assert recovery.recover(tmp_path, host.notify) == status
    host.connect.assert_not_called()


@pytest.mark.parametrize(
    "vpn_off,reachable,status",
    [(False, True, "restored"), (False, False, "vpn-present"), (True, False, "failed")],
)
def test_check_after_connecting(tmp_path, host, vpn_off, reachable, status):
    host.reachable.side_effect = [False, True, False, reachable]
    host.vpn_off.side_effect = [True, True, vpn_off]
    assert recovery.recover(tmp_path, host.notify) == status
    host.connect.assert_called_once()
    host.notify.assert_any_call("connecting")


def test_cooldown_expires_and_allows_a_new_attempt(tmp_path, host):
    host.reachable.side_effect = lambda url: url == recovery.CONTROL
    host.vpn_off.return_value = True
    assert recovery.recover(tmp_path, host.notify) == "failed"
    host.time.monotonic.return_value += 299
    assert recovery.recover(tmp_path, host.notify) == "cooldown"
    host.connect.assert_called_once()
    host.time.monotonic.return_value += 2
    assert recovery.recover(tmp_path, host.notify) == "failed"
    assert host.connect.call_count == 2
