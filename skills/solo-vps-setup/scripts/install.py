#!/usr/bin/env python3
"""Workstation-only installer. Output is limited to JSON event codes and field names."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

from owner_config import Stop, admin_public_key, ensure_dns, need, read_config, validate
from onboarding import TUNNEL, onboard, private_page
import transport
from transport import connect, host_pin, prerequisites, release_source


def announce(code):
    print(json.dumps({"event": code}, separators=(",", ":")), flush=True)


@contextmanager
def browser_session(cfg):
    # Disable browser diagnostics and recording even when the parent uses debug defaults.
    for key in list(os.environ):
        if key.startswith(("PWDEBUG", "DEBUG", "PLAYWRIGHT_TRACE", "SSLKEYLOGFILE")):
            del os.environ[key]
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise Stop("PLAYWRIGHT_REQUIRED") from None
    need(os.geteuid() != 0, "USE_WORKSTATION_USER")
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True, args=[
                "--no-proxy-server", "--disable-background-networking",
                "--host-resolver-rules=MAP " + cfg["DASHBOARD_DOMAIN"] + " " + cfg["VPS_IP"],
            ])
        except Exception:
            raise Stop("CHROMIUM_REQUIRED") from None
        try:
            with private_page(browser, TUNNEL):
                pass
            yield browser
        finally:
            browser.close()


def finish_setup(admin, browser, cfg, binding, fresh):
    admin.stage("inspect", binding, "PLATFORM_READY")
    try:
        onboard(browser, cfg, fresh, lambda: admin.stage("proxy", binding, "PROXY_READY"), announce)
    except Stop:
        raise
    except Exception:
        raise Stop("REVIEW_DASHBOARD") from None
    admin.stage("verify", binding, "DASHBOARD_READY")


def provision(cfg, key, directory, browser, finish):
    upstream, commit = release_source()
    binding = dict(commit=commit, host=cfg["VPS_IP"], admin=cfg.get("ADMIN_USER", "ops"),
                   domain=cfg["DASHBOARD_DOMAIN"], public_key=key, recovery=True)
    pin = host_pin(cfg, directory)
    announce("HOST_KEY_MATCH")
    if finish:
        ensure_dns(cfg)
        with connect(cfg, pin, "admin", tunnel=True) as admin:
            admin.prove_admin(binding["admin"])
            finish_setup(admin, browser, cfg, binding, False)
        return
    with connect(cfg, pin, "bootstrap") as root:
        root.fresh()
        ensure_dns(cfg, create=True)
        announce("DNS_READY")
        root.prepare(upstream, commit)
        root.stage("prepare", binding, "APPLIED")
        announce("BASELINE_APPLIED")
        # Bind all loopback listeners while root login still works. This connection
        # stays open for onboarding, independent of the post-hardening login test.
        with connect(cfg, pin, "proof", tunnel=True) as proof:
            proof.prove_admin(binding["admin"])
            announce("ADMIN_LOGIN_VERIFIED")
            root.stage("secure", binding, "SECURED", proved=True)
            announce("SSH_SECURED")
            # Keep both authenticated connections until the new policy has been exercised.
            with connect(cfg, pin, "admin") as admin:
                admin.prove_admin(binding["admin"])
                announce("NEW_LOGIN_VERIFIED")
                admin.stage("platform", binding, "PLATFORM_READY", proved=True)
                announce("PLATFORM_READY")
                finish_setup(admin, browser, cfg, binding, True)


def main(args=None):
    os.umask(0o077)
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--config", required=True, help="absolute path to a private file")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="local checks only (default)")
    systems = "Ubuntu 24.04" if transport.TAG == "v2.1.1" else "Ubuntu 24.04 / 26.04, Debian 13"
    modes.add_argument("--apply", action="store_true",
                       help=f"Установка на чистый сервер · Install on a fresh server · 安装到全新服务器 ({systems}, amd64)")
    modes.add_argument("--finish", action="store_true", help="finish after first registration")
    options = parser.parse_args(args)
    try:
        cfg = read_config(options.config)
        validate(cfg, options.finish)
        prerequisites(cfg, options.finish)
        key = admin_public_key(cfg)
        with browser_session(cfg) as browser:
            if not (options.apply or options.finish):
                announce("LOCAL_INPUTS_READY")
                return 0
            with tempfile.TemporaryDirectory(prefix="solo-setup.", dir="/tmp") as directory:
                provision(cfg, key, Path(directory), browser, options.finish)
        announce("DASHBOARD_READY")
        return 0
    except Stop as exc:
        fields = str(exc).split()
        print(json.dumps({"stop": fields[0], "fields": fields[1:]}))
    except KeyboardInterrupt:
        announce("INTERRUPTED_REVIEW_STATE")
    except Exception:
        announce("LOCAL_OR_REMOTE_ERROR_REVIEW_STATE")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
