"""规则、检索边界与实际持久数据检查；真实HTTP另由run_http验证。"""
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from sqlalchemy import select
from core import (Audit, Error, Purchase, User, authenticate, create_purchase, database,
                  delete_batch, edit_purchase, login, owned)
from classroom_app import DeleteItem
from schemas import PurchaseCreate
from rag_lab import chunks, search


@pytest.fixture
def db(tmp_path):
    engine,factory=database(f"sqlite:///{tmp_path/'test.sqlite3'}")
    yield factory
    engine.dispose()


def purchase(s):
    user=s.get(User,"employee_a")
    body=PurchaseCreate.model_validate(json.loads((Path(__file__).resolve().parents[1]/"inputs/printer.json").read_text()))
    row=create_purchase(s,user,body);return user,body,row


@pytest.mark.parametrize("state",["DRAFT","CLOSED","CANCELLED","REJECTED","VOIDED"])
def test_deletable_states(db,state):
    with db.begin() as s:
        user,body,row=purchase(s);p=s.get(Purchase,row["id"]);p.status=state;s.flush()
        delete_batch(s,user,[DeleteItem(id=p.id,version=0)])
    with db() as s:
        assert s.get(Purchase,row["id"]).deleted
        assert s.scalar(select(Audit).where(Audit.action=="DELETE"))


@pytest.mark.parametrize("state",["APPROVING","APPROVED","VOID_PENDING","ORDERED","RECEIVED"])
def test_invalid_batch_rolls_back(db,state):
    with db.begin() as s:
        user,body,a=purchase(s);_,_,b=purchase(s);s.get(Purchase,b["id"]).status=state
    with pytest.raises(Error):
        with db.begin() as s:
            delete_batch(s,s.get(User,"employee_a"),[DeleteItem(id=a["id"],version=0),DeleteItem(id=b["id"],version=0)])
    with db() as s:assert not s.get(Purchase,a["id"]).deleted


def test_stale_version_and_owner(db):
    with db.begin() as s:
        user,body,row=purchase(s);edit_purchase(s,user,row["id"],0,body)
        with pytest.raises(Error):edit_purchase(s,user,row["id"],0,body)
        with pytest.raises(Error):owned(s,row["id"],s.get(User,"employee_b"))


def test_login_disabled_user(db):
    with db.begin() as s:
        response=login(s,"employee_a","ClassroomOnly2026!");s.flush()
        assert authenticate(s,response["access_token"]).id=="employee_a"
        s.get(User,"employee_a").active=False;s.flush()
        with pytest.raises(Error):authenticate(s,response["access_token"])


@pytest.mark.parametrize("size,overlap",[(10,0),(10,3),(96,24)])
def test_chunk_positions(size,overlap):
    text="采购用途不可空白。"*20
    rows=chunks(text,size,overlap)
    assert rows[0]["start"]==0 and rows[-1]["end"]==len(text)
    assert all(c["text"]==text[c["start"]:c["end"]] for c in rows)


def test_empty_scope_never_embeds(tmp_path,monkeypatch):
    import rag_lab
    index=tmp_path/"index.json"
    index.write_text(json.dumps({"profile":{"model":rag_lab.EMBED},"chunks":[
        {"source":"PRIVATE_B","owner":"employee_b","shared":False}]}))
    monkeypatch.setattr(rag_lab,"embed",lambda _:pytest.fail("不应向模型发送无授权数据"))
    assert search(index,"私人预算","employee_a",["PRIVATE_B"])==[]
    assert search(index,"采购用途","employee_a",[])==[]
