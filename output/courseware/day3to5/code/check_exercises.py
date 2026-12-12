import argparse
import importlib
import sys


def run(day, answer):
    module=importlib.import_module("answers.rules" if answer else "student_rules")
    count=0
    if day==3:
        for s in ["DRAFT","CLOSED","CANCELLED","REJECTED","VOIDED","APPROVING","APPROVED","VOID_PENDING","ORDERED"]:
            assert module.can_delete(s)==(s in {"DRAFT","CLOSED","CANCELLED","REJECTED","VOIDED"}),s
            count+=1
    elif day==4:
        rows=[{"id":"A","source":"S1","owner":"employee_a","shared":False},
              {"id":"B","source":"S2","owner":"employee_b","shared":False},
              {"id":"C","source":"S3","owner":"admin","shared":True}]
        for selected,expected in [([],[]),(["S1"],["A"]),(["S2"],[]),(["S3"],["C"]),(["S1","S2","S3"],["A","C"])]:
            assert [c["id"] for c in module.visible(rows,"employee_a",selected)]==expected
            count+=1
    else:
        for n,expected in [(0,"APPROVED"),(1,"APPROVING"),(2,"APPROVING")]:
            assert module.after_approval(n)==expected;count+=1
        for n in [-1,True,"1"]:
            try:module.after_approval(n)
            except ValueError:count+=1
            else:raise AssertionError(f"非法输入未拒绝：{n!r}")
    print(f"第{day}天 {'参考答案' if answer else '学生函数'}：{count}/{count} 通过")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--day",type=int,choices=[3,4,5],required=True)
    p.add_argument("--answer",action="store_true");a=p.parse_args()
    try:run(a.day,a.answer)
    except Exception as exc:
        print(f"练习未通过：{exc}\n解释器：{sys.executable}",file=sys.stderr);raise SystemExit(1)
