from graphlib import TopologicalSorter


def label(item, lane):
    return lane + "/" + item


def price(units, extra=0, rate=1):
    return units * rate + extra


def tasks():
    queue = TopologicalSorter({"ship": ["seal"], "seal": ["pack"]})
    return list(queue.static_order())
