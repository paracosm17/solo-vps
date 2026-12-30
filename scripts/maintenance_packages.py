"""Narrow APT transaction for a guided host. Never add or remove packages."""
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from hashlib import file_digest
import os
from pathlib import Path
import re
import stat
import subprocess
import time

from scripts.existing_common import digest, encode, require, Stop

DOCKER = ("docker-ce", "docker-ce-cli", "docker-ce-rootless-extras", "containerd.io",
          "docker-compose-plugin", "docker-buildx-plugin")
SECURITY = ("curl", "libcurl4t64", "libcurl3t64-gnutls", "libcurl3t64-nss", "jq", "libjq1",
            "libexpat1", "libarchive13t64", "wget", "git", "git-man", "gnupg-utils",
            "libxml2", "libsqlite3-0", "tar", "gzip", "unzip", "xz-utils", "liblzma5")
SUITES = {"ubuntu-24.04-amd64": "noble", "ubuntu-26.04-amd64": "resolute", "debian-13-amd64": "trixie"}
SYSTEMS = ("ubuntu", "debian")
COMPONENTS = {"docker": DOCKER, "ubuntu": SECURITY, "debian": SECURITY}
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


def distribution(suite):
    require(suite in SUITES.values(), "HOST_MISMATCH")
    return "debian" if suite == "trixie" else "ubuntu"


def os_sources(lines, suite):
    """Include the actual mirrors in the plan even for a mirror+file source."""
    distro = distribution(suite)
    require(len(lines) == 10, "APT_SOURCES")
    mirrors = {}
    for i in (0, 5):
        types, uri, names, components, key = lines[i:i+5]
        expected = suite + "-security" if i else f"{suite} {suite}-updates {suite}-backports"
        require(names == "Suites: " + expected
                and key == f"Signed-By: /usr/share/keyrings/{distro}-archive-keyring.gpg", "APT_SOURCES")
        if distro == "ubuntu":
            host = r"security" if i else r"(?:[a-z]{2}\.)?archive"
            require(types == "Types: deb" and components == "Components: main universe restricted multiverse"
                    and re.fullmatch("URIs: https?://" + host + r"\.ubuntu\.com/ubuntu/?", uri), "APT_SOURCES")
            continue
        require(types in ("Types: deb", "Types: deb deb-src") and components == "Components: main",
                "APT_SOURCES")
        name = "debian-security" if i else "debian"
        path = Path("/etc/apt/mirrors") / (name + ".list")
        if uri == "URIs: mirror+file://" + str(path):
            st = path.parent.lstat()
            require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022, "APT_SOURCES")
            sources = data_lines(path)
            require(len(sources) == 1, "APT_SOURCES")
            mirrors[name] = sources
            uri = "URIs: " + sources[0]
        host = r"(?:deb|security)" if i else "deb"
        require(re.fullmatch(r"URIs: https?://" + host + r"\.debian\.org/" + name + "/?", uri), "APT_SOURCES")
    return mirrors


def pinned_key(path):
    # Debian 13 packages the legacy .gpg name as a relative link to .pgp.
    # Never resolve an arbitrary link or a second hop, including for Docker.
    if path == Path("/usr/share/keyrings/debian-archive-keyring.gpg") and path.is_symlink():
        parent = path.parent.lstat()
        require(stat.S_ISDIR(parent.st_mode) and parent.st_uid == 0 and not parent.st_mode & 0o022
                and path.lstat().st_uid == 0 and os.readlink(path) == "debian-archive-keyring.pgp",
                "APT_SOURCES")
        path = path.with_suffix(".pgp")
    check_file(path, 1 << 20)
    return str(path), digest(path.read_bytes())


def stanzas(path, expected):
    """Keep the Deb822 paragraph boundaries and fingerprint the exact input."""
    check_file(path, 65536)
    raw = path.read_bytes()
    require(len(raw) <= 65536 and not any(c < 32 and c not in (9, 10) for c in raw), "APT_SOURCES")
    groups, rows = [], []
    for line in raw.decode().split("\n") + [""]:
        if line.startswith("#"):
            continue
        if not line:
            if rows:
                groups.append(rows)
                rows = []
            continue
        # None of the reviewed fields need a folded or continued line.
        require(not line[0].isspace(), "APT_SOURCES")
        rows.append(line.rstrip(" \t"))
    require([len(group) for group in groups] == expected, "APT_SOURCES")
    return [row for group in groups for row in group], digest(raw)


