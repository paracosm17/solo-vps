"""Optional browser check for a strict EN/RU/ZH docs build with Playwright Chromium."""

import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import expect, sync_playwright


LOCALES = {"ru": "ru/", "en": "", "zh": "zh/"}
CREDITS = {"ru": "Проект студии смысла.нет", "en": "A project by smisla.net studio", "zh": "smisla.net 工作室出品"}
ROUTES = ("quick-start/", "setup/", "agents/", "mcp/", "nat-link/", "mini/", "existing/", "nodes/", "workers/", "portable/", "maintenance/", "rebuild/", "delegation/", "advisor/", "receipts/", "orientation/", "charts/", "command-reference/", "operations/status-and-logs/", "operations/updates/", "move/", "disaster-recovery/")


@contextmanager
def preview(site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def copyfile(self, source, outputfile):
            try:
                super().copyfile(source, outputfile)
            except (BrokenPipeError, ConnectionResetError):
                # Navigating early can cancel outstanding font and icon requests.
                pass

        def log_message(self, *args):
            pass

    handler = partial(QuietHandler, directory=site.resolve(strict=True))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


def exercise(browser, base, width, height, language):
    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=width <= 700, has_touch=width <= 700,
        service_workers="block", color_scheme="light",
        permissions=["clipboard-read", "clipboard-write"],
    )
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(7000)
    home = base + LOCALES[language]
    start = base + language + "/"
    if language == "ru":
        page.goto(base)
        expect(page.locator("html")).to_have_attribute("lang", "ru")
        expect(page.locator("#pick-your-starting-point")).to_have_count(1)
        expect(page.locator(".studio-credit a")).to_have_text(CREDITS[language])
        page.locator('.intro-actions a[href$="quick-start/"]').click()
        expect(page).to_have_url(home + "quick-start/")
    for target in ROUTES:
        page.goto(start)
        if target == ROUTES[0]:
            expect(page.locator(".studio-credit a")).to_have_text(CREDITS[language])
            expect(page.locator("html")).to_have_attribute("lang", language)
            for lang in LOCALES:
                alternate = page.locator(f'link[rel="alternate"][hreflang="{lang}"]')
                assert alternate.evaluate("el => el.href") == base + lang + "/"
            assert page.locator(".brand").evaluate("el => el.href") == start
        article = page.locator("article.md-content__inner")
        expect(article.locator("[data-solo-home]")).to_be_visible()
        expect(article.locator(".tasks, [data-slot=card]")).to_have_count(0)
        cta = target in ("quick-start/", "command-reference/")
        scope = article.locator(".intro-actions") if cta else article
        link = scope.locator(f'a[href$="{target}"]').first
        expect(link).to_be_visible()
        link.evaluate("el => el.scrollIntoView({block: 'center'})")
        box = link.bounding_box()
        assert box is not None
        print(language, width, target, [round(box[k]) for k in ("x", "y", "width", "height")])
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, (language, target, box)
        assert box["y"] >= 0 and box["y"] + box["height"] <= height, (language, target, box)
        if cta:
            assert box["height"] >= 44 and box["width"] >= 44, (language, target, box)
        else:
            assert box["height"] >= 16, (language, target, box)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), home
        link.click()
        expect(page).to_have_url(home + target)
        expect(page.locator("html")).to_have_attribute("lang", language)
        expect(article.locator("h1")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), target
        if target == "charts/":
            for section in ("local", "sensor", "backup", "restore", "interrupted"):
                expect(article.locator("#" + section)).to_have_count(1)
            article.locator('a[href="#restore"]').first.click()
            expect(page).to_have_url(home + "charts/#restore")
            expect(article).to_contain_text("restore-charts")
            expect(article).to_contain_text("HISTORY_RESTORED")
        if target == "nodes/":
            diagram = article.locator(f'img[src$="assets/brand/fleet-{language}.svg"]')
            expect(diagram).to_be_visible()
            assert diagram.get_attribute("alt")
            assert diagram.evaluate("async el => { await el.decode(); return el.naturalWidth === 1500 "
                                    "&& el.naturalHeight === 696 && el.clientWidth <= innerWidth }"), language
    exercise_ui(page, home, language, width)
    exercise_planners(page, home, language)
    if width == 1440:
        page.goto(base + "404.html")
        page.locator(f'article a[hreflang="{language}"]').click()
        expect(page).to_have_url(start)
    assert not errors, errors
    context.close()


def base_for_language(home, language):
    return home + "en/" if language == "en" else home


