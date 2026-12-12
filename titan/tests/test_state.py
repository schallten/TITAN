import main


def test_can_change_status_pending_to_queued():
    assert main.can_change_status("pending", "queued") is True


def test_can_change_status_pending_to_cancelled():
    assert main.can_change_status("pending", "cancelled") is True


def test_can_change_status_running_to_completed():
    assert main.can_change_status("running", "completed") is True


def test_cannot_change_status_completed_to_running():
    assert main.can_change_status("completed", "running") is False


def test_cannot_change_status_cancelled_to_running():
    assert main.can_change_status("cancelled", "running") is False
