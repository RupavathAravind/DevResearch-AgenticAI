from shop.cart import Cart


def render(cart: Cart) -> str:
    lines = [f"{name} x{quantity}" for name, _, quantity in cart.items]
    lines.append(f"Total: {cart.total()}")
    return "\n".join(lines)
