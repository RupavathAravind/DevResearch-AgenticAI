import pytest
from shop.cart import Cart


@pytest.mark.parametrize("price,quantity", [(1.0, 0), (1.0, -2), (-1.0, 1)])
def test_invalid(price, quantity):
    with pytest.raises(ValueError):
        Cart().add("x", price, quantity)


def test_free_item_allowed():
    cart = Cart()
    cart.add("x", 0.0, 1)
    assert cart.total() == 0
