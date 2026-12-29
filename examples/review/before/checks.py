from store import tasks


def test_dispatch():
    assert tasks() == ["pack", "ship"]
