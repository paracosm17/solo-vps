"""Optional browser check for a strict EN/RU docs build with Playwright Chromium."""

import argparse
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright


ROUTES = ("quick-start/", "setup/", "operations/status-and-logs/", "operations/updates/", "move/", "disaster-recovery/")


@contextmanager
def preview(site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with TemporaryDirectory() as root:
        (Path(root) / "solo-vps").symlink_to(site.resolve(strict=True), target_is_directory=True)
        handler = partial(QuietHandler, directory=root)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{server.server_port}/solo-vps/"
            finally:
                server.shutdown()
                thread.join()


def exercise(browser, base, width, height, language):
    context = browser.new_context(viewport={"width": width, "height": height}, service_workers="block")
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base) else r.abort())
    page = context.new_page()
    page.set_default_timeout(4500)
    home = base + ("ru/" if language == "ru" else "")
    for index, target in enumerate(ROUTES):
        page.goto(home)
        article = page.locator("article.md-content__inner")
        expect(article.locator("[data-solo-home]")).to_be_visible()
        link = article.locator("[data-solo-home] + h2 + ul a").nth(index)
        expect(link).to_be_visible()
        box = link.bounding_box()
        assert box is not None
        print(language, width, target, [round(box[k]) for k in ("x", "y", "width", "height")])
        assert box["x"] >= 0 and box["x"] + box["width"] <= width, (language, target, box)
        assert box["y"] >= 0 and box["y"] + box["height"] <= height, (language, target, box)
        assert box["height"] >= 44 and box["width"] >= 44, (language, target, box)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), home
        link.click()
        expect(page).to_have_url(home + target)
        expect(page.locator("html")).to_have_attribute("lang", language)
        expect(article.locator("h1")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), target
    exercise_planners(page, home, language)
    context.close()


def exercise_planners(page, home, language):
    ru = language == "ru"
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
            expect(output).to_contain_text("превышает" if ru else "exceed")
            field("runs").fill("-1")
            expect(output).to_contain_text("Заполните" if ru else "Complete")
            field("runs").fill("2.3")
            expect(output).to_contain_text("Заполните" if ru else "Complete")
            field("runs").fill("2")
            field("cancelled").fill("1")
            field("spent").fill("12")
            field("budget").fill("128")
            expect(output).to_contain_text("Дополнительно 4" if ru else "Extra 4")
            expect(output).to_contain_text("Сверх лимита 12" if ru else "Over budget by 12")
            field("runs").fill("0")
            field("cancelled").fill("0")
            field("budget").fill("120")
            expect(output).to_contain_text("Осталось 0" if ru else "0 min left")
            panel.locator("button").click()
            expect(output).to_contain_text("510")
        else:
            expect(output).to_contain_text("Заполните" if ru else "Complete")
            field("limit").fill("24")
            field("age").fill("30")
            expect(output).to_contain_text("доступ" if ru else "access")
            field("access").check()
            expect(output).to_contain_text("Восстановите" if ru else "Restore")
            field("restore").check()
            expect(output).to_contain_text("на 6 ч" if ru else "by 6 h")
            field("age").fill("24")
            expect(output).to_contain_text("уведомлений" if ru else "alerts")
            field("alert").check()
            expect(output).to_contain_text("Разрешения на переезд нет" if ru else "does not approve")
            panel.locator("button").click()
            expect(field("access")).not_to_be_checked()
            expect(field("age")).to_have_value("")
        print(language, path, "worksheet passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="directory produced by mkdocs build --strict")
    args = parser.parse_args()
    with preview(args.site) as base, sync_playwright() as pw:
        browser = pw.chromium.launch()
        print("Chromium", browser.version)
        for language in ("en", "ru"):
            for width, height in ((1440, 900), (390, 844), (360, 800)):
                exercise(browser, base, width, height, language)
        browser.close()


if __name__ == "__main__":
    main()
