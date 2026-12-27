"""Narrow APT transaction for a guided Ubuntu host. Never add or remove packages."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import stat
import subprocess

from scripts.existing_common import digest, encode, require, Stop

DOCKER = ("docker-ce", "docker-ce-cli", "docker-ce-rootless-extras", "containerd.io",
          "docker-compose-plugin", "docker-buildx-plugin")
SECURITY = ("curl", "libcurl4t64", "libcurl3t64-gnutls", "libcurl3t64-nss", "jq", "libjq1",
            "libexpat1", "libarchive13t64", "wget", "git", "git-man", "gnupg-utils",
            "libxml2", "libsqlite3-0", "tar", "gzip", "unzip", "xz-utils", "liblzma5")
COMPONENTS = {"docker": DOCKER, "ubuntu": SECURITY}
REQUIRED = ("docker-ce", "docker-ce-cli", "containerd.io", "docker-compose-plugin")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C", "DEBIAN_FRONTEND": "noninteractive",
       "NEEDRESTART_MODE": "l"}
VERSION = re.compile(r"[0-9][A-Za-z0-9.+:~_-]{0,110}")


def installer_policy(config):
    # The administrator trusts the host's existing package hooks. Bind the effective
    # invocation and the files dpkg reads at install time, even across a resume.
    require(config.find_file("Dir::Bin::dpkg") == "/usr/bin/dpkg"
            and config.find("DPkg::Path") == ENV["PATH"]
            and not config.value_list("DPkg::Options"), "APT_POLICY")
    rows = [line for line in config.dump().splitlines()
            if line.casefold().startswith(("dpkg::", "dir::bin::dpkg "))]
    require(rows, "APT_POLICY")
    return digest(encode(rows))


def policy_files():
    paths = [Path("/usr/bin/dpkg"), Path("/etc/dpkg/dpkg.cfg")]
    main = Path("/etc/apt/apt.conf")
    if os.path.lexists(main):
        paths.append(main)
    for subdir in (Path("/etc/dpkg/dpkg.cfg.d"), Path("/etc/apt/apt.conf.d")):
        info = subdir.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022, "APT_POLICY")
        paths.extend(sorted(subdir.iterdir()))
    require(len(paths) <= 128, "APT_POLICY")
    files = []
    for path in paths:
        check_file(path, 4 << 20 if path == paths[0] else 1 << 20)
        files.append((str(path), digest(path.read_bytes())))
    return digest(encode(files))


def apt_configuration(api):
    """Only the dedicated Deb822 profile. Do not accept Trusted or insecure overrides."""
    flags = ("APT::Get::AllowUnauthenticated", "Acquire::AllowInsecureRepositories",
             "Acquire::AllowWeakRepositories", "Acquire::AllowDowngradeToInsecureRepositories",
             "Debug::NoLocking")
    require(not any(api.config.find_b(key, False) for key in flags)
            and api.config.find_b("Acquire::Check-Valid-Until", True)
            and api.config.find_b("Acquire::Check-Date", True), "APT_POLICY")
    require(Path(api.config.find_file("Dir::Etc::sourcelist")) == Path("/etc/apt/sources.list")
            and Path(api.config.find_dir("Dir::Etc::sourceparts")) == Path("/etc/apt/sources.list.d")
            and Path(api.config.find_file("Dir::State::status")) == Path("/var/lib/dpkg/status")
            and Path(api.config.find_dir("Dir::Cache::archives")) == Path("/var/cache/apt/archives"),
            "APT_POLICY")
    folder = Path("/etc/apt/sources.list.d")
    require({p.name for p in folder.iterdir() if p.suffix in (".list", ".sources")}
            == {"ubuntu.sources", "docker.sources"}, "APT_SOURCES")
    legacy = Path("/etc/apt/sources.list")
    if os.path.lexists(legacy):
        require(not data_lines(legacy), "APT_SOURCES")
    ubuntu = data_lines(folder / "ubuntu.sources")
    docker = data_lines(folder / "docker.sources")
    require(docker == ["Types: deb", "URIs: https://download.docker.com/linux/ubuntu", "Suites: noble",
                       "Components: stable", "Architectures: amd64", "Signed-By: /etc/apt/keyrings/docker.asc"],
            "APT_SOURCES")
    require(len(ubuntu) == 10, "APT_SOURCES")
    for i in (0, 5):
        suite = "noble-security" if i else "noble noble-updates noble-backports"
        host = r"security" if i else r"(?:[a-z]{2}\.)?archive"
        require(ubuntu[i] == "Types: deb" and ubuntu[i+2] == "Suites: " + suite
                and re.fullmatch("URIs: https?://" + host + r"\.ubuntu\.com/ubuntu/?", ubuntu[i+1])
                and ubuntu[i+3] == "Components: main universe restricted multiverse"
                and ubuntu[i+4] == "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg", "APT_SOURCES")
    keys = []
    for name in ("/usr/share/keyrings/ubuntu-archive-keyring.gpg", "/etc/apt/keyrings/docker.asc"):
        check_file(Path(name), 1 << 20)
        keys.append(digest(Path(name).read_bytes()))
    return digest(encode([ubuntu, docker, keys, installer_policy(api.config), policy_files()]))


def check_file(path, maximum):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
            and info.st_size <= maximum, "APT_SOURCES")


def data_lines(path):
    check_file(path, 65536)
    return [line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.strip().startswith("#")]


def installed_audit():
    result = subprocess.run(["/usr/bin/dpkg", "--audit"], stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=30, env=ENV)
    require(result.returncode == 0 and not (result.stdout.strip() or result.stderr.strip()), "DPKG_INCOMPLETE")


def system():
    try:
        import apt
        import apt.progress.base
        import apt_pkg
    except ImportError:
        raise Stop("SYSTEM_APT_REQUIRED") from None
    return apt, apt_pkg


@contextmanager
def database(write):
    import contextlib
    apt, api = system()
    try:
        apt_configuration(api)
        lock = api.SystemLock() if write else contextlib.nullcontext()
        with lock:
            cache = apt.Cache(memonly=True)
            try:
                require(not cache.broken_count and not cache.get_changes(), "DPKG_INCOMPLETE")
                installed_audit()
                yield cache, api
            finally:
                cache.close()
    except (SystemError, OSError, ChildProcessError, subprocess.SubprocessError) as error:
        raise Stop("CHECK_PACKAGE_STATE") from error


def support(name, old, new):
    if name not in DOCKER:
        return name in SECURITY
    def major(v):
        return v.split(":")[-1].split(".")[0]
    supported = {"docker-ce": {"29"}, "docker-ce-cli": {"29"}, "docker-ce-rootless-extras": {"29"},
                 "containerd.io": {"2"}, "docker-compose-plugin": {"2", "5"}, "docker-buildx-plugin": {"0"}}
    return major(old) == major(new) and major(old) in supported[name]


def origin(versions, component):
    if component == "docker":
        return all(v.trusted and v.site == "download.docker.com" and v.origin == "Docker"
                   and v.label == "Docker CE" and v.component == "stable" and v.archive == "noble"
                   for v in versions) and bool(versions)
    return (any(v.archive == "noble-security" for v in versions)
            and all(v.trusted and v.origin == "Ubuntu" and v.label == "Ubuntu"
                    and v.archive in ("noble-security", "noble-updates") and v.component == "main"
                    and re.fullmatch(r"(?:(?:[a-z]{2}\.)?archive|security)\.ubuntu\.com", v.site)
                    for v in versions))


def candidate(pkg, component, apt_pkg):
    before = pkg.installed
    after = pkg.candidate
    require(before and after and before.version != after.version, "NO_CANDIDATE")
    require(VERSION.fullmatch(before.version) and VERSION.fullmatch(after.version)
            and apt_pkg.version_compare(after.version, before.version) > 0
            and before.architecture == after.architecture and after.architecture in ("amd64", "all")
            and support(pkg.name, before.version, after.version), "VERSION_BOUNDARY")
    require(pkg._pkg.selected_state != apt_pkg.SELSTATE_HOLD, "PACKAGE_HELD")
    require(after.downloadable and origin(after.origins, component), "UNVERIFIED_ORIGIN")
    sha = after.record.get("SHA256", "")
    require(re.fullmatch("[0-9a-f]{64}", sha) and 0 < after.size <= 512 * 1024**2, "UNVERIFIED_PACKAGE")
    return dict(name=pkg.name, installed=before.version, target=after.version,
                architecture=after.architecture, bytes=after.size, sha256=sha)


def versions(cache):
    records = {name: cache[name].installed.version for name in DOCKER + SECURITY
               if name in cache and cache[name].is_installed}
    require(set(REQUIRED).issubset(records), "DOCKER_INCOMPLETE")
    return records


def inspect(cache, api):
    current = versions(cache)
    security = set()
    engine = set()
    for pkg in cache:
        if not pkg.is_installed:
            continue
        for version in pkg.versions:
            if api.version_compare(version.version, pkg.installed.version) <= 0:
                continue
            if pkg.name in DOCKER:
                engine.add(pkg.name)
            if any(origin.archive == "noble-security" for origin in version.origins):
                security.add(pkg.name)
                break
    result = {"installed": {name: current[name] for name in DOCKER if name in current},
              "ubuntu_security_outside_profile": len(security - set(SECURITY))}
    for kind, names in COMPONENTS.items():
        changes, blocked = [], []
        for name in names:
            if name not in current or name not in (security if kind == "ubuntu" else engine):
                continue
            package = cache[name]
            try:
                require(package.is_upgradable and package.candidate, "PACKAGE_POLICY")
                if kind == "ubuntu":
                    require(any(o.archive == "noble-security" for o in package.candidate.origins),
                            "SECURITY_CANDIDATE_HIDDEN")
                changes.append(candidate(package, kind, api))
            except Stop as error:
                blocked.append(dict(name=name, reason_code=str(error)))
        result[kind] = dict(changes=changes, blocked=blocked)
    return result


def select(cache, api, component):
    result = inspect(cache, api)
    chosen = result[component]
    require(not chosen["blocked"], "PACKAGE_REVIEW")
    changes = chosen["changes"]
    for entry in changes:
        cache[entry["name"]].mark_install(auto_fix=False, auto_inst=False, from_user=False)
    actual = cache.get_changes()
    require(not cache.broken_count and len(actual) == len(changes)
            and all(p.is_installed and p.marked_upgrade and not p.marked_delete
                    and not p.marked_downgrade and not p.marked_reinstall for p in actual),
            "DEPENDENCY_REVIEW")
    require(sorted((candidate(p, component, api) for p in actual), key=lambda v: v["name"])
            == sorted(changes, key=lambda v: v["name"]), "PACKAGE_SET_CHANGED")
    return changes


def commit(cache, api, component, changes, install):
    """Recheck the archive files before apt releases the inner dpkg lock."""
    apt, _ = system()
    require(api.pkgsystem_is_locked() and changes, "APT_LOCK_REQUIRED")
    expected = {(r["sha256"], r["bytes"]) for r in changes}
    require(len(expected) == len(changes), "PACKAGE_SET_CHANGED")
    # Cache.install_archives hands the verified manager directly to dpkg.
    manager = api.PackageManager(cache._depcache)
    fetcher = api.Acquire(apt.progress.base.AcquireProgress())
    try:
        with cache._archive_lock:
            cache._fetch_archives(fetcher, manager, False)
            seen = set()
            for item in fetcher.items:
                path = Path(item.destfile)
                info = path.lstat()
                require(path.parent == Path("/var/cache/apt/archives") and path.name.endswith(".deb")
                        and stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
                        and info.st_size <= 512 * 1024**2 and item.complete, "ARCHIVE_INVALID")
                from hashlib import file_digest
                with path.open("rb") as stream:
                    seen.add((file_digest(stream, "sha256").hexdigest(), info.st_size))
            require(seen == expected and len(fetcher.items) == len(seen), "PACKAGE_SET_CHANGED")
            require(sorted([candidate(p, component, api) for p in cache.get_changes()], key=lambda v: v["name"])
                    == sorted(changes, key=lambda v: v["name"]), "PACKAGE_SET_CHANGED")
            def invoke():
                progress = apt.progress.base.InstallProgress()
                code = cache.install_archives(manager, progress)
                require(code == manager.RESULT_COMPLETED, "DPKG_INCOMPLETE")

            install(invoke)
    finally:
        fetcher.shutdown()