# A second Debian cloud image uses three one-line sources without Signed-By.
# Only allow its exact profile while every local signed index still targets 13.
DEBIAN_LISTS = {
    "default.list": ("http://deb.debian.org/debian", ""),
    "updates.list": ("http://deb.debian.org/debian", "-updates"),
    "security.list": ("http://security.debian.org/", "-security"),
}
LISTS = Path("/var/lib/apt/lists")


def stable_index(url, suffix):
    base = url.removeprefix("http://").rstrip("/").replace("/", "_") + "_dists_stable" + suffix
    return LISTS / (base + "_InRelease"), LISTS / (base + "_main_binary-amd64_Packages")


def cloud_cache(files):
    """The in-memory APT cache must select the very files verified by gpgv."""
    expected = [("trixie" + suffix, str(stable_index(url, suffix)[1]))
                for url, suffix in DEBIAN_LISTS.values()]
    active = [(item.codename, item.filename) for item in files
              if item.origin == "Debian" and item.component == "main" and item.architecture == "amd64"]
    require(len(active) == len(expected) and set(active) == set(expected), "APT_SOURCES")


def signed_index(api, url, suffix, keyring):
    meta, path = stable_index(url, suffix)
    check_file(meta, 2 << 20)
    raw = meta.read_bytes()
    result = subprocess.run(["/usr/bin/gpgv", "--keyring", keyring,
                             "--output", "-", "-"], input=raw, capture_output=True, timeout=15, env=ENV)
    require(result.returncode == 0, "APT_SOURCES")
    try:
        info = api.TagSection(result.stdout.decode("utf-8"))
        security = suffix == "-security"
        require(info["Suite"] == "stable" + suffix and info["Codename"] == "trixie" + suffix
                and info["Origin"] == "Debian" and info["Label"] == ("Debian-Security" if security else "Debian"),
                "APT_SOURCES")
        now = time.time()
        require(parsedate_to_datetime(info["Date"]).timestamp() <= now + 10, "APT_SOURCES")
        if suffix or info.get("Valid-Until"):
            require(parsedate_to_datetime(info["Valid-Until"]).timestamp() > now, "APT_SOURCES")
        (checksum, size, _), = [fields for row in info["SHA256"].splitlines()
                               if (fields := row.split()) and fields[-1] == "main/binary-amd64/Packages"]
    except (KeyError, ValueError, TypeError, OverflowError, SystemError) as exc:
        raise Stop("APT_SOURCES") from exc
    check_file(path, 256 << 20)
    with path.open("rb") as stream:
        require(str(os.fstat(stream.fileno()).st_size) == size
                and file_digest(stream, "sha256").hexdigest() == checksum, "APT_SOURCES")
    return digest(raw)


