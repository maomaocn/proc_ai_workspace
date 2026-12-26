"""学生预算练习的完整答案，覆盖正例、类型、非有限值和小数精度。"""
from decimal import Decimal, InvalidOperation


def calculate_budget(quantity: int, unit_price: str) -> str:
    if type(quantity) is not int or quantity <= 0:
        # bool 是 int 的子类，所以这里显式检查 type，不能接受 True。
        raise ValueError("数量必须是正整数")
    if not isinstance(unit_price, str):
        raise ValueError("单价须以十进制文本提供")
    try:
        price = Decimal(unit_price)
    except InvalidOperation as exc:
        raise ValueError("单价不是十进制金额") from exc
    if not price.is_finite() or price <= 0:
        raise ValueError("单价必须是有限正数")
    if price.as_tuple().exponent < -2:
        raise ValueError("单价最多两位小数")
    if price > Decimal("999999999999.99") or quantity > 100_000:
        raise ValueError("超过课堂范围")
    total = price * quantity
    if total > Decimal("999999999999.99"):
        raise ValueError("总预算超过课堂范围")
    return f"{total:.2f}"
