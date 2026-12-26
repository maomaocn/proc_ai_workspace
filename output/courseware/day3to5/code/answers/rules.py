def can_delete(status):
    return status in {"DRAFT", "CLOSED", "CANCELLED", "REJECTED", "VOIDED"}


def visible(chunks, user, selected):
    return [c for c in chunks if c["source"] in selected and (c["owner"]==user or c["shared"])]


def after_approval(remaining):
    if type(remaining) is not int or remaining<0:raise ValueError("需要非负整数")
    return "APPROVING" if remaining else "APPROVED"
