"""Account for Docker requests made by the reviewed native Traefik operation."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


RECORD = "docker-outcome.jsonl"
CONFIG = "docker-config"
MAX_RECORD = 1024 * 1024
HEADER = b'{"schema_version":1}\n'
OPEN_SAFE = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
DOCKER = Path("/usr/bin/docker")
SUDO = "/usr/bin/sudo"
SOCKET = "unix:///var/run/docker.sock"
CLIENT_ENV = {"HOME": "/root", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}
COMPOSE = "/data/coolify/proxy/docker-compose.yml"
PROXY = "coolify-proxy"
PAGES = "coolify-proxy-error-pages"
LOGROTATE = "coolify-proxy-logrotate"
ID = re.compile(r"[0-9a-f]{64}")
SHORT_ID = re.compile(r"[0-9a-f]{12}(?:[0-9a-f]{52})?")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
IMAGE = re.compile(r"traefik:v?[0-9]+\.[0-9]+(?:\.[0-9]+)?@sha256:[0-9a-f]{64}")
CHECKPOINT = re.compile(r"/var/lib/solo-vps/checkpoints/proxy-[A-Za-z0-9_-]{1,64}/previous-image\.tar")
NETWORK = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")
NETWORKS = "{{range $network, $_ := .NetworkSettings.Networks}}{{println $network}}{{end}}"
GATEWAYS = "{{range .IPAM.Config}}{{.Gateway}} {{end}}"
# These read formats are only reachable through the private Python collector.
# They do not extend the native shell's accepted Docker command surface.
INVENTORY_LIMIT = 256
INVENTORY_BYTES = 1024 * 1024
OWNER_LABELS = (
    "coolify.type", "coolify.serviceUuid", "coolify.service.subUuid",
    "com.docker.compose.project", "com.docker.compose.service",
)
PEER_FORMAT = (
    '{"id":{{json .Id}},"name":{{json .Name}},"running":{{json .State.Running}},'
    '"managed":{{json (index .Config.Labels "coolify.managed")}},"labels":{' +
    ','.join(f'"{label}":{{{{json (index .Config.Labels "{label}")}}}}' for label in OWNER_LABELS) +
    '},"attachments":{{json .NetworkSettings.Networks}}}'
)
NETWORK_FORMAT = (
    '{"name":{{json .Name}},"id":{{json .Id}},"driver":{{json .Driver}},'
    '"scope":{{json .Scope}},"internal":{{json .Internal}},"containers":{{json .Containers}}}'
)

WRITERS = {
    "compose-pull", "compose-up", "error-page-run", "image-load", "image-pull", "image-save",
    "network-connect", "network-create", "network-remove", "proxy-version",
    "container-remove", "container-start", "container-stop",
}
CONTAINER_WRITERS = {
    ("stop", "--timeout=30", PROXY), ("stop", "--time=30", PROXY),
    ("rm", "-f", PROXY), ("rm", "-f", PAGES), ("rm", "-f", LOGROTATE), ("start", PAGES),
    ("exec", PROXY, "traefik", "version"),
}


class GuardError(ValueError):
    pass


def _result(status):
    return subprocess.CompletedProcess((), status, "", "")


def _network_name(name):
    return NETWORK.fullmatch(name) is not None and name not in {"bridge", "host", "none", "default"}


def _record(fd, value):
    data = (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    if os.write(fd, data) != len(data):
        raise GuardError("partial Docker outcome record")
    os.fsync(fd)


def _fingerprint(identity):
    return hashlib.sha256(identity.encode("ascii")).hexdigest()


def _finished(fd):
    history = bytearray()
    while len(history) <= MAX_RECORD:
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        history.extend(chunk)
    if len(history) > MAX_RECORD or not history.startswith(HEADER) or not history.endswith(b"\n"):
        raise GuardError("invalid Docker outcome record")
    pending = None
    created_networks = set()
    for line in history[len(HEADER):].splitlines():
        event = json.loads(line)
        if not isinstance(event, dict):
            raise GuardError("invalid Docker outcome event")
        command = event.get("command")
        if type(command) is not str or command not in WRITERS:
            raise GuardError("unknown Docker outcome")
        if pending is None and event == {"event": "entered", "command": command}:
            pending = command
            continue
        expected = {"event": "succeeded", "command": pending}
        if pending == "network-create":
            identity = event.get("network")
            if type(identity) is not str or ID.fullmatch(identity) is None:
                raise GuardError("invalid network creation evidence")
            expected["network"] = identity
            created_networks.add(identity)
        if command != pending or event != expected:
            raise GuardError("invalid Docker request sequence")
        pending = None
    if pending is not None:
        raise GuardError("unresolved Docker request")
    return created_networks


class DockerOutcome:
    def __init__(self, directory, *, binary=DOCKER, runner=subprocess.run, owner_uid=0, network_ids=None):
        self.directory = Path(directory)
        self.binary = Path(binary)
        self.runner = runner
        self.owner_uid = owner_uid
        self.network_ids = None
        if network_ids is not None:
            self.bind_network_ids(network_ids)
        if not self.directory.is_absolute() or not self.binary.is_absolute():
            raise GuardError("Docker guard paths must be absolute")

    def bind_network_ids(self, value):
        if (not isinstance(value, dict) or len(value) > INVENTORY_LIMIT
                or any(not _network_name(name) or not isinstance(identity, str) or not ID.fullmatch(identity)
                       for name, identity in value.items())
                or len(set(value.values())) != len(value)
                or self.network_ids not in (None, {})):
            raise GuardError("Invalid or already bound network identities")
        self.network_ids = dict(value)

    def _verify_network_ids(self, timeout):
        if self.network_ids is None:
            return
        if not self.network_ids:
            raise GuardError("Network proof has not been bound")
        found = {}
        rows = self._inventory_lines(self._observe((
            "network", "ls", "--no-trunc", "--format", "{{.ID}} {{.Name}}",
        ), timeout))
        for row in rows:
            identity, name = row.split(" ", 1)
            if name in self.network_ids:
                if name in found or self.network_ids[name] != identity:
                    raise GuardError("Qualified network identity changed")
                found[name] = identity
        if found != self.network_ids:
            raise GuardError("Qualified network is missing")

    @contextmanager
    def _directory(self):
        if os.geteuid() != self.owner_uid:
            raise GuardError("unexpected Docker guard user")
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | OPEN_SAFE)
        try:
            self._check(os.fstat(fd), stat.S_ISDIR, 0o700)
            yield fd
        finally:
            os.close(fd)

    def _check(self, info, kind, mode):
        if not kind(info.st_mode) or info.st_uid != self.owner_uid or stat.S_IMODE(info.st_mode) != mode:
            raise GuardError("unsafe Docker guard path")

    def initialize(self):
        """Start a new outcome ledger in the already-created private scope."""
        with self._directory() as directory:
            os.mkdir(CONFIG, 0o700, dir_fd=directory)
            fd = os.open(RECORD, os.O_WRONLY | os.O_CREAT | os.O_EXCL | OPEN_SAFE, 0o600, dir_fd=directory)
            try:
                _record(fd, {"schema_version": 1})
                os.fsync(directory)
            finally:
                os.close(fd)

    @contextmanager
    def _ledger(self):
        with self._directory() as directory:
            self._check(os.stat(CONFIG, dir_fd=directory, follow_symlinks=False), stat.S_ISDIR, 0o700)
            fd = os.open(RECORD, os.O_RDWR | os.O_APPEND | OPEN_SAFE, dir_fd=directory)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                opened = os.fstat(fd)
                self._check(opened, stat.S_ISREG, 0o600)
                if opened.st_nlink != 1 or not os.path.samestat(
                    opened, os.stat(RECORD, dir_fd=directory, follow_symlinks=False),
                ):
                    raise GuardError("Docker outcome record changed")
                yield fd
            finally:
                os.close(fd)

    def clean(self):
        """Report whether the durable ledger contains a verified result for each request."""
        try:
            with self._ledger() as fd:
                _finished(fd)
                os.fsync(fd)
        except (OSError, ValueError, RecursionError):
            return False
        return True

    def pristine(self):
        """Prove that no request entered the Docker ledger."""
        try:
            with self._ledger() as fd:
                if os.read(fd, len(HEADER) + 1) != HEADER:
                    return False
                os.fsync(fd)
        except (OSError, ValueError):
            return False
        return True

    def _docker(self, argv, *, input=None, timeout=240):
        return self.runner(
            [str(self.binary), "--host", SOCKET, "--config", str(self.directory / CONFIG), *argv],
            input=input, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=timeout,
            cwd="/", env=CLIENT_ENV,
        )

    def _observe(self, argv, timeout, input=None):
        result = self._docker(argv, input=input, timeout=timeout)
        if result.returncode != 0:
            raise GuardError("Docker pre-observation failed")
        return result.stdout

    def _container(self, name, timeout):
        result = self._observe((
            "container", "ls", "--all", "--no-trunc", "--filter", f"name=^/{name}$", "--format", "{{.ID}}",
        ), timeout).splitlines()
        if not result:
            return None
        if len(result) != 1 or not ID.fullmatch(result[0]):
            raise GuardError("ambiguous Docker container identity")
        identity = result[0]
        details = json.loads(self._observe(("container", "inspect", "--format", "{{json .}}", identity), timeout))
        labels = details["Config"]["Labels"]
        image = details["Config"]["Image"]
        if name == PROXY:
            owned = (labels.get("coolify.proxy") == "true" and image.startswith("traefik:") and
                     labels.get("com.docker.compose.service") == "traefik")
        elif name == PAGES:
            owned = labels.get("coolify.managed") == "true" and image == "busybox:musl"
        else:
            owned = labels.get("com.docker.compose.service") == "traefik-logrotate" and image == "alpine:3.24"
        if not owned or details["Id"] != identity or details["Name"] != f"/{name}":
            raise GuardError("unexpected Docker container ownership")
        return details

    def _network(self, name, timeout):
        rows = self._observe(("network", "ls", "--no-trunc", "--format", "{{.ID}} {{.Name}}"), timeout)
        matches = []
        for row in rows.splitlines():
            identity, actual = row.split(" ", 1)
            if actual == name:
                matches.append(identity)
        if self.network_ids is not None and (
                name not in self.network_ids or matches != [self.network_ids[name]]):
            raise GuardError("Qualified network identity changed")
        if not matches:
            return None
        if len(matches) != 1 or not ID.fullmatch(matches[0]):
            raise GuardError("ambiguous Docker network identity")
        return matches[0]

    @staticmethod
    def _inventory_lines(raw):
        if not isinstance(raw, str) or len(raw.encode("utf-8")) > INVENTORY_BYTES:
            raise GuardError("Docker inventory exceeds its bound")
        rows = raw.splitlines()
        if len(rows) > INVENTORY_LIMIT:
            raise GuardError("Docker inventory exceeds its bound")
        return rows

    @staticmethod
    def _attachments(raw):
        if not isinstance(raw, dict) or len(raw) > INVENTORY_LIMIT:
            raise GuardError("Invalid Docker attachment projection")
        return {
            name: {"id": endpoint["NetworkID"], "endpoint": endpoint["EndpointID"]}
            for name, endpoint in raw.items()
        }

    def network_inventory(self, required_names, *, timeout=30):
        # Read an operation-private inventory; no caller-controlled argv.
        # The classifier validates identities and ownership against the native model.
        if (not isinstance(required_names, (list, tuple, set, frozenset))
                or len(required_names) > INVENTORY_LIMIT
                or any(not isinstance(name, str) or not _network_name(name) for name in required_names)):
            raise GuardError("Invalid required network set")
        required = set(required_names)
        with self._ledger() as fd:
            _finished(fd)
            proxy_details = self._container(PROXY, timeout)
            proxy = None
            if proxy_details is not None:
                if proxy_details["State"]["Running"] is not True:
                    raise GuardError("Proxy attachment state cannot be verified")
                proxy = {"id": proxy_details["Id"],
                         "attachments": self._attachments(proxy_details["NetworkSettings"]["Networks"])}
                required.update(proxy["attachments"])
            managed = self._inventory_lines(self._observe((
                "ps", "-a", "--no-trunc", "--filter", "label=coolify.managed=true", "--format", "{{.ID}}",
            ), timeout))
            if len(set(managed)) != len(managed) or any(ID.fullmatch(i) is None for i in managed):
                raise GuardError("Ambiguous managed container inventory")
            peers = []
            identities = set(managed) - ({proxy["id"]} if proxy is not None else set())
            seen = set()
            if identities:
                rows = self._inventory_lines(self._observe((
                    "container", "inspect", "--format", PEER_FORMAT, *sorted(identities),
                ), timeout))
                for raw in rows:
                    item = json.loads(raw)
                    if (not isinstance(item, dict)
                            or item.keys() != {"id", "name", "running", "managed", "labels", "attachments"}
                            or item["id"] not in identities or item["id"] in seen
                            or item["name"] == "/coolify-proxy" or item["managed"] != "true"
                            or type(item["running"]) is not bool
                            or not isinstance(item["labels"], dict) or item["labels"].keys() - set(OWNER_LABELS)):
                        raise GuardError("Unexpected managed container inventory")
                    seen.add(item["id"])
                    labels = {key: value for key, value in item["labels"].items() if value not in (None, "")}
                    attachments = self._attachments(item["attachments"])
                    peers.append({"id": item["id"], "running": item["running"],
                                  "labels": labels, "attachments": attachments})
                    required.update(attachments.keys() - {"bridge", "host", "none", "default"})
                if seen != identities:
                    raise GuardError("Incomplete managed container inventory")
            if len(required) > INVENTORY_LIMIT:
                raise GuardError("Docker network inventory exceeds its bound")
            network_ids, all_ids = {}, set()
            for line in self._inventory_lines(self._observe((
                "network", "ls", "--no-trunc", "--format", "{{.ID}} {{.Name}}",
            ), timeout)):
                identity, name = line.split(" ", 1)
                if ID.fullmatch(identity) is None or name in network_ids or identity in all_ids:
                    raise GuardError("Ambiguous Docker network inventory")
                network_ids[name] = identity
                all_ids.add(identity)
            if not required or not required <= network_ids.keys():
                raise GuardError("A required Docker network is absent")
            networks = []
            observed = set()
            rows = self._inventory_lines(self._observe((
                "network", "inspect", "--format", NETWORK_FORMAT,
                *(network_ids[name] for name in sorted(required)),
            ), timeout))
            for raw in rows:
                item = json.loads(raw)
                if (not isinstance(item, dict)
                        or item.keys() != {"name", "id", "driver", "scope", "internal", "containers"}
                        or item["name"] not in required or item["name"] in observed
                        or item["id"] != network_ids[item["name"]]):
                    raise GuardError("Docker network identity changed during observation")
                containers = item.pop("containers")
                if containers is None:
                    containers = {}
                if not isinstance(containers, dict) or len(containers) > INVENTORY_LIMIT:
                    raise GuardError("Invalid Docker network endpoint inventory")
                item["endpoints"] = {identity: endpoint["EndpointID"] for identity, endpoint in containers.items()}
                networks.append(item)
                observed.add(item["name"])
            if observed != required:
                raise GuardError("Incomplete Docker network inventory")
            return {"proxy": proxy, "peers": peers, "networks": networks}

    def _mutate(self, fd, command, argv, *, input=None, timeout):
        if self.network_ids == {}:
            raise GuardError("Network proof has not been bound")
        _record(fd, {"event": "entered", "command": command})
        result = self._docker(argv, input=input, timeout=timeout)
        if result.returncode == 0:
            done = {"event": "succeeded", "command": command}
            if command == "network-create":
                identity = result.stdout.strip()
                if not ID.fullmatch(identity):
                    raise GuardError("unexpected Docker network creation response")
                done["network"] = _fingerprint(identity)
            _record(fd, done)
        return result

    def preflight_read(self, argv, *, input=None, timeout=30):
        # No writer dispatch or ledger mutation, even on a rejected request.
        argv = tuple(argv)
        with self._ledger() as fd:
            _finished(fd)
            if argv == ("exec", PROXY, "traefik", "version"):
                details = self._container(PROXY, timeout)
                if details is None or details["State"]["Running"] is not True:
                    raise GuardError("Proxy version cannot be verified")
                argv = ("exec", details["Id"], "traefik", "version")
            elif not self._read_only(argv):
                raise GuardError("Command is not a preflight observation")
            return self._observe(argv, timeout, input)

    def execute(self, argv, *, input=None, capture_output=False, timeout=240):
        """Run an allowed Docker invocation, with private output for its caller."""
        try:
            with self._ledger() as fd:
                created = _finished(fd)
                try:
                    result = self._execute(fd, tuple(argv), created, input, timeout)
                except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError, subprocess.SubprocessError):
                    _record(fd, {"event": "blocked"})
                    return _result(125)
        except (OSError, ValueError, RecursionError):
            return _result(125)
        if not capture_output:
            return _result(result.returncode)
        return result

    def _execute(self, fd, argv, created, input, timeout):
        if argv in (("compose", "-f", COMPOSE, "pull"), ("compose", "-f", COMPOSE, "up", "-d", "--wait", "--remove-orphans")):
            if argv[3] == "up":
                self._verify_network_ids(timeout)
            return self._mutate(fd, "compose-" + argv[3], argv, timeout=timeout)
        if len(argv) == 2 and argv[0] == "pull" and IMAGE.fullmatch(argv[1]):
            return self._mutate(fd, "image-pull", argv, timeout=timeout)
        if (len(argv) == 4 and argv[:3] == ("image", "load", "--input") and CHECKPOINT.fullmatch(argv[3])):
            return self._mutate(fd, "image-load", argv, timeout=timeout)
        if (len(argv) == 5 and argv[:3] == ("image", "save", "--output") and
                CHECKPOINT.fullmatch(argv[3]) and DIGEST.fullmatch(argv[4])):
            return self._mutate(fd, "image-save", argv, timeout=timeout)
        if argv in CONTAINER_WRITERS:
            return self._container_command(fd, argv, timeout)
        if argv[:1] == ("network",):
            return self._network_command(fd, argv, created, timeout)
        if argv == (
            "run", "-d", "--name", PAGES, "--network", "coolify", "--restart", "unless-stopped",
            "--label", "coolify.managed=true", "-v", "/data/coolify/proxy/error-pages:/www:ro",
            "busybox:musl", "httpd", "-f", "-p", "80", "-h", "/www",
        ):
            network = self._network("coolify", timeout)
            if network is None:
                raise GuardError("required Docker network is absent")
            return self._mutate(fd, "error-page-run", (*argv[:5], network, *argv[6:]), timeout=timeout)
        if self._read_only(argv):
            return subprocess.CompletedProcess((), 0, self._observe(argv, timeout, input), "")
        if argv == ("inspect", "--format=" + NETWORKS):
            return _result(1)
        raise GuardError("Docker command is outside the reviewed operation")

    def _container_command(self, fd, argv, timeout):
        action = argv[0]
        target = PROXY if action == "exec" else argv[-1]
        details = self._container(target, timeout)
        if details is None:
            return _result(1 if action in {"exec", "start"} else 0)
        running = details["State"]["Running"]
        if type(running) is not bool:
            raise GuardError("unknown Docker container state")
        if (action == "start" and running) or (action == "stop" and not running):
            return _result(0)
        if action == "exec" and not running:
            return _result(1)
        identity = details["Id"]
        if action == "exec":
            return self._mutate(fd, "proxy-version", ("exec", identity, *argv[2:]), timeout=timeout)
        if target == PROXY:
            self._verify_network_ids(timeout)
        command = "container-" + {"rm": "remove", "start": "start", "stop": "stop"}[action]
        return self._mutate(fd, command, (*argv[:-1], identity), timeout=timeout)

    def _network_command(self, fd, argv, created, timeout):
        operation = argv[1:2]
        if self.network_ids is not None and operation in (("create",), ("rm",)):
            raise GuardError("Network creation/removal is outside the qualified profile")
        if len(argv) == 4 and operation == ("connect",) and argv[3] == PROXY and _network_name(argv[2]):
            name = argv[2]
            details = self._container(PROXY, timeout)
            network = self._network(name, timeout)
            if network is None or details is None:
                raise GuardError("network connection identity is absent")
            attached = details["NetworkSettings"]["Networks"].get(name)
            if attached is not None and attached["NetworkID"] == network:
                return _result(0)
            if attached is not None:
                raise GuardError("network attachment identity changed")
            return self._mutate(fd, "network-connect", ("network", "connect", network, details["Id"]), timeout=timeout)
        if operation == ("create",) and argv[2:-1] in (("--attachable",), ("--attachable", "--ipv6")) and _network_name(argv[-1]):
            if self._network(argv[-1], timeout) is not None:
                raise GuardError("network name changed during native creation")
            return self._mutate(fd, "network-create", argv, timeout=timeout)
        if operation == ("rm",) and len(argv) == 3 and _network_name(argv[-1]):
            network = self._network(argv[-1], timeout)
            if network is None or _fingerprint(network) not in created:
                raise GuardError("network was not created by this operation")
            return self._mutate(fd, "network-remove", ("network", "rm", network), timeout=timeout)
        if (operation == ("inspect",) and (len(argv) == 3 or (len(argv) == 5 and argv[2:4] == ("--format", GATEWAYS)))
                and _network_name(argv[-1])):
            network = self._network(argv[-1], timeout)
            if network is None:
                return _result(1)
            return subprocess.CompletedProcess((), 0, self._observe((*argv[:-1], network), timeout), "")
        raise GuardError("Docker network command is outside the reviewed operation")

    @staticmethod
    def _read_only(argv):
        if argv in (
            ("version", "--format", "{{.Server.Version}}"),
            ("ps", "-a", "--format", "{{.Names}}"),
            ("ps", "-a", "--filter", "label=coolify.managed=true", "--format", "{{.ID}}"),
            ("container", "ls", "--all", "--filter", "name=^/coolify-proxy$", "--format", "{{.ID}}"),
            ("container", "inspect", PROXY),
            ("inspect", "--format", "{{json .}}", PROXY),
            ("inspect", '--format={{json .NetworkSettings.Networks }}', PROXY),
            ("inspect", PROXY, "--format", "{{.Config.Image}}"),
            ("inspect", PROXY, "--format", '{{index .Config.Labels "org.opencontainers.image.version"}}'),
            ("compose", "--project-directory", "/data/coolify/proxy", "-f", "-", "config", "--format", "json"),
            ("compose", "--project-directory", "/data/coolify/proxy", "-f", "-", "config", "--quiet"),
        ):
            return True
        if len(argv) == 3 and argv[:2] == ("image", "inspect"):
            return DIGEST.fullmatch(argv[2]) is not None or IMAGE.fullmatch(argv[2]) is not None
        if len(argv) >= 3 and argv[0] == "inspect" and argv[-1] == "--format=" + NETWORKS:
            return all(SHORT_ID.fullmatch(identity) for identity in argv[1:-1])
        return False


def bridge_main(directory, binary, argv=None, *, network_ids=None):
    """Enter the guard from a privileged, operation-scoped Docker executable."""
    argv = sys.argv[1:] if argv is None else argv
    if os.geteuid() != 0:
        try:
            os.execve(SUDO, [SUDO, "-n", "--", str(DOCKER), *argv], CLIENT_ENV)
        except OSError:
            return 125
    result = DockerOutcome(directory, binary=binary, network_ids=network_ids).execute(argv, capture_output=True)
    if result.stdout:
        try:
            sys.stdout.write(result.stdout)
            sys.stdout.flush()
        except BrokenPipeError:
            # Native Coolify uses grep -q, which can close the pipe early.
            with open(os.devnull, "wb") as sink:
                os.dup2(sink.fileno(), sys.stdout.fileno())
    return result.returncode
