"""Browser lifecycle. Only store sessions under this user's PublicHours directory."""

import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from playwright.sync_api import sync_playwright

HOME = Path.home() / ".publichours"
LEGACY = Path.home() / ".imsentry" / "state.json"
SITE = "https://ims.jtn.com"
FORM = (
    SITE
    + "/PublicLegal/addPBhours.aspx?FirstModel=PROJECT&SecondModel=PROJECT010&ThirdModel=PROJECT010-007"
)
HISTORY = FORM.replace("addPBhours", "MyPBhoursList").replace("010-007", "010-009")


def config(path=None):
    cfg = Path(path) if path else HOME / "config.yaml"
    data = yaml.safe_load(cfg.read_text(encoding="utf-8-sig")) if cfg.exists() else {}
    if path and not cfg.exists():
        raise ValueError("指定的配置文件不存在")
    data = data or {}
    if data.get("ims_url", SITE).rstrip("/") != SITE:
        raise ValueError("配置的 IMS 站点不匹配")
    if data.get("browser", "chromium") not in ("chromium", "chrome", "msedge"):
        raise ValueError("浏览器类型无效")
    return data


def secret(cfg):
    if os.getenv("PUBLICHOURS_PASSWORD"):
        return os.environ["PUBLICHOURS_PASSWORD"]
    if cfg.get("password"):
        return str(cfg["password"])
    if cfg.get("username"):
        import keyring

        return keyring.get_password(SITE, str(cfg["username"]))


def setup():
    from getpass import getpass

    import keyring

    user = input("IMS 登录账号：").strip()
    if not user:
        raise ValueError("请输入用户名")
    pwd = getpass("密码（写入系统凭据库）：")
    if not pwd:
        raise ValueError("密码为空")
    keyring.set_password(SITE, user, pwd)
    data = config()
    data.pop("password", None)
    data["username"] = user
    (HOME / "config.yaml").write_text(
        yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
    )
    print("凭据已保存。")


def trusted(page):
    return (
        urlsplit(page.url).scheme == "https"
        and urlsplit(page.url).netloc == "ims.jtn.com"
    )


def persist(context):
    state = HOME / "state.json"
    with tempfile.NamedTemporaryFile(dir=HOME, delete=False) as f:
        tmp = Path(f.name)
    try:
        context.storage_state(path=tmp)
        tmp.replace(state)
    finally:
        tmp.unlink(missing_ok=True)


def visit(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=45000)


def login(page, cfg, headless):
    visit(page, FORM)
    end = time.monotonic() + float(cfg.get("qr_wait_seconds", 120)) + 25
    tried = False
    announced = False
    while time.monotonic() < end:
        if trusted(page) and page.locator("#tableLawyer textarea").is_visible():
            persist(page.context)
            return
        if trusted(page) and page.locator("input[name=userid]").is_visible():
            if not tried:
                tried = True
                password = secret(cfg)
                if password and cfg.get("username"):
                    page.locator("input[name=userid]").fill(str(cfg["username"]))
                    page.locator("input[name=password]").fill(password)
                    page.locator("button[lay-submit]").click()
                    page.wait_for_timeout(500)
                    continue
                if headless:
                    raise RuntimeError("需要登录，请用可见窗口或配置凭据")
                print("请在浏览器内登录。", flush=True)
        elif trusted(page) and page.url.lower().split("?")[0].endswith(
            ("/index.aspx", "/dashboard.aspx")
        ):
            visit(page, FORM)
        elif not trusted(page) and not announced:
            if headless:
                raise RuntimeError("设备需扫码，请去掉 --headless 重新运行")
            print("请在打开的窗口完成设备认证。", flush=True)
            announced = True
        page.wait_for_timeout(350)
    raise RuntimeError("登录超时，请核对账号、二维码与网络")


@contextmanager
def session(cfg, headless=False, fresh=False):
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = HOME / "state.json"
    if not state.exists() and cfg.get("use_imsentry", True):
        state = LEGACY
    channel = cfg.get("browser", "chromium")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=headless, channel=None if channel == "chromium" else channel
        )
        try:
            ctx = browser.new_context(
                storage_state=str(state) if not fresh and state.exists() else None
            )
            page = ctx.new_page()
            page.set_default_timeout(15000)
            login(page, cfg, headless)
            yield page
        finally:
            browser.close()
