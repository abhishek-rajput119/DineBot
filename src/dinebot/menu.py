"""Restaurant menu: dish name -> available quantity."""

DEFAULT_MENU: dict[str, int] = {
    "Burger": 10,
    "Pizza": 20,
    "Momos": 4,
    "Pasta": 8,
    "Sandwich": 12,
    "French Fries": 15,
    "Paneer Tikka": 6,
    "Spring Rolls": 10,
    "Noodles": 7,
    "Manchurian": 5,
    "Dosa": 9,
    "Idli": 12,
    "Samosa": 20,
    "Garlic Bread": 8,
    "Cold Coffee": 10,
}


class Menu:
    def __init__(self, items: dict[str, int] | None = None) -> None:
        self._items = dict(items if items is not None else DEFAULT_MENU)
        self._lookup = {self._normalize(name): name for name in self._items}

    @staticmethod
    def _normalize(name: str) -> str:
        return " ".join(name.lower().split())

    def dish_names(self) -> list[str]:
        return list(self._items)

    def canonical_name(self, dish: str) -> str | None:
        """Return the menu's spelling of `dish`, or None if it isn't on the menu."""
        return self._lookup.get(self._normalize(dish))

    def available_quantity(self, dish: str) -> int:
        """Quantity in stock; 0 if the dish is not on the menu."""
        name = self.canonical_name(dish)
        return self._items[name] if name else 0

    def deduct(self, dish: str, quantity: int) -> None:
        """Remove served quantity from stock."""
        name = self.canonical_name(dish)
        if name:
            self._items[name] = max(self._items[name] - quantity, 0)

    def stock(self) -> dict[str, int]:
        """Copy of the current stock (dish -> quantity)."""
        return dict(self._items)

    def as_text(self) -> str:
        return "\n".join(f"- {name}: {qty}" for name, qty in self._items.items())
