from store import label, price


def receipt():
    total = price(3, 4)
    return label("book"), total