def debian_lists(api, folder, archive_key):
    require(Path(api.config.find_dir("Dir::State::lists")) == LISTS, "APT_POLICY")
    meta = LISTS.lstat()
    require(stat.S_ISDIR(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o022, "APT_SOURCES")
    lines, indexes = {}, {}
    expected = [("https://download.docker.com/linux/debian/", "trixie")]
    for name, (url, suffix) in DEBIAN_LISTS.items():
        path = folder / name
        check_file(path, 4096)
        raw = path.read_bytes()
        require(raw == f"deb {url} stable{suffix} main\n".encode(), "APT_SOURCES")
        lines[name] = digest(raw)
        expected.append((url.rstrip("/") + "/", "stable" + suffix))
    empty = folder / ".list"
    if os.path.lexists(empty):
        check_file(empty, 1)
        require(empty.read_bytes() == b"\n", "APT_SOURCES")
        lines[empty.name] = digest(b"\n")
    sources = api.SourceList()
    require(sources.read_main_list() and sorted((m.uri, m.dist) for m in sources.list) == sorted(expected)
            and all(m.is_trusted for m in sources.list), "APT_SOURCES")
    for name, (url, suffix) in DEBIAN_LISTS.items():
        indexes[name] = signed_index(api, url, suffix, archive_key[0])
    require(pinned_key(Path("/usr/share/keyrings/debian-archive-keyring.gpg")) == archive_key, "APT_SOURCES")
    return digest(encode(lines)), indexes


def apt_configuration(api, suite):
    """Only reviewed sources, never Trusted or insecure overrides."""
    flags = ("APT::Get::AllowUnauthenticated", "Acquire::AllowInsecureRepositories",
             "Acquire::AllowWeakRepositories", "Acquire::AllowDowngradeToInsecureRepositories",
             "Debug::NoLocking")
    require(api.config.find("APT::Architecture") == "amd64"
            and not any(api.config.find_b(key, False) for key in flags)
            and api.config.find_b("Acquire::Check-Valid-Until", True)
            and api.config.find_b("Acquire::Check-Date", True), "APT_POLICY")
    require(Path(api.config.find_file("Dir::Etc::sourcelist")) == Path("/etc/apt/sources.list")
            and Path(api.config.find_dir("Dir::Etc::sourceparts")) == Path("/etc/apt/sources.list.d")
            and Path(api.config.find_file("Dir::State::status")) == Path("/var/lib/dpkg/status")
            and Path(api.config.find_dir("Dir::Cache::archives")) == Path("/var/cache/apt/archives"),
            "APT_POLICY")
    folder = Path("/etc/apt/sources.list.d")
    info = folder.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022, "APT_SOURCES")
    distro = distribution(suite)
    names = {p.name for p in folder.iterdir() if p.suffix in (".list", ".sources")}
    legacy = Path("/etc/apt/sources.list")
    if os.path.lexists(legacy):
        require(not data_lines(legacy), "APT_SOURCES")
    archive_key = pinned_key(Path(f"/usr/share/keyrings/{distro}-archive-keyring.gpg"))
    if suite == "trixie" and names == set(DEBIAN_LISTS) | {"docker.sources"}:
        os_digest, mirrors = debian_lists(api, folder, archive_key)
    else:
        require(names == {distro + ".sources", "docker.sources"}, "APT_SOURCES")
        lines, os_digest = stanzas(folder / (distro + ".sources"), [5, 5])
        mirrors = os_sources(lines, suite)
    docker, docker_digest = stanzas(folder / "docker.sources", [6])
    require(docker == ["Types: deb", "URIs: https://download.docker.com/linux/" + distro, "Suites: " + suite,
                       "Components: stable", "Architectures: amd64", "Signed-By: /etc/apt/keyrings/docker.asc"],
            "APT_SOURCES")
    keys = [archive_key, pinned_key(Path("/etc/apt/keyrings/docker.asc"))]
    return digest(encode([os_digest, docker_digest, keys, mirrors, installer_policy(api.config), policy_files()]))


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
def database(write, suite):
    import contextlib
    apt, api = system()
    try:
        apt_configuration(api, suite)
        lock = api.SystemLock() if write else contextlib.nullcontext()
        with lock:
            cache = apt.Cache(memonly=True)
            try:
                if suite == "trixie" and os.path.lexists("/etc/apt/sources.list.d/security.list"):
                    cloud_cache(cache._cache.file_list)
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


def security_index(entry, suite):
    if suite == "trixie":
        return entry.codename == "trixie-security"
    return entry.archive == suite + "-security"


