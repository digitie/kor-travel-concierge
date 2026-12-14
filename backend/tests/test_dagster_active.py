"""활성 조회 실패는 해당 작업에만 적용하고 예외 본문을 노출하지 않는다."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from kortravelcommon.deadline import DeadlineExceeded
from ktc.dagster import runtime as rt


def test_active_timeout_holds_one_job_and_rechecks_location():
    context = SimpleNamespace(instance=Mock(), log=Mock())
    context.instance.get_runs.return_value = []
    with patch("kortravelcommon.dagster_active.call_with_deadline") as bounded:
        bounded.side_effect = DeadlineExceeded("private")
        assert rt.active(context, "concierge_batch")
        assert bounded.call_args.kwargs == {"timeout_seconds": 5}
    context.log.warning.assert_called_once_with(
        "활성 metadata UNKNOWN(job=%s, %s)", "concierge_batch", "DeadlineExceeded"
    )
    with patch.object(rt, "location", return_value="here") as location:
        assert not rt.active(context, "concierge_interactive")
        assert not rt.active(context, "concierge_batch")
        assert location.call_count == 2
    assert [
        c.kwargs["filters"].job_name for c in context.instance.get_runs.call_args_list
    ] == [
        "concierge_interactive",
        "concierge_batch",
    ]
