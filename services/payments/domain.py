def validate_charge(order):
    if not isinstance(order.get("amount"), int) or order["amount"] <= 0:
        raise ValueError("Amount must be positive integer centimes")
    return {
        "key": order["order_id"],
        "amount": order["amount"],
        "currency": "MAD",
        "mode": order["payment_mode"],
    }
