#!/usr/bin/python
"""Check active Debian security indexes and pin Docker packages on a fresh host."""

import re


DOCKER = ("docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin", "docker-compose-plugin")


def trusted_index(sources, entry):
    index = sources.find_index(entry)
    if (not entry.not_source and entry.architecture == "amd64" and index and index.exists
            and index.has_packages and index.size > 0 and index.is_trusted):
        return index
    return None


def security_available(sources, files):
    return any(entry.origin == "Debian" and entry.label == "Debian-Security"
               and entry.codename == "trixie-security" and entry.component == "main"
               and trusted_index(sources, entry) is not None for entry in files)


def docker_origin(sources, entry):
    index = trusted_index(sources, entry)
    return (index is not None and entry.origin == "Docker" and entry.label == "Docker CE"
            and entry.archive == "trixie" and entry.component == "stable"
            and index.archive_uri("") == "https://download.docker.com/linux/debian/")


def docker_pins(sources, cache, policy, expected):
    """Do not resolve an ambiguous mirror or upgrade a partial installation."""
    if not re.fullmatch(r"(?:[0-9]+:)?29[.][0-9]+[.][0-9]+-[0-9]+~debian[.]13~trixie", expected):
        raise ValueError()
    pins = []
    for name in DOCKER:
        package = cache[name]
        version = policy.get_candidate_ver(package)
        if (package.current_ver is not None or not version or version.arch != "amd64"
                or not re.fullmatch(r"[0-9][0-9a-zA-Z:~.+-]*", version.ver_str)
                or (name in ("docker-ce", "docker-ce-cli") and version.ver_str != expected)
                or not version.file_list or not all(docker_origin(sources, f) for f, _ in version.file_list)):
            raise ValueError()
        pins.append(name + "=" + version.ver_str)
    return pins


def main():
    from ansible.module_utils.basic import AnsibleModule

    module = AnsibleModule(argument_spec={"docker_candidate": {"type": "str"}}, supports_check_mode=True)
    try:
        import apt_pkg
        apt_pkg.init()
        # An audit must not rebuild the system's binary APT caches.
        apt_pkg.config.set("Dir::Cache::pkgcache", "")
        apt_pkg.config.set("Dir::Cache::srcpkgcache", "")
        sources = apt_pkg.SourceList()
        sources.read_main_list()
        cache = apt_pkg.Cache(None)
        if apt_pkg.config.find("APT::Architecture") != "amd64" or not security_available(sources, cache.file_list):
            raise ValueError()
        expected = module.params["docker_candidate"]
        pins = docker_pins(sources, cache, apt_pkg.DepCache(cache), expected) if expected is not None else []
    except (ImportError, OSError, SystemError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        module.fail_json(msg="Проверьте индексы trixie-security и Docker CE. "
                             "Check the trixie-security and Docker CE indexes. 请检查 trixie-security 和 Docker CE 索引。")
    module.exit_json(changed=False, pins=pins)


if __name__ == "__main__":
    main()
