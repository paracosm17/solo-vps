"""Translate gathered facts to a supported Docker repository family."""

from collections.abc import Mapping
import re


def distribution(facts, ubuntu):
    if not isinstance(facts, Mapping):
        return ""
    name, version, codename, arch = (facts.get(field) for field in (
        "distribution", "distribution_version", "distribution_release", "architecture"))
    if not isinstance(version, str):
        return ""
    if (name == "Ubuntu" and version in ubuntu and ubuntu[version] == codename
            and arch in ("x86_64", "aarch64")):
        return "ubuntu"
    # Debian publishes VERSION_ID=13, while setup facts can include a point
    # release from /etc/debian_version. Do not admit testing or a derivative.
    if (name == "Debian" and facts.get("distribution_major_version") == "13"
            and re.fullmatch(r"13(?:[.][0-9]+)?", version)
            and facts.get("userspace_architecture") == "x86_64"
            and codename == "trixie" and arch == "x86_64"):
        return "debian"
    return ""


class FilterModule:
    def filters(self):
        return {"solo_vps_distribution": distribution}
