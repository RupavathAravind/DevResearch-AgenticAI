from shop.cart import Cart


def test_total():
    cart = Cart()
    cart.add("pen", 2.0, 3)
    assert cart.total() == 6.0
