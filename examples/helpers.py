"""Sample input for the scanner. No import of this file is necessary."""

from more_itertools import random_permutation


def shuffle(items):
    return random_permutation(items)


def keys_for(items):
    drawn = shuffle(items)
    return set(drawn)


def test_keys():
    # A duplicate is invisible to this comparison.
    assert keys_for(["cat", "dog"]) == {"cat", "dog"}


def test_counts():
    # Sorting preserves multiplicity.
    assert sorted(shuffle(["cat", "dog"])) == ["cat", "dog"]
