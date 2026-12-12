from .config import Settings
from .console import ConsoleIO
from .graph import RestaurantOrderAgent


def main() -> None:
    agent = RestaurantOrderAgent(Settings.from_env())
    print("Menu:\n" + agent.menu.as_text())
    final = agent.run(ConsoleIO())
    order = final["order"]
    print("\n--- Orders in this chat ---")
    for i, entry in enumerate(final["order_history"], 1):
        print(f"{i}. {entry['quantity']} x {entry['dish_name']} -> {entry['final_result']} ({entry['status']})")
    print("\n--- Last order state ---")
    print(f"Dish: {order['dish_name']} | Required: {order['required_quantity']} | "
          f"Available: {order['available_quantity']}")
    print(f"Status: {final['status']} | Final result: {final['final_result']}")
    print(f"Retries left -> order: {final['order_retries']}, cook: {final['cook_retries']}, "
          f"serve: {final['serve_retries']}")


if __name__ == "__main__":
    main()