def exercise_ui(page, home, language, width):
    page.goto(home + "quick-start/")
    page.locator("#tools button[title]").last.click()
    page.reload()
    expect(page.locator("html")).to_have_class("dark")
    background = page.locator("body").evaluate("el => getComputedStyle(el).backgroundColor")
    channels = [int(c) for c in background.removeprefix("rgb(").removesuffix(")").split(",")]
    assert max(channels) - min(channels) < 5 and max(channels) < 40, background
    if width >= 1000:
        for selector, minimum in (("#topics a", 17), ("article", 19)):
            size = page.locator(selector).first.evaluate("el => parseFloat(getComputedStyle(el).fontSize)")
            assert size >= minimum, (selector, size)
    else:
        page.locator("#browse").click()
        expect(page.locator("#mobile-nav #topics [aria-current]")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#mobile-nav")).not_to_be_visible()
    page.locator(".tabbed-labels label").filter(has_text="Linux").first.click()
    expect(page.locator(".tabbed-block:visible").first).to_contain_text("ssh")
    expect(page.locator('.pager [rel="next"]')).to_have_attribute("href", "../operations/first-app/")
    copy_button = page.locator(".copy button:visible").first
    if width <= 700:
        pre = page.locator(".highlight:visible pre").first
        assert pre.evaluate("el => { el.scrollLeft = el.scrollWidth; return el.scrollLeft > 0 }")
        bounds = pre.bounding_box()
        button = copy_button.bounding_box()
        assert bounds["x"] + bounds["width"] <= button["x"], (bounds, button)
        assert button["width"] >= 44 and button["height"] >= 44
    values = page.locator(".solo-operator-values")
    values.locator("summary").click()
    values.locator("input").first.fill("192.0.2.28")
    code = page.locator(".highlight:visible pre code").first
    expect(code).to_contain_text("192.0.2.28")
    if width <= 700:
        copy_button.tap()
    else:
        copy_button.click()
    expect(copy_button).to_have_attribute(
        "aria-label", {"en": "Copied", "ru": "Скопировано", "zh": "已复制"}[language]
    )
    assert page.evaluate("navigator.clipboard.readText()") == code.text_content().removesuffix("\n")
    values.locator("button").click()
    expect(code).not_to_contain_text("192.0.2.28")
    if language == "ru":
        page.dispatch_event("body", "keydown", {"key": "л", "code": "KeyK", "ctrlKey": True})
    else:
        page.keyboard.press("Control+k")
    field = page.get_by_role("combobox")
    field.fill("备份" if language == "zh" else "PostgreSQL")
    first = page.get_by_role("option").first
    expect(first).to_be_visible()
    target = first.get_attribute("href")
    assert target.startswith(home)
    if language == "en":
        assert all(home + other + "/" not in target for other in ("ru", "zh"))
    page.keyboard.press("Enter")
    expect(page).to_have_url(target)
    expect(field).not_to_be_visible()
    page.goto(home + "quick-start/")
    assert page.locator(".brand").evaluate("el => el.href") == base_for_language(home, language)
    for alternate in LOCALES:
        if alternate == language:
            continue
        page.locator(".language-trigger").click()
        expect(page.get_by_role("menuitem")).to_have_count(3)
        page.locator(f'.language-options a[hreflang="{alternate}"]').click()
        expect(page.locator("html")).to_have_attribute("lang", alternate)
        assert page.url.endswith("/quick-start/")
        expect(page.locator("html")).to_have_class("dark")


def exercise_planners(page, home, language):
    def t(en, ru, zh):
        return {"en": en, "ru": ru, "zh": zh}[language]

    for path, planner in (("ci-ghcr/", "ci"), ("operations/after-basic-setup/", "recovery")):
        page.goto(home + path)
        panel = page.locator(f'[data-solo-planner="{planner}"]')
        output = panel.locator("output")

        def field(name):
            return panel.locator(f'[data-field="{name}"]')

        expect(panel.locator("fieldset")).to_have_count(1)
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth"), path
        if planner == "ci":
            expect(output).to_contain_text("510")
            expect(output).to_contain_text("90")
            expect(output).to_contain_text("40")
            field("cancelled").fill("61")
            expect(output).to_contain_text(t("exceed", "превышает", "不能超过"))
            field("runs").fill("-1")
            expect(output).to_contain_text(t("Complete", "Заполните", "请填写"))
            field("runs").fill("2.3")
            expect(output).to_contain_text(t("Complete", "Заполните", "请填写"))
            field("runs").fill("2")
            field("cancelled").fill("1")
            field("spent").fill("12")
            field("budget").fill("128")
            expect(output).to_contain_text(t("Extra 4", "Дополнительно 4", "额外使用 4"))
            expect(output).to_contain_text(t("Over budget by 12", "Сверх лимита 12", "超出预算 12"))
            field("runs").fill("0")
            field("cancelled").fill("0")
            field("budget").fill("120")
            expect(output).to_contain_text(t("0 min left", "Осталось 0", "剩余 0"))
            panel.locator("button").click()
            expect(output).to_contain_text("510")
        else:
            expect(output).to_contain_text(t("Complete", "Заполните", "请填写"))
            field("limit").fill("24")
            field("age").fill("30")
            expect(output).to_contain_text(t("access", "доступ", "访问"))
            field("access").check()
            expect(output).to_contain_text(t("Restore", "Восстановите", "请在隔离环境"))
            field("restore").check()
            expect(output).to_contain_text(t("by 6 h", "на 6 ч", "超出上限 6"))
            field("age").fill("24")
            expect(output).to_contain_text(t("alerts", "уведомлений", "通知"))
            field("alert").check()
            expect(output).to_contain_text(t("does not approve", "Разрешения на переезд нет", "并不代表已获准迁移"))
            panel.locator("button").click()
            expect(field("access")).not_to_be_checked()
            expect(field("age")).to_have_value("")
        print(language, path, "worksheet passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="directory produced by mkdocs build --strict")
    parser.add_argument("--channel", help="Optional installed browser channel, e.g. chrome")
    args = parser.parse_args()
    with preview(args.site) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel)
        print("Chromium", browser.version)
        for language in LOCALES:
            for width, height in ((1440, 900), (390, 844), (360, 800)):
                exercise(browser, base, width, height, language)
        browser.close()


if __name__ == "__main__":
    main()
