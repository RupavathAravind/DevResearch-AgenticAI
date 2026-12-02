from shop.cart import Cart
from shop.receipt import render


def test_receipt():
    cart = Cart()
    cart.add("pen", 2.0, 3)
    cart.add("pad", 1.0, 20)
    assert render(cart).splitlines() == ["pen x3: 6.00", "pad x20: 18.00", "Total: 24.00"]
