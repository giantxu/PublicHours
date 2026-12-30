"""A pending row is durable before the first server-side upload."""

import hashlib
import json
import sqlite3
from difflib import SequenceMatcher

from .excel import norm


def digest(*parts):
    return hashlib.sha256(
        json.dumps(parts, default=str, ensure_ascii=False).encode()
    ).hexdigest()


def fingerprint(files):
    def one(p):
        with p.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    return digest(sorted((p.name, one(p)) for p in files))


def key(lawyer, r):
    return digest(
        lawyer, r.day, r.project, norm(r.content), format(r.hours.normalize(), "f")
    )


class Ledger:
    def __init__(self, path, lawyer):
        self.lawyer = lawyer
        self.db = sqlite3.connect(path)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS entries (id TEXT PRIMARY KEY, state TEXT, files TEXT, slot TEXT, updated TEXT)"
        )

    def find(self, r):
        return self.db.execute(
            "SELECT state,files FROM entries WHERE id=?", (key(self.lawyer, r),)
        ).fetchone()

    def mark(self, r, state, files, slot):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO entries VALUES(?,?,?,?,CURRENT_TIMESTAMP)",
                (key(self.lawyer, r), state, files, slot),
            )

    def changed(self, r, slot):
        return self.db.execute(
            "SELECT 1 FROM entries WHERE slot=? AND id!=?", (slot, key(self.lawyer, r))
        ).fetchone()

    def close(self):
        self.db.close()


def reconcile(r, history):
    exact = [s for x, s in history if x.key == r.key]
    if len(exact) > 1:
        return "重复", f"IMS 有 {len(exact)} 条相同记录"
    if exact:
        return "已存在", exact[0]
    for x, status in history:
        if x.project != r.project:
            continue
        a, b = norm(x.content), norm(r.content)
        if a == b:
            return "差异", f"已有日期 {x.day}，工时 {x.hours}"
        if x.day == r.day and SequenceMatcher(None, a, b).ratio() >= 0.82:
            return "待核", f"同日相似描述，原工时 {x.hours}"
    return "未录入", ""


def classify(r, history, ledger, slot, files):
    state, detail = reconcile(r, history)
    saved = ledger.find(r)
    if saved and files != saved[1]:
        return "差异", "本地附件有变化，" + detail
    if state != "未录入":
        return state, detail
    if saved:
        return "待核", f"台账为{saved[0]}，列表未匹配，禁止重发"
    if ledger.changed(r, slot):
        return "待核", "此工作簿行曾处理，内容已有变化"
    return state, detail
