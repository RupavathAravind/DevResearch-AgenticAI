from shop.pricing import line_total


def test_discount_starts_at_ten():
    assert line_total(1.0, 10) == 9.0
    assert line_total(1.0, 9) == 9.0
    assert line_total(1.0, 11) == 9.9