def origin(versions, component, suite):
    distro = distribution(suite)
    if component == "docker":
        return all(v.trusted and v.site == "download.docker.com" and v.origin == "Docker"
                   and v.label == "Docker CE" and v.component == "stable" and v.archive == suite
                   for v in versions) and bool(versions)
    if component != distro or not any(security_index(v, suite) for v in versions):
        return False
    if distro == "debian":
        # python-apt returns an empty site for the generic image's mirror+file
        # transport. Both list files and their single endpoints are bound above.
        allowed = {("trixie-security", "stable-security", "Debian-Security"),
                   ("trixie", "stable", "Debian"), ("trixie-updates", "stable-updates", "Debian")}
        return all(v.trusted and v.origin == "Debian" and v.component == "main"
                   and (v.codename, v.archive, v.label) in allowed
                   and (v.site in ("", "deb.debian.org") or
                        v.site == "security.debian.org" and security_index(v, suite)) for v in versions)
    return all(v.trusted and v.origin == "Ubuntu" and v.label == "Ubuntu"
               and v.archive in (suite + "-security", suite + "-updates") and v.component == "main"
               and re.fullmatch(r"(?:(?:[a-z]{2}\.)?archive|security)\.ubuntu\.com", v.site)
               for v in versions)


def candidate(pkg, component, apt_pkg, suite):
    before = pkg.installed
    after = pkg.candidate
    require(before and after and before.version != after.version, "NO_CANDIDATE")
    require(VERSION.fullmatch(before.version) and VERSION.fullmatch(after.version)
            and apt_pkg.version_compare(after.version, before.version) > 0
            and before.architecture == after.architecture and after.architecture in ("amd64", "all")
            and support(pkg.name, before.version, after.version), "VERSION_BOUNDARY")
    require(pkg._pkg.selected_state != apt_pkg.SELSTATE_HOLD, "PACKAGE_HELD")
    require(after.downloadable and origin(after.origins, component, suite), "UNVERIFIED_ORIGIN")
    sha = after.record.get("SHA256", "")
    require(re.fullmatch("[0-9a-f]{64}", sha) and 0 < after.size <= 512 * 1024**2, "UNVERIFIED_PACKAGE")
    return dict(name=pkg.name, installed=before.version, target=after.version,
                architecture=after.architecture, bytes=after.size, sha256=sha)


def versions(cache):
    records = {name: cache[name].installed.version for name in DOCKER + SECURITY
               if name in cache and cache[name].is_installed}
    require(set(REQUIRED).issubset(records), "DOCKER_INCOMPLETE")
    return records


def inspect(cache, api, suite):
    distro = distribution(suite)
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
            if any(security_index(entry, suite) for entry in version.origins):
                security.add(pkg.name)
                break
    result = {"installed": {name: current[name] for name in DOCKER if name in current},
              distro + "_security_outside_profile": len(security - set(SECURITY))}
    for kind, names in (("docker", DOCKER), (distro, SECURITY)):
        changes, blocked = [], []
        for name in names:
            if name not in current or name not in (security if kind == distro else engine):
                continue
            package = cache[name]
            try:
                require(package.is_upgradable and package.candidate, "PACKAGE_POLICY")
                if kind == distro:
                    require(any(security_index(o, suite) for o in package.candidate.origins),
                            "SECURITY_CANDIDATE_HIDDEN")
                changes.append(candidate(package, kind, api, suite))
            except Stop as error:
                blocked.append(dict(name=name, reason_code=str(error)))
        result[kind] = dict(changes=changes, blocked=blocked)
    return result


def select(cache, api, component, suite):
    require(component in ("docker", distribution(suite)), "HOST_MISMATCH")
    result = inspect(cache, api, suite)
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
    require(sorted((candidate(p, component, api, suite) for p in actual), key=lambda v: v["name"])
            == sorted(changes, key=lambda v: v["name"]), "PACKAGE_SET_CHANGED")
    return changes


def commit(cache, api, component, changes, install, suite):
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
                with path.open("rb") as stream:
                    seen.add((file_digest(stream, "sha256").hexdigest(), info.st_size))
            require(seen == expected and len(fetcher.items) == len(seen), "PACKAGE_SET_CHANGED")
            require(sorted([candidate(p, component, api, suite) for p in cache.get_changes()], key=lambda v: v["name"])
                    == sorted(changes, key=lambda v: v["name"]), "PACKAGE_SET_CHANGED")
            def invoke():
                progress = apt.progress.base.InstallProgress()
                code = cache.install_archives(manager, progress)
                require(code == manager.RESULT_COMPLETED, "DPKG_INCOMPLETE")

            install(invoke)
    finally:
        fetcher.shutdown()
