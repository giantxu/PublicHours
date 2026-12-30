"""Command line and double-click menu."""

import argparse
import json
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from filelock import FileLock, Timeout

from .excel import export_matched, read
from .files import prepare_files
from .ims import IMS
from .ledger import Ledger, classify, digest, fingerprint, reconcile
from .login import HOME, config, session, setup

ROOT = Path(__file__).resolve().parents[1]
MODES = ["check", "dry-run", "submit", "verify", "resume", "login", "setup"]


def options():
    p = argparse.ArgumentParser(description="从 Excel 核对并申报 IMS 公益小时")
    p.add_argument("file", nargs="?", type=Path)
    group = p.add_mutually_exclusive_group()
    for action in MODES:
        group.add_argument(
            "--" + action, dest="mode", action="store_const", const=action
        )
    for flag in ("since", "until"):
        p.add_argument("--" + flag, type=date.fromisoformat)
    for flag in ("config", "match", "export"):
        p.add_argument("--" + flag, type=Path)
    p.add_argument("--sheet")
    p.add_argument("--rows", help="Excel 行号，例如 6,8-10")
    p.add_argument("--limit", type=int)
    p.add_argument("--headless", action="store_true")
    p.add_argument("--fresh-login", action="store_true")
    args = p.parse_args()
    if not args.mode and not args.file:
        print(
            "PublicHours  公益小时申报\n1 预检查   2 模拟填报   3 正式填报   4 核对历史\n5 继续录入   6 登录   7 配置系统凭据   0 退出"
        )
        choice = input("选择操作：").strip()
        if choice == "0":
            sys.exit(0)
        if choice not in list("1234567"):
            p.error("选项无效")
        args.mode = MODES[int(choice) - 1]
    args.mode = args.mode or "check"
    if args.limit is not None and args.limit < 1:
        p.error("limit 必须为正整数")
    if args.since and args.until and args.since > args.until:
        p.error("日期范围无效")
    if args.export and (
        args.mode != "check"
        or not args.match
        or any([args.since, args.until, args.limit, args.rows])
    ):
        p.error("导出副本只适用于全表 --check --match")
    return args


def parse_rows(spec):
    if not spec:
        return None
    out = set()
    for part in spec.split(","):
        start, _, end = part.partition("-")
        a, b = int(start), int(end or start)
        if not 1 <= a <= b <= 1048576:
            raise ValueError("行号范围无效")
        out.update(range(a, b + 1))
    return out


