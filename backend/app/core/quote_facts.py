def available_quantity(inventory_quantity: int, evidence: dict | None) -> int:
    """Reviewed supplier quantity limits availability and never enlarges directory inventory."""
    declared = (evidence or {}).get("available_qty")
    if type(declared) is int and declared >= 0:
        return min(inventory_quantity, declared)
    return inventory_quantity
