BULK_QUANTITY = 10
BULK_DISCOUNT = 0.1


def line_total(price: float, quantity: int) -> float:
    total = price * quantity
    if quantity > BULK_QUANTITY:
        total -= total * BULK_DISCOUNT
    return round(total, 2)
