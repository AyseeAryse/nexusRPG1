"""Public snapshot of a replenishment window, not an attribution of past scarcity."""

ORIGINS = {"mars": "Марс", "moon": "Луна"}
REASONS = {
    "no_export_stock": "нет доступного экспортного запаса",
    "no_window": "нет доступного грузового окна",
    "protected_cash": "свободных средств на партию и фрахт не хватило",
    "covered": "целевой запас уже учтён на складе или в пути",
    "unavailable": "линия в этом окне не выставила доступного предложения",
    "not_allocated": "выделено меньше, чем допускала предварительная заявка",
}


def inbound_food(row):
    return row["cargo"] == "food" and row["from"] in ORIGINS and row["to"] == "belt"


def capture(m, limits_by_source, day, sent):
    rows = []
    for origin, q in limits_by_source.items():
        shipped = sum(r["qty"] for r in sent if r["origin"] == origin
                      and r["destination"] == "belt" and r["cargo"] == "food")
        if not q:
            codes = ["unavailable"]
        elif q["shortage"] <= 0:
            # Don't list a resource as a barrier if there was no additional order.
            codes = ["covered"]
        else:
            codes = [code for key, code in (
                ("available", "no_export_stock"), ("slot_lots", "no_window"),
                ("purchasable", "protected_cash"),
            ) if q[key] <= 0]
            if not codes and q["possible"] > shipped:
                codes = ["not_allocated"]
        rows.append({"origin": origin, "sent": shipped, "limits": codes})
    trips = [r for r in m["orders"] if r["destination"] == "belt" and r["cargo"] == "food"]
    return {
        "day": day - m["epoch"],
        "lanes": rows,
        "next_scheduled_arrival": min((r["due"] - m["epoch"] for r in trips), default=None),
    }


def lines(public):
    result = []
    for row in public["lanes"]:
        details = [REASONS[x] for x in row["limits"]]
        if row["sent"]:
            details.insert(0, f"отправлено партий: {row['sent']}")
        if details:
            result.append(f"Окно снабжения, день {public['day']}, {ORIGINS[row['origin']]}: "
                          + "; ".join(details) + ".")
    if public["next_scheduled_arrival"] is not None:
        result.append(f"По расписанию этого окна ближайшая партия ожидалась в день "
                      f"{public['next_scheduled_arrival']}; это не подтверждение приёмки.")
    return result
