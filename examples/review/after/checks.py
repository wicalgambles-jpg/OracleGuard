import os

from store import tasks


def test_dispatch():
    assert tasks() == ["pack", "ship"]


def test_uploads():
    assert os.listdir("uploads") == ["first", "second"]
