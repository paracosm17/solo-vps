"""Exercise the workstation skill's real browser flow in a private lab guest."""
import os
from pathlib import Path
import secrets
import shutil
import socket
import sys
import tempfile
from unittest.mock import patch

from scripts.solo_lab import GUEST, ROOT, require, run
from scripts.solo_lab_platform import PANEL

_lookup = socket.getaddrinfo


def browser_trust(home, certificate):
    # Chromium versions can select either NSS path. Never change workstation trust.
    for subdir in (".pki/nssdb", ".local/share/pki/nssdb"):
        db = home / subdir
        db.mkdir(mode=0o700, parents=True)
        args = ("certutil", "-d", "sql:" + str(db))
        run(*args, "-N", "--empty-password", capture_output=True)
        run(*args, "-A", "-t", "C,,", "-n", "Temporary Solo Lab CA", "-i", certificate, capture_output=True)


def private_lookup(host, *args, **kwargs):
    return _lookup(GUEST if host == PANEL else host, *args, **kwargs)


def browser_setup(guest):
    require(guest.version in ("24.04", "26.04"), "The workstation skill requires an approved Ubuntu guest.")
    require(shutil.which("certutil") and Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")).is_absolute(),
            "Install certutil and set an absolute PLAYWRIGHT_BROWSERS_PATH.")
    with patch.object(sys, "path", [str(ROOT / "skills/solo-vps-setup/scripts"), *sys.path]):
        import install
        import onboarding
        import transport

    guest.guided_platform()
    guest.upload()
    guest.guided_stage("inspect", "PLATFORM_READY")
    guest.fixture("proxy", "route")
    guest.trust()
    cert = guest.work / "ca.crt"
    cfg = dict(VPS_IP=GUEST, ADMIN_USER="ops", ADMIN_KEY_FILE=str(guest.admin), DASHBOARD_DOMAIN=PANEL,
               VPS_HOST_KEY_SHA256=(guest.work / "fingerprint").read_text(),
               COOLIFY_EMAIL="owner@solo.test", COOLIFY_PASSWORD=secrets.token_hex(24) + "Aa1!")
    save_url = onboarding.save_url

    def save_and_trust(page, field, url, allowed):
        save_url(page, field, url, allowed)
        if field == "sentinelCustomUrl":
            guest.fixture("sentinel-trust")

    def restart():
        guest.guided_stage("proxy", "PROXY_READY")

    with tempfile.TemporaryDirectory(prefix="svlab-owner-") as folder:
        home = Path(folder)
        browser_trust(home, cert)
        env = dict(HOME=folder, XDG_DATA_HOME=str(home / ".local/share"), XDG_CONFIG_HOME=str(home / ".config"),
                   SSL_CERT_FILE=str(cert))
        with (patch.dict(os.environ, env), patch.object(socket, "getaddrinfo", private_lookup),
              patch.object(onboarding, "save_url", save_and_trust)):
            pin = transport.host_pin(cfg, home)
            with (transport.connect(cfg, pin, "admin", tunnel=True) as admin,
                  install.browser_session(cfg) as browser):
                admin.prove_admin("ops")
                try:
                    onboarding.onboard(browser, cfg, True, restart, install.announce)
                except onboarding.Stop:
                    raise
                except Exception:
                    raise ValueError("Browser onboarding failed. Inspect the last completed event.") from None
    guest.fixture("heartbeat")
    guest.guided_stage("verify", "DASHBOARD_READY")
    guest.fixture("application")
    guest.witness()
    guest.check_app()
    print("PASS real Coolify first owner, private HTTPS and Sentinel through Chromium")
