from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import load_workbook

from public_hours.__main__ import parse_rows, submit_batch
from public_hours.excel import check_files, export_matched, parse_date, path_at, read
from public_hours.files import prepare_files
from public_hours.ledger import Ledger, classify, reconcile

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "公益小时申报示例.xlsx"


def test_sample(tmp_path):
    rows, errors = read(SAMPLE)
    assert not errors and len(rows) == 3 and sum(r.hours for r in rows) == 4
    assert rows[0].day == rows[1].day
    assert parse_date("2026年3月12日") == date(2026, 3, 12)
    assert path_at(tmp_path, r"附件\a b.txt") == tmp_path.resolve() / "附件" / "a b.txt"
    selected, errors = read(SAMPLE, rows=parse_rows("7,8-10"), until=date(2026, 3, 12))
    assert selected == [rows[1]]
    files = prepare_files(rows[1], tmp_path)
    assert len(files) == 2 and all(f.read_bytes().startswith(b"%PDF") for f in files)


def test_matching_and_alias(tmp_path):
    book = load_workbook(SAMPLE)
    s = book.active
    s["C5"] = "案件编号"
    s["D5"] = "内容描述"
    s["D6"] = "【01】合同咨询"
    s["F6"] = None
    s["B7"] = "合计"
    s.delete_rows(8, 28)
    book.save(tmp_path / "in.xlsx")
    for name in [
        "20260312_01_证 明.txt",
        "20260312_01_证 明.pdf",
        "20260312_02_其他.pdf",
    ]:
        (tmp_path / name).write_text("sample", encoding="utf-8")
    a, errors = read(tmp_path / "in.xlsx", match=tmp_path)
    assert (
        not errors
        and len(a) == 1
        and len(a[0].files) == 1
        and a[0].files[0].suffix == ".pdf"
    )
    export_matched(tmp_path / "in.xlsx", tmp_path / "out.xlsx", a)
    assert read(tmp_path / "out.xlsx")[0] == a


@pytest.mark.parametrize(
    "cell,value",
    [
        ("C6", None),
        ("E6", 0),
        ("E6", "NaN"),
        ("E6", "=1+1"),
        ("F6", None),
        ("B6", "无日期"),
    ],
)
def test_invalid(tmp_path, cell, value):
    book = load_workbook(SAMPLE)
    book.active[cell] = value
    book.save(tmp_path / "bad.xlsx")
    assert read(tmp_path / "bad.xlsx", rows={6})[1]


def test_duplicates_and_state(tmp_path):
    rows, _ = read(SAMPLE)
    r = rows[0]
    with pytest.raises(ValueError):
        check_files(r.files * 2)
    history = [(r, "已审核")]
    assert reconcile(r, history) == ("已存在", "已审核")
    assert reconcile(replace(r, hours=Decimal("1")), history)[0] == "差异"
    assert reconcile(rows[1], history)[0] == "未录入"
    assert reconcile(r, history * 2)[0] == "重复"
    db = tmp_path / "l.db"
    l = Ledger(db, "demo")
    l.mark(r, "处理中", "sig", "slot")
    l.close()
    l = Ledger(db, "demo")
    assert classify(r, [], l, "slot", "sig")[0] == "待核"
    assert classify(r, history, l, "slot", "sig2")[0] == "差异"
    assert classify(rows[1], [], l, "slot", "sig")[0] == "待核"
    l.close()


def test_uncertain_never_resends(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    site = MagicMock()
    site.lawyer = "demo"
    site.history.return_value = []
    site.save.side_effect = TimeoutError()
    report = MagicMock()
    r = replace(read(SAMPLE)[0][0], project="TEST-001")
    ledger = Ledger(tmp_path / "test.db", site.lawyer)
    monkeypatch.setattr("builtins.input", lambda _: "确认申报 1")
    for _ in range(2):
        submit_batch(site, [r], SAMPLE, ledger, report, [], tmp_path, None)
    assert site.save.call_count == site.upload.call_count == 1
    assert report.add.call_args.args[1] == "待核"
    ledger.close()
