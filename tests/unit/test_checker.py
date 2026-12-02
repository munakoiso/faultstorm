"""Final reads must be validated independently for every configured node."""

import json

import pytest

from faultstorm.checker import check_consistency


def _check(tmp_path, events):
    operations_log = tmp_path / "operations.log"
    with operations_log.open("w") as stream:
        for event in events:
            stream.write(json.dumps(event) + "\n")
    return check_consistency(str(operations_log), ["db1", "db2"])


def test_last_successful_read_per_node_detects_loss(tmp_path):
    result = _check(tmp_path, [
        {"type": "invoke", "action": "add", "value": 1},
        {"type": "ok", "action": "add", "value": 1},
        {"type": "ok", "action": "read", "node": "db1", "value": [1]},
        {"type": "ok", "action": "read", "node": "db2", "value": [1]},
        {"type": "ok", "action": "read", "node": "db1", "value": []},
    ])

    assert not result.valid
    assert result.lost == {1}
    assert "Final reads differ" in result.errors


def test_earlier_replica_lag_does_not_fail_final_reads(tmp_path):
    result = _check(tmp_path, [
        {"type": "invoke", "action": "add", "value": 1},
        {"type": "ok", "action": "add", "value": 1},
        {"type": "ok", "action": "read", "node": "db1", "value": []},
        {"type": "ok", "action": "read", "node": "db2", "value": [1]},
        {"type": "ok", "action": "read", "node": "db1", "value": [1]},
    ])

    assert result.valid


def test_indeterminate_write_on_only_one_node_is_divergence(tmp_path):
    result = _check(tmp_path, [
        {"type": "invoke", "action": "add", "value": 1},
        {"type": "ok", "action": "add", "value": 1},
        {"type": "invoke", "action": "add", "value": 2},
        {"type": "ok", "action": "read", "node": "db1", "value": [1, 2]},
        {"type": "ok", "action": "read", "node": "db2", "value": [1]},
    ])

    assert not result.valid
    assert not result.lost
    assert not result.unexpected
    assert result.recovered == {2}
    assert "Final reads differ" in result.errors


def test_missing_node_read_fails_validation(tmp_path):
    result = _check(tmp_path, [
        {"type": "ok", "action": "read", "node": "db1", "value": []},
        {"type": "fail", "action": "read", "node": "db2", "error": "timeout"},
    ])

    assert not result.valid
    assert result.errors == "No successful reads from: db2"


def test_availability_interval_can_be_configured(tmp_path):
    operations_log = tmp_path / "operations.log"
    events = [
        {"type": "invoke", "action": "add", "value": 1, "timestamp": 0.0},
        {"type": "ok", "action": "add", "value": 1, "timestamp": 0.2},
        {"type": "invoke", "action": "add", "value": 2, "timestamp": 1.0},
        {"type": "ok", "action": "add", "value": 2, "timestamp": 1.2},
        {"type": "invoke", "action": "add", "value": 3, "timestamp": 2.0},
        {"type": "fail", "action": "add", "value": 3, "timestamp": 2.1},
        {"type": "ok", "action": "read", "node": "db1", "value": [1, 2]},
        {"type": "ok", "action": "read", "node": "db2", "value": [1, 2]},
    ]
    operations_log.write_text("".join(json.dumps(event) + "\n" for event in events))

    default = check_consistency(str(operations_log), ["db1", "db2"])
    one_second = check_consistency(str(operations_log), ["db1", "db2"], availability_interval=1.0)

    assert default.valid and one_second.valid
    assert default.write_availability == pytest.approx(0.1)
    assert one_second.write_availability == 1.0


@pytest.mark.parametrize("interval", [0, -1, float("inf"), float("nan")])
def test_availability_interval_must_be_positive_and_finite(tmp_path, interval):
    with pytest.raises(ValueError, match="availability_interval"):
        check_consistency(str(tmp_path / "operations.log"), availability_interval=interval)
