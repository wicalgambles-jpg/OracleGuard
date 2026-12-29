from graphlib import TopologicalSorter


def label(item):
    return item


def price(units, rate=1):
    return units * rate


def tasks():
    queue = TopologicalSorter({"ship": ["pack"]})
    return list(queue.static_order())
