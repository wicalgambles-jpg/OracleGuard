"""An example project-specific API with no built-in OracleGuard adapter."""

from scheduler import plan


def test_morning():
    assert plan(["pack", "label"], []) == ["pack", "label"]


def test_shipping():
    schedule = plan(["send", "pack"], [("pack", "send")])
    assert schedule == ["pack", "send"]
