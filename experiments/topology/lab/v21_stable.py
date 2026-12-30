"""Follow one chart card across two reviewed Stable updates on a disposable panel only."""
import re
import sys

import copy_data
import pair as p
import v15_control as control
import v15_stable as stable
import v17_agent
import v21_charts as charts
import v21_fault as fault

check = p.lab.require


def absence(pin=None):
    """A second, unused synthetic name. Never invoke create for it."""
    check(pin is None or re.fullmatch("[a-f0-9]{64}", pin), "absence pin")
    body = f"""import sys
sys.path.insert(0,{charts.PROGRAM!r})
from scripts import chart_service as model
from scripts.existing_common import Stop
with model.guided(write=False) as (hist, current, panel):
    original = {pin!r}
    assert current == ('4.7.13' if original else '4.7.10')
    unused = dict(node='absent', site='absent.solo.test')
    profile = model.spec(unused, 60064, hist['admin'], '4.7.10')
    if original:
        try:
            model.invoke(panel, profile, 'plan')
        except Stop as refusal:
            assert str(refusal) == 'CHECK_PANEL'
        else:
            raise RuntimeError('old profile accepted for new plan')
    else:
        original = model.invoke(panel, profile, 'plan')['pin']
    assert model.invoke(panel, profile, 'absence', original) == dict(pin=original)
    print(original)
"""
    data = charts.command("prod", "/usr/bin/python3 -IB -", body.encode())
    check(not data.stderr and re.fullmatch(rb"[a-f0-9]{64}\n", data.stdout), "panel query")
    return data.stdout.decode().strip()


def before(*, debian=False):
    v17_agent.real_guest()
    system = "debian:13:trixie" if debian else "ubuntu:24.04:noble"
    charts.command("prod", f""". /etc/os-release
test "$ID:$VERSION_ID:$VERSION_CODENAME" = {system}
test "$(dpkg --print-architecture)" = amd64
for job in solo-vps-backup solo-vps-backup-maintenance; do
 s=$(systemctl show "$job" -p ActiveState --value)
 test "$s" = inactive
done""")
    check(not copy_data.ARCHIVE.exists() and not copy_data.PRIVATE.exists()
          and not (p.HOME / "migrated.age").exists(), "fresh checkpoints required")
    if debian:
        from v22_policy import stage
        stage()
    else:
        control.code()
    control.checked()
    witness = fault.instance()
    check(witness and len(witness) < 256, "running viewer")
    folder = p.lab.owned(p.work("prod"))
    with (folder / "charts-stable").open("xb") as handle:
        handle.write(witness)
        handle.write(absence().encode())
    print("PASS read-only unused site and live viewer before Stable")


def after():
    v17_agent.real_guest()
    path = p.lab.owned(p.work("prod")) / "charts-stable"
    check(path.is_file() and not path.is_symlink() and path.stat().st_size < 320, "missing witness")
    witness, pin = path.read_bytes().splitlines(keepends=True)
    check(fault.instance() == witness and absence(pin.decode()) == pin.decode(), "Stable identity")
    charts.verify()
    charts.owner()
    charts.cards()
    check(fault.instance() == witness, "viewer restarted during checks")
    print("PASS Stable 4.7.13, original viewer process and read-only absence, obsolete plan refused")


if __name__ == "__main__":
    check(not sys.flags.optimize and len(sys.argv) > 1, "explicit stages with assertions required")
    for action in sys.argv[1:]:
        if action in ("4.7.11", "4.7.13"):
            v17_agent.real_guest()
            stable.step(action, False)
            if action == "4.7.11":
                charts.cli("prod", "plan", expected="PANEL_VERSION")
        else:
            {"before": before, "before13": lambda: before(debian=True), "after": after}[action]()
