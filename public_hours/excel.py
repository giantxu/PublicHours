"""Typed Excel import and deterministic, local attachment matching."""

import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path, PureWindowsPath

from openpyxl import load_workbook

FIELDS = {
    "日期": ("申报日期", "工作日期"),
    "公益项目编号": ("案件编号", "项目编号", "公益案号"),
    "工作内容": ("内容描述", "工作事项"),
    "工作时间（小时）": (
        "工作时间",
        "工作小时",
        "工时",
        "工作时间(小时)",
        "工作小时数",
        "工作时间（h）",
    ),
    "支持文件路径": ("附件路径", "支持文件", "附件"),
}


def text(x):
    return "" if x is None else str(x).strip()


def norm(s):
    return " ".join(unicodedata.normalize("NFC", s).split())


def parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = re.sub(r"[/年月.]", "-", text(value)).rstrip("日")
    return datetime.strptime(s, "%Y-%m-%d" if "-" in s else "%Y%m%d").date()


def path_at(root, value):
    if os.name != "nt" and PureWindowsPath(value).drive:
        raise ValueError("请挂载共享目录并使用本机路径，或改用相对路径")
    return (root / Path(value.replace("\\", "/")).expanduser()).resolve()


@dataclass(frozen=True)
class Record:
    row: int
    day: date
    project: str
    content: str
    hours: Decimal
    files: tuple[Path, ...]

    @property
    def key(self):
        return (self.day, self.project, norm(self.content), self.hours)


def columns(ws):
    for row in ws.iter_rows(max_row=min(ws.max_row, 40)):
        found = {}
        for cell in row:
            for name, aliases in FIELDS.items():
                if text(cell.value) in (name, *aliases):
                    if name in found:
                        raise ValueError(f"重复表头 {name}")
                    found[name] = cell.column
        if len(found) >= 3:
            return row[0].row, found
    raise ValueError("前 40 行未找到申报表头")


def match_files(root, day, content):
    m = re.match(r"【(\d+)】", content)
    if not m:
        raise ValueError("自动匹配需要工作内容以【01】等序号开头")
    prefix = f"{day:%Y%m%d}_{int(m[1]):02d}_"
    paths = sorted(
        p.resolve() for p in root.iterdir() if p.is_file() and p.name.startswith(prefix)
    )
    paths = [
        p
        for p in paths
        if p.suffix.lower() != ".txt" or p.with_suffix(".pdf") not in paths
    ]
    if not paths:
        raise ValueError(f"无匹配附件 {prefix}")
    return tuple(paths)


def check_files(paths):
    if not paths:
        raise ValueError("支持文件路径为空")
    if len(paths) > 20:
        raise ValueError("超过单次 20 份附件")
    names = set()
    for p in paths:
        if not p.is_file():
            raise ValueError(f"找不到附件 {p}")
        name = norm(
            p.with_suffix(".pdf").name if p.suffix.lower() == ".txt" else p.name
        ).casefold()
        if name in names:
            raise ValueError(f"附件重名 {name}")
        names.add(name)
        if not 0 < p.stat().st_size <= 50 * 1024 * 1024:
            raise ValueError(f"附件为空或超过 50 MB {p.name}")


def read(
    path,
    *,
    since=None,
    until=None,
    rows=None,
    limit=None,
    match=None,
    verify=False,
    sheet=None,
):
    path = Path(path).resolve()
    book = load_workbook(path, data_only=False)
    ws = book[sheet] if sheet else book.active
    header, cols = columns(ws)
    missing = set(FIELDS) - set(cols)
    if verify or match:
        missing.discard("支持文件路径")
    if missing:
        raise ValueError("缺少列 " + ", ".join(sorted(missing)))
    result = []
    issues = []
    seen = {}
    for i in range(header + 1, ws.max_row + 1):
        if rows is not None and i not in rows:
            continue
        vals = [ws.cell(i, cols[k]).value if k in cols else None for k in FIELDS]
        d, p, c, h, files = map(text, vals)
        if not any((d, p, c, h, files)) or d in ("合计", "总计", "小计"):
            continue
        try:
            if any(ws.cell(i, j).data_type in ("f", "e") for j in cols.values()):
                raise ValueError("公式或错误值请先粘贴为值")
            day = parse_date(vals[0])
            if (since and day < since) or (until and day > until):
                continue
            for label, value in (
                ("公益项目编号", p),
                ("工作内容", c),
                ("日期", d),
                ("工作时间（小时）", h),
            ):
                if not value:
                    raise ValueError(
                        f"{ws.cell(i, cols[label]).coordinate} 缺少{label}"
                    )
            if not re.fullmatch(r"[\w.-]+", p):
                raise ValueError("项目编号含异常字符")
            hours = Decimal(h)
            if (
                not hours.is_finite()
                or not 0 < hours <= 24
                or hours != hours.quantize(Decimal("0.01"))
            ):
                raise ValueError("工时须大于0、不超过24，最多两位小数")
            paths = ()
            if not verify:
                if not files and match:
                    paths = match_files(Path(match), day, c)
                else:
                    paths = tuple(
                        path_at(path.parent, line.strip().strip('"'))
                        for line in files.splitlines()
                        if line.strip()
                    )
                check_files(paths)
            rec = Record(i, day, p, c, hours, paths)
            if rec.key in seen:
                raise ValueError(f"与第 {seen[rec.key]} 行重复")
            seen[rec.key] = i
            result.append(rec)
            if limit and len(result) >= limit:
                break
        except (OSError, ValueError, InvalidOperation) as ex:
            issues.append(
                f"第 {i} 行：{ex if not isinstance(ex, InvalidOperation) else '工时无效'}"
            )
    book.close()
    return result, issues


def export_matched(source, dest, records, sheet=None):
    book = load_workbook(source)
    ws = book[sheet] if sheet else book.active
    header, cols = columns(ws)
    column = cols.get("支持文件路径", ws.max_column + 1)
    ws.cell(header, column, "支持文件路径")
    ws.column_dimensions[ws.cell(header, column).column_letter].width = 62
    for r in records:

        def relative(p):
            try:
                return Path(os.path.relpath(p, Path(dest).resolve().parent)).as_posix()
            except ValueError:
                return str(p)

        cell = ws.cell(r.row, column)
        cell.value = "\n".join(map(relative, r.files))
        cell.data_type = "s"
        from openpyxl.styles import Alignment

        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.row_dimensions[r.row].height = max(
            ws.row_dimensions[r.row].height or 16, 28 * len(r.files)
        )
    with open(dest, "xb") as stream:
        book.save(stream)
    book.close()
