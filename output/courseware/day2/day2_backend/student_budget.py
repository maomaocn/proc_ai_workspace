"""学生起步文件：只完成此函数，不需要修改服务器或主项目。"""
from decimal import Decimal


def calculate_budget(quantity: int, unit_price: str) -> str:
    """数量为正整数，单价为有限、正数、最多两位小数；返回两位小数的元。

    例如 calculate_budget(12, "2800.00") 应返回 "33600.00"。
    不合法时抛 ValueError；用 Decimal，不用 float。
    """
    # TODO：先校验 quantity，再读取单价，最后计算并格式化。
    raise NotImplementedError("练习起点：请完成预算计算；完整答案在 answers/budget.py")