def source(path):
    if path:
        return path.resolve()
    paths = sorted(
        (ROOT / "PublicEntries").glob("*.xlsx"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    paths = [p for p in paths if not p.name.startswith(("~$", "."))]
    if not paths:
        raise ValueError("请将 Excel 放入 PublicEntries 或提供路径")
    if len(paths) == 1:
        return paths[0]
    for i, f in enumerate(paths, 1):
        print(i, f.name)
    n = int(input("请选择文件序号："))
    if not 1 <= n <= len(paths):
        raise ValueError("文件序号无效")
    return paths[n - 1]


def summary(records, show_files=True):
    def totals(items):
        return f"{len(items)} 行，{sum(r.hours for r in items)} 小时" + (
            f"，{sum(len(r.files) for r in items)} 份附件" if show_files else ""
        )

    print("共", totals(records))
    for k in sorted({r.project for r in records}):
        print(k, totals([r for r in records if r.project == k]))
    for day in sorted({r.day for r in records}):
        print(day, sum(r.hours for r in records if r.day == day), "小时")


class Report:
    def __init__(self, mode):
        self.path = (
            HOME
            / "reports"
            / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + mode + ".jsonl")
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.count = Counter()
        print("本地报告", self.path)

    def add(self, r, status, detail=""):
        print(
            f"第 {r.row} 行 {r.day} {r.project} {r.hours}h {status} {detail}",
            flush=True,
        )
        self.count[status] += 1
        item = dict(
            row=r.row,
            date=str(r.day),
            project=r.project,
            hours=str(r.hours),
            status=status,
            detail=detail,
            attachments=[f.name for f in r.files],
        )
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")


def submit_batch(site, records, path, ledger, report, history, tmp, sheet):
    planned = []
    for r in records:
        slot = digest(site.lawyer, str(path), sheet, r.row)
        sig = fingerprint(r.files)
        state, note = classify(r, history, ledger, slot, sig)
        if state != "未录入":
            report.add(r, state, note)
            continue
        if r.project.startswith("DEMO-"):
            raise ValueError("示例项目禁止提交")
        files = prepare_files(r, tmp)
        planned.append((r, slot, sig, files))
    if not planned:
        return
    print("填报律师", site.lawyer, "待保存明细")
    for r, _, _, files in planned:
        print(r.row, r.day, r.project, r.hours, r.content)
        for src, f in zip(r.files, files):
            print(" ", src, "→", f.name)
    summary([t[0] for t in planned])
    print(
        "本批将逐项上传并保存，勾选 IMS 的真实性及资料留存承诺，承诺书由事务所电子存档。"
    )
    pledge = site.pledge()
    print(pledge)
    phrase = f"确认申报 {len(planned)}"
    if (
        input(f"认可所示明细、附件及承诺请输入「{phrase}」，其他输入取消：").strip()
        != phrase
    ):
        raise ValueError("已取消，未上传或保存")
    used = defaultdict(int)
    history = site.history()
    for x, _ in history:
        used[x.day] += x.hours
    for r, slot, sig, files in planned:
        state, note = classify(r, history, ledger, slot, sig)
        if state != "未录入":
            report.add(r, state, note)
            continue
        try:
            if sig != fingerprint(r.files):
                raise ValueError("确认后附件已变化")
            title = site.fill(r, used[r.day])
            if site.pledge(current=True) != pledge:
                raise ValueError("承诺书内容发生变化")
        except Exception as exc:
            report.add(r, "填表失败", reason(exc))
            continue
        ledger.mark(r, "处理中", sig, slot)
        try:
            site.upload(files)
            site.save(r, files)
        except Exception as exc:
            try:
                state, note = reconcile(r, site.history())
            except Exception:
                state, note = "待核", ""
            if state != "已存在":
                report.add(r, "待核", "上传或保存结果不明，已暂停。" + reason(exc))
                break
        ledger.mark(r, "已保存", sig, slot)
        used[r.day] += r.hours
        history.append((r, "已保存"))
        report.add(r, "已保存", title)


def reason(exc):
    return (
        str(exc)[:220]
        if isinstance(exc, (ValueError, RuntimeError, OSError))
        else type(exc).__name__ + "，请核对页面加载及字段状态"
    )


def run(args):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.mode == "setup":
        setup()
        return 0
    if args.mode == "login":
        with session(config(args.config), args.headless, args.fresh_login) as p:
            print("当前律师", IMS(p, config(args.config), args.headless).lawyer)
        return 0
    path = source(args.file)
    print("工作簿", path)
    report = Report(args.mode)
    try:
        records, issues = read(
            path,
            since=args.since,
            until=args.until,
            limit=args.limit,
            rows=parse_rows(args.rows),
            match=args.match,
            verify=args.mode == "verify",
            sheet=args.sheet,
        )
    except (OSError, ValueError, KeyError) as ex:
        report.path.write_text(
            json.dumps({"error": reason(ex)}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        raise
    if issues:
        print("仅有效行小计，存在异常行")
    summary(records, args.mode != "verify")
    if issues:
        for message in issues:
            print(message)
        report.path.write_text(
            "".join(
                json.dumps({"error": s}, ensure_ascii=False) + "\n" for s in issues
            ),
            encoding="utf-8",
        )
        raise ValueError("预检查失败，未发起填报")
    if not records:
        raise ValueError("所选范围无数据")
    if args.mode == "check":
        for r in records:
            report.add(r, "通过")
        if args.export:
            export_matched(path, args.export, records, args.sheet)
            print("已生成", args.export)
        return 0
    cfg = config(args.config)
    with (
        session(cfg, args.headless, args.fresh_login) as page,
        tempfile.TemporaryDirectory() as tmp,
    ):
        site = IMS(page, cfg, args.headless)
        print("当前律师", site.lawyer)
        history = site.history()
        if args.mode == "verify":
            for r in records:
                report.add(r, *reconcile(r, history))
        elif args.mode == "dry-run":
            for r in records:
                try:
                    prepare_files(r, tmp)
                    state, _ = reconcile(r, history)
                    report.add(r, "模拟成功", site.fill(r) + " / " + state)
                except Exception as exc:
                    report.add(r, "填表失败", reason(exc))
        else:
            ledger = Ledger(HOME / "ledger.sqlite", site.lawyer)
            try:
                submit_batch(
                    site, records, path, ledger, report, history, tmp, args.sheet
                )
            finally:
                ledger.close()
    print(dict(report.count))
    return int(any(s not in ("模拟成功", "已保存", "已存在") for s in report.count))


def main():
    try:
        args = options()
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(str(HOME / "run.lock"), timeout=0):
            return run(args)
    except Timeout:
        print("已有 PublicHours 实例正在运行")
    except (KeyboardInterrupt, EOFError):
        print("操作停止。重新运行前请核对保存状态。")
    except Exception as exc:
        print("未完成", reason(exc))
    return 2


if __name__ == "__main__":
    sys.exit(main())
