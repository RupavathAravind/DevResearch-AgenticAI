from shop.pricing import line_total


class Cart:
    def __init__(self):
        self.items: list[tuple[str, float, int]] = []

    def add(self, name: str, price: float, quantity: int = 1) -> None:
        self.items.append((name, price, quantity))

    def total(self) -> float:
        return round(sum(line_total(p, q) for _, p, q in self.items), 2)
