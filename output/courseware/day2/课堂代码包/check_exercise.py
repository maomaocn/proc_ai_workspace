"""运行 student_budget.py 或参考答案；失败时给出同解释器安装信息。"""
import argparse
import importlib.util
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--answer", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    path = root / ("answers/budget.py" if args.answer else "student_budget.py")
    spec = importlib.util.spec_from_file_location("exercise_solution", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cases = [
        (10, "3500.00", "35000.00"), (12, "2800.00", "33600.00"),
        (3, "0.10", "0.30"), (0, "3500.00", None),
        (True, "3500.00", None), (2, "NaN", None),
        (2, "1.001", None), (2, "-1.00", None),
    ]
    passed = 0
    for qty, price, expected in cases:
        try:
            actual = module.calculate_budget(qty, price)
            ok = expected is not None and actual == expected
        except ValueError:
            ok = expected is None
        except NotImplementedError as exc:
            print(str(exc)); print("先修改 student_budget.py；或 python check_exercise.py --answer 查看答案验证")
            return 2
        print(f"{'PASS' if ok else 'FAIL'} quantity={qty!r}, price={price!r}, expected={expected!r}")
        passed += ok
    print(f"预算练习：{passed}/{len(cases)} 通过；解释器：{sys.executable}")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
