"""Visible, same-site IMS controls. No direct calls to write endpoints."""

import re
from datetime import date
from decimal import Decimal

from playwright.sync_api import TimeoutError as BrowserTimeout
from playwright.sync_api import expect

from .excel import Record, norm
from .login import FORM, HISTORY, login, trusted, visit

POPUP = "iframe[id^=layui-layer-iframe]"
TEXTAREA = "#tableLawyer textarea"
HOURS = "#tableLawyer input[type=text]"
LIMIT = "[id$=pnlPbLimit]"


def require(ok, message):
    if not ok:
        raise ValueError(message)


class IMS:
    def __init__(self, page, cfg, headless=False):
        self.page = page
        self.cfg = cfg
        self.headless = headless
        self.lawyer = self.who()
        require(self.lawyer and self.lawyer == self.selected(), "填报人与律师不符")
        if cfg.get("lawyer"):
            require(self.lawyer == cfg["lawyer"], "当前律师与配置不符")

    def who(self):
        return (
            self.page.locator("#tableLawyer tr")
            .filter(has=self.page.locator("textarea"))
            .locator("td")
            .nth(1)
            .inner_text()
            .strip()
        )

    def selected(self):
        return (
            self.page.locator("select[id$=ph_emp_id] option:checked")
            .inner_text()
            .strip()
        )

    def navigate(self, url, selector):
        p = self.page
        visit(p, url)
        try:
            p.locator(selector).first.wait_for(timeout=18000)
        except BrowserTimeout:
            if trusted(p) and "login" not in p.url.lower():
                raise
            login(p, self.cfg, self.headless)
            require(self.who() == self.lawyer, "重新登录后的律师发生变化")
            visit(p, url)
            p.locator(selector).first.wait_for()
        require(trusted(p), "页面不是 IMS")

    def pledge(self, current=False):
        if not current:
            self.navigate(FORM, TEXTAREA)
        content = (
            self.page.get_by_text("承诺书", exact=True)
            .first.locator("xpath=ancestor::td[1]")
            .inner_text()
        )
        require("真实性" in content and "承诺" in content, "承诺书内容未加载")
        return norm(content)

    def history(self):
        p = self.page
        self.navigate(HISTORY, ".layui-laypage-count")
        count = int(
            re.search(r"\d+", p.locator(".layui-laypage-count").inner_text())[0]
        )
        records = []
        viewed = 0
        while viewed < count:
            lines = p.locator("tr").evaluate_all(
                """rows=>rows.filter(r=>r.cells.length===11 && /^\\d+$/.test(r.cells[0].innerText.trim())).map(r=>Array.from(r.cells,c=>c.innerText.trim()))"""
            )
            require(lines, "未能读取公益小时列表")
            for cells in lines:
                viewed += 1
                require(int(cells[0]) == viewed, "列表页码或顺序异常")
                if cells[5] != self.lawyer:
                    continue
                day = date.fromisoformat(cells[6])
                project = cells[2].splitlines()[-1].strip()
                content = cells[8].removeprefix(day.isoformat()).strip()
                require(project and content, "历史项目编号或描述缺失")
                records.append(
                    (
                        Record(viewed, day, project, content, Decimal(cells[7]), ()),
                        cells[9],
                    )
                )
            if viewed >= count:
                break
            first = (
                p.locator("tr")
                .filter(has=p.get_by_role("cell", name=str(viewed + 1), exact=True))
                .filter(has=p.locator("td:nth-child(11)"))
            )
            p.get_by_role("link", name="下一页", exact=True).click()
            expect(first.first.locator("td").first).to_have_text(
                str(viewed + 1), timeout=20000
            )
            require(
                int(
                    re.search(r"\d+", p.locator(".layui-laypage-count").inner_text())[0]
                )
                == count,
                "记录总数变化，请重新核对",
            )
        require(viewed == count, "列表未读完整")
        return records

    def project(self, number):
        p = self.page
        p.locator("a[data-type=searchPbProject]").click()
        frame = p.frame_locator(POPUP)
        frame.locator("#project_no").fill(number)
        old = frame.locator("input[type=radio]:visible").count()
        frame.get_by_role("button", name="查询", exact=True).click()
        match = (
            frame.locator("tr:visible")
            .filter(
                has=frame.locator(
                    "td:nth-child(2):visible",
                    has_text=re.compile("^" + re.escape(number) + "$"),
                )
            )
            .filter(has=frame.locator("input[type=radio]:visible"))
        )
        expect(frame.locator(".layui-laypage-count")).to_have_text(
            re.compile(r"共\s*\d+\s*条"), timeout=15000
        )
        if old > 1:
            # Wait for filtered results instead of clicking an old first-page row.
            try:
                expect(frame.locator(".layui-laypage-count")).to_have_text(
                    re.compile(r"共\s*1\s*条"), timeout=3500
                )
            except AssertionError:
                pass
        expect(match).to_have_count(1)
        count = int(
            re.search(r"\d+", frame.locator(".layui-laypage-count").inner_text())[0]
        )
        require(
            count == frame.locator("input[type=radio]:visible").count(),
            "查询结果不在同一页，无法确认唯一编号",
        )
        cells = match.locator("td")
        require(cells.nth(1).inner_text().strip() == number, "编号不符")
        title = cells.nth(2).inner_text().strip()
        require(title, "项目名称为空")
        radio = match.get_by_role("radio")
        radio.check()
        expect(radio).to_be_checked()
        p.get_by_text("选择", exact=True).click()
        p.locator(POPUP).wait_for(state="hidden")
        expect(p.locator("#project_no")).to_have_value(number)
        expect(p.locator("#project_name")).to_have_value(title)
        return title

    def calendar(self, day):
        p = self.page
        p.locator("#ph_date").click()
        current = p.locator("[lay-type=month]")
        year, month = map(int, current.get_attribute("lay-ym").split("-"))
        delta = (day.year - year) * 12 + day.month - month
        direction = "next" if delta > 0 else "prev"
        for _ in range(abs(delta)):
            p.locator(f".laydate-{direction}-m").click()
        p.locator(f'td[lay-ymd="{day.year}-{day.month}-{day.day}"]').click()
        expect(p.locator("#ph_date")).to_have_value(day.isoformat())

    def validate(self, r):
        p = self.page
        require(
            trusted(p) and self.who() == self.selected() == self.lawyer,
            "请核对当前律师",
        )
        require(
            p.locator("#project_no").input_value() == r.project
            and p.locator("#project_name").input_value() == self.title,
            "项目绑定失败",
        )
        require(p.locator("#ph_date").input_value() == r.day.isoformat(), "日期不符")
        require(
            Decimal(p.locator(HOURS).input_value()) == r.hours
            and p.locator(TEXTAREA).input_value() == r.content,
            "工作内容或小时回读不符",
        )

    def fill(self, r, used=0):
        p = self.page
        self.navigate(FORM, TEXTAREA)
        require(
            not p.locator("#project_no").input_value()
            and not p.locator(TEXTAREA).input_value().strip()
            and "删除" not in p.locator("#OfficeFileUpLoad").inner_text(),
            "表单未清空",
        )
        self.title = self.project(r.project)
        self.calendar(r.day)
        info = p.locator(LIMIT).inner_text()
        cap = re.search(r"单人单日上限[：:]\s*([\d.]+)", info)
        require(cap and used + r.hours <= Decimal(cap[1]), "超出单日限额或无法识别上限")
        p.locator(HOURS).fill(format(r.hours, "f"))
        p.locator(TEXTAREA).fill(r.content)
        p.locator(TEXTAREA).blur()
        self.validate(r)
        return self.title

    def check_attached(self, files):
        region = self.page.locator("#OfficeFileUpLoad")
        names = norm(region.inner_text())
        require(
            names.count("删除") == len(files)
            and all(norm(f.name) in names for f in files),
            "附件未完全挂入",
        )

    def upload(self, files):
        p = self.page
        p.get_by_text("上传附件", exact=True).click()
        frame = p.frame_locator(POPUP)
        label = frame.locator("#filePickerReady label")
        label.wait_for()
        require(
            label.evaluate("e=>e.ownerDocument.location.origin")
            == "https://ims.jtn.com",
            "上传窗口来源异常",
        )
        with p.expect_file_chooser() as event:
            label.click()
        chooser = event.value
        require(chooser.is_multiple() or len(files) == 1, "不支持多选")
        chooser.set_files([str(f) for f in files])
        body = frame.locator("body")
        expect(body).to_contain_text(f"选中{len(files)}个文件")
        require(
            all(norm(f.name) in norm(body.inner_text()) for f in files),
            "选择的附件不符",
        )
        frame.get_by_text("开始上传", exact=True).click()
        expect(body).to_contain_text(f"，{len(files)}个上传成功", timeout=120000)
        require(
            not re.search("未知错误|上传失败", body.inner_text()), "文件未被服务器接受"
        )
        p.get_by_text("确定", exact=True).click()
        p.locator(POPUP).wait_for(state="hidden")
        self.check_attached(files)

    def save(self, r, files):
        p = self.page
        for name in ["本人承诺所填报信息属实", "相关资料本人已保存被查"]:
            checkbox = p.get_by_role("checkbox", name=name)
            checkbox.check()
            expect(checkbox).to_be_checked()
        self.validate(r)
        self.check_attached(files)
        messages = []

        def observe(dialog):
            messages.append((dialog.type, dialog.message.strip()))
            dialog.dismiss()

        p.on("dialog", observe)
        try:
            p.get_by_role("button", name="保 存", exact=True).click(timeout=15000)
            for _ in range(100):
                if messages:
                    break
                p.wait_for_timeout(150)
            require(
                len(messages) == 1
                and messages[0][0] == "alert"
                and messages[0][1].rstrip("！!") == "保存成功",
                "未取得明确的保存成功回执",
            )
        finally:
            p.remove_listener("dialog", observe)
