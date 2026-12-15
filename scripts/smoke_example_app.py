"""Build and exercise the Solo VPS sample on a local Linux Docker Engine."""

from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid


APP = Path(__file__).resolve().parents[1] / "examples/hello-app"
LABEL = "io.solo-vps.example-smoke"


class SmokeError(RuntimeError):
    pass


def require(condition, reason):
    if not condition:
        raise SmokeError(reason)


def local_endpoint(env):
    endpoint = env.get("DOCKER_HOST") or "unix:///var/run/docker.sock"
    require(env.get("DOCKER_CONTEXT", "") in ("", "default"), "select the default local Docker context")
    require(endpoint.startswith("unix:///") and not any(c in endpoint for c in "\r\n\x00"),
            "the example requires a local Docker Unix socket")
    return endpoint


def failure_hint(args, stderr):
    text = stderr.lower()
    if args[0] == "version":
        return "check the local daemon and your access to the Docker socket"
    if args[:2] == ("buildx", "version"):
        return "install the system Buildx plugin"
    if "no space left" in text:
        return "check free space in Docker storage"
    if "toomanyrequests" in text or "429 too many requests" in text:
        return "registry rate limit reached, wait before retrying"
    if "failed to resolve" in text or "failed to fetch" in text:
        return "check registry connectivity and image availability"
    if "rm" in args:
        return "inspect the named test resources before retrying cleanup"
    return "check Docker and the sample build prerequisites"


def docker_client(directory):
    endpoint = local_endpoint(os.environ)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DOCKER_", "BUILDX_", "BUILDKIT_"))}
    env.update(DOCKER_CONFIG=directory, DOCKER_HOST=endpoint)

    def run(*args, timeout=30):
        try:
            process = subprocess.run(["docker", *args], env=env, stdin=subprocess.DEVNULL,
                                     capture_output=True, timeout=timeout, text=True, check=False)
        except FileNotFoundError as exc:
            raise SmokeError("install Docker Engine and Buildx on the workstation") from exc
        except subprocess.TimeoutExpired as exc:
            raise SmokeError(f"docker {args[0]} timed out") from exc
        if process.returncode:
            action = " ".join(args[:2]) if args[0] in ("buildx", "container", "image") else args[0]
            raise SmokeError(f"docker {action} failed (exit {process.returncode}), {failure_hint(args, process.stderr)}")
        return process.stdout.strip()

    return run


def check_http(port, message):
    root = {"service": "solo-vps-hello", "status": "ok", "version": "1", "message": message}
    for method, path, code, expected in (
        ("GET", "/healthz", 200, {"status": "ok"}),
        ("HEAD", "/healthz", 200, None),
        ("GET", "/", 200, root),
        ("GET", "/missing", 404, {"status": "not_found"}),
    ):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            connection.request(method, path)
            reply = connection.getresponse()
            require(reply.status == code and reply.getheader("Cache-Control") == "no-store"
                    and reply.getheader("Content-Type", "").startswith("application/json"),
                    f"{method} {path} returned unexpected status or headers")
            if method == "HEAD":
                require(reply.getheader("Content-Length") == str(len(b'{"status":"ok"}')),
                        "unexpected HEAD Content-Length")
            else:
                body = reply.read(4097)
                require(len(body) <= 4096 and json.loads(body) == expected,
                        f"{method} {path} returned an unexpected body")
        finally:
            connection.close()


def check_running(run, container, message):
    deadline = time.monotonic() + 75
    while True:
        state = run("container", "inspect", "--format", "{{.State.Status}} {{.State.Health.Status}}", container)
        if state == "running healthy":
            break
        if state != "running starting":
            if state == "running unhealthy":
                raise SmokeError("the process is running but Docker reports unhealthy, check the image health probe")
            code = run("container", "inspect", "--format", "{{.State.ExitCode}}", container)
            if state.startswith("exited ") and code.isdigit():
                raise SmokeError(f"container exited with code {code} before readiness, check /app/app.py permissions")
            raise SmokeError("container did not stay running and healthy")
        require(time.monotonic() < deadline, "Docker health check timed out")
        time.sleep(1)
    binding = run("port", container, "8080/tcp")
    match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", binding)
    require(match and 0 < int(match[1]) <= 65535, "expected one loopback-only port")
    uid = run("exec", container, "python", "-c", "import os; print(os.getuid(), os.getgid())")
    require(uid == "65532 65532", "unexpected application user or group")
    check_http(int(match[1]), message)


def remove_owned(run, kind, name):
    """A timed-out CLI may have created the resource before losing its reply."""
    reference = name + ":local" if kind == "image" else name
    selector = "reference=" + reference if kind == "image" else f"name=^/{name}$"
    identity = run(kind, "ls", "--all", "--quiet", "--no-trunc", "--filter", selector)
    if not identity:
        return
    pattern = r"sha256:[0-9a-f]{64}" if kind == "image" else r"[0-9a-f]{64}"
    require(re.fullmatch(pattern, identity), f"ambiguous {kind} identity for {name}")
    owner = run(kind, "inspect", "--format", '{{index .Config.Labels "' + LABEL + '"}}', identity)
    require(owner == name, f"refusing to remove an unrelated {kind}")
    if kind == "image":
        require(run("image", "inspect", "--format", "{{.Id}}", reference) == identity, "image tag changed")
        run("image", "rm", reference)
    else:
        run("container", "rm", "--force", "--volumes", identity)


def smoke(run):
    name = "solo-vps-smoke-" + uuid.uuid4().hex
    tag = name + ":local"
    marker = f"{LABEL}={name}"
    version = run("version", "--format", "{{.Server.Version}}")
    require(version, "cannot read the local Docker Engine version")
    run("buildx", "version")
    print(f"Local Docker {version} · {name}", flush=True)

    with ExitStack() as cleanup:
        # One BuildKit state volume per run. Never prune shared Docker resources.
        run("buildx", "create", "--driver", "docker-container", "--name", name)
        cleanup.callback(run, "buildx", "rm", "--force", name, timeout=90)
        cleanup.callback(remove_owned, run, "image", name)
        run("buildx", "build", "--builder", name, "--load", "--pull", "--label", marker,
            "--tag", tag, str(APP), timeout=600)
        image = run("image", "inspect", "--format", "{{.Id}}", tag)
        require(re.fullmatch(r"sha256:[a-f0-9]{64}", image), "missing local image identity")
        cleanup.callback(remove_owned, run, "container", name)
        container = run("create", "--name", name, "--pull", "never", "--label", marker, "--read-only",
                        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                        "--publish", "127.0.0.1::8080", "--env", f"APP_MESSAGE={name}", image)
        require(re.fullmatch(r"[a-f0-9]{64}", container), "missing local container identity")
        for attempt in range(2):
            run("start", container)
            check_running(run, container, name)
            run("stop", "--time", "10", container)
            result = run("container", "inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", container)
            require(result == "exited 0", "the application did not stop cleanly")
            print(f"PASS start {attempt + 1} · healthy · uid/gid 65532 · GET/HEAD/404 · SIGTERM exit 0", flush=True)
    print(f"PASS {image} · test container, image tag and builder removed")


def interrupted(_signum, _frame):
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, interrupted)
    try:
        with tempfile.TemporaryDirectory(prefix="solo-vps-example-") as directory:
            smoke(docker_client(directory))
    except SmokeError as exc:
        print(f"STOP {exc}", file=sys.stderr)
        return 2
    except (http.client.HTTPException, OSError, ValueError):
        print("STOP could not verify the local engine or application response", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("STOP interrupted", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
