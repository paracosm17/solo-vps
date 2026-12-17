"""An isolated browser per origin for the Coolify 4.7.10 first-owner flow."""

from __future__ import annotations

from contextlib import contextmanager
from http.client import HTTPSConnection, HTTPException
import re
import time
from urllib.parse import urljoin, urlsplit

from owner_config import Stop, ensure_dns, need

TUNNEL = "http://127.0.0.1:18000"
SERVER = re.compile(r"/server/[A-Za-z0-9_-]+/?")
TIMEOUT = 20000


def same_origin(origin, url):
    parts = urlsplit(url)
    return parts.scheme + "://" + parts.netloc == origin


@contextmanager
def private_page(browser, origin):
    context = browser.new_context(service_workers="block", accept_downloads=False,
                                  locale="en-US", viewport={"width": 1440, "height": 980})
    try:
        context.route_web_socket("**/*", lambda ws: ws.close())
        page = context.new_page()
        # Keep the request in Chromium so the explicit host mapping and TLS checks
        # also apply to form submissions. Inspect each redirect before dispatch.
        cdp = context.new_cdp_session(page)

        def guard(event):
            request = event["request"]
            redirected_write = event.get("redirectedRequestId") and request["method"] != "GET"
            if redirected_write or not same_origin(origin, request["url"]):
                cdp.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
            else:
                cdp.send("Fetch.continueRequest", {"requestId": event["requestId"]})

        cdp.on("Fetch.requestPaused", guard)
        cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]})
        page.on("popup", lambda popup: popup.close())
        page.set_default_timeout(TIMEOUT)
        yield page
    finally:
        context.close()


def visit(page, origin, path):
    result = page.goto(origin + path, wait_until="domcontentloaded")
    need(result and result.ok and same_origin(origin, page.url), "DASHBOARD_ORIGIN")


def sign_in(page, origin, cfg, register=False):
    path = "/register" if register else "/login"
    visit(page, origin, path)
    need(page.url == origin + path, "OWNER_FORM_UNAVAILABLE")
    form = page.locator(f'form[method="POST" i][action="{path}"]')
    need(form.count() == 1 and form.is_visible(), "OWNER_FORM_UNAVAILABLE")
    submit = form.locator('button[type="submit"]')
    need(submit.count() == 1 and submit.get_attribute("formaction") is None, "OWNER_FORM_UNAVAILABLE")
    if register:
        form.locator('input[name="name"]').fill(cfg.get("ADMIN_USER", "ops"))
        form.locator('input[name="password_confirmation"]').fill(cfg["COOLIFY_PASSWORD"])
    form.locator('input[name="email"]').fill(cfg["COOLIFY_EMAIL"])
    form.locator('input[name="password"]').fill(cfg["COOLIFY_PASSWORD"])
    need(page.url == origin + path, "DASHBOARD_ORIGIN")
    submit.click()
    page.wait_for_url(lambda url: same_origin(origin, url) and urlsplit(url).path not in ("/login", "/register"),
                      wait_until="domcontentloaded")
    if register:
        skip = page.locator('[wire\\:click="skipBoarding"]:visible').first
        if urlsplit(page.url).path in ("/boarding", "/onboarding"):
            skip.wait_for()
        if skip.is_visible():
            skip.click()
            skip.wait_for(state="hidden")
    need(same_origin(origin, page.url), "DASHBOARD_ORIGIN")


def save_url(page, prefix, url, allowed):
    field = page.locator(f'input[id^="{prefix}-"]')
    field.wait_for()
    current = field.input_value()
    if current == url:
        return
    need(current in allowed, "EXISTING_URL")
    field.fill(url)
    field.press("Tab")
    save = page.locator(".is-dirty").get_by_role("button", name=re.compile("Save changes", re.I))
    save.click()
    save.wait_for(state="hidden")
    page.reload(wait_until="domcontentloaded")
    need(field.input_value() == url, "SAVE_NOT_CONFIRMED")


def dashboard_server(page, origin):
    visit(page, origin, "/")
    link = page.locator('a[href*="/server/"]').filter(has_text=re.compile(r"\bsolo-vps-01\b"))
    # Responsive layouts include a hidden copy before the visible server card.
    # Require a visible match but reject conflicting targets across both layouts.
    link.filter(visible=True).first.wait_for()
    urls = {urljoin(page.url, item.get_attribute("href")) for item in link.all()}
    need(len(urls) == 1, "UNKNOWN_SERVER")
    target = urls.pop()
    parts = urlsplit(target)
    need(same_origin(origin, target) and SERVER.fullmatch(parts.path)
         and not parts.query and not parts.fragment, "UNKNOWN_SERVER")
    return parts.path.rstrip("/")


def wait_for_https(cfg):
    ensure_dns(cfg)
    for _ in range(36):
        con = HTTPSConnection(cfg["DASHBOARD_DOMAIN"], timeout=6)
        try:
            con.connect()
            need(con.sock.getpeername()[0] == cfg["VPS_IP"], "DNS_CONFLICT")
            con.request("GET", "/api/health")
            if con.getresponse().status == 200:
                return
        except (OSError, HTTPException):
            pass
        finally:
            con.close()
        time.sleep(5)
    raise Stop("HTTPS_PENDING")


def sentinel(page, origin, server, url):
    visit(page, origin, server + "/sentinel")
    need(urlsplit(page.url).path == server + "/sentinel", "UNKNOWN_SERVER")
    enable = page.get_by_role("button", name=re.compile("^Enable Sentinel$", re.I))
    if enable.is_visible():
        enable.click()
    save_url(page, "sentinelCustomUrl", url, {"", "http://coolify:8080"})
    # Coolify repeats status labels in its navigation. Only the Sentinel
    # overview owns this confirmation and its corresponding Sync button.
    overview = page.locator("#server-sentinel-overview-section:visible")
    synced = overview.get_by_text("In sync", exact=True).filter(visible=True)
    warning = overview.get_by_text("Sentinel is out of sync", exact=True).filter(visible=True)
    # Coolify 4.7.10 switches the same button to Restart once in sync.
    sync = overview.locator('[wire\\:click="restartSentinel"]:visible').filter(has_text=re.compile(r"^\s*Sync\s*$"))
    attempted = False
    # Saving may have restarted Sentinel. Never restart an in-sync or starting agent.
    for i in range(36):
        need(overview.count() <= 1, "SENTINEL_PENDING")
        if synced.is_visible():
            return
        if i >= 6 and not attempted and warning.is_visible() and sync.is_visible():
            sync.click()
            attempted = True
        page.wait_for_timeout(5000)
    raise Stop("SENTINEL_PENDING")


def onboard(browser, cfg, fresh, restart, announce):
    public = "https://" + cfg["DASHBOARD_DOMAIN"]
    with private_page(browser, TUNNEL) as page:
        sign_in(page, TUNNEL, cfg, register=fresh)
        announce("OWNER_SESSION")
        server = dashboard_server(page, TUNNEL)
        visit(page, TUNNEL, "/settings")
        save_url(page, "fqdn", public, {""})
        announce("URL_SAVED")
        visit(page, TUNNEL, server)
        pending = page.get_by_role("button", name=re.compile("Proxy changes not applied", re.I))
        if pending.is_visible():
            restart()
            announce("PROXY_RECONCILED")
    wait_for_https(cfg)
    announce("HTTPS_VERIFIED")
    with private_page(browser, public) as page:
        sign_in(page, public, cfg)
        need(dashboard_server(page, public) == server, "UNKNOWN_SERVER")
        sentinel(page, public, server, public)
        announce("SENTINEL_IN_SYNC")
