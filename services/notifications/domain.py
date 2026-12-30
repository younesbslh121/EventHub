def message(kind, order):
    labels = {
        "OrderConfirmed": "Votre réservation est confirmée",
        "OrderCancelled": "Votre commande est annulée",
        "SendReminder": "Rappel : votre événement approche",
    }
    return {
        "to": order["email"],
        "subject": labels[kind],
        "text": labels[kind] + ". Référence : " + order["order_id"],
    }
