"""P1 read-only observations. Never accepts an apply or resume operation."""
import json
from pathlib import Path
import signal
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import providers
import transport


def measure(call, source):
    try:
        return {"state": "OBSERVED", **call()}
    except transport.RateLimited as exc:
        return dict(state="UNKNOWN", reason="RATE_LIMIT", retry_after=exc.delay)
    except transport.Stop as exc:
        reason = str(exc)
        if reason == "STALE":
            return dict(state="STALE", reason=reason)
        if reason in {"SSH_UNKNOWN", "CF_PARTIAL", "S3_PARTIAL", "S3_LIMIT", "CONNECTOR_UNKNOWN",
                      "AMBIGUOUS_JSON", "RESPONSE_LIMIT", "HTTP_ERROR", "HOST_PARTIAL",
                      "RATE_LIMIT", "QUOTA", "CLOCK_UNKNOWN", "VERSION_UNKNOWN"}:
            return dict(state="UNKNOWN", reason=reason)
        return dict(state="BLOCKED", reason=reason)
    except (TimeoutError, transport.subprocess.TimeoutExpired):
        return dict(state="UNKNOWN", reason="TIMEOUT")
    except ModuleNotFoundError:
        return dict(state="BLOCKED", reason="SDK_REQUIRED")
    except Exception:
        return dict(state="UNKNOWN", reason=source + "_UNAVAILABLE")


def discover(profile, probe, cf_get, request, now):
    providers.validate(profile)
    cf, store = profile["cf"], profile["s3"]
    groups = {
        "hosts": measure(lambda: providers.hosts(profile, probe), "HOST"),
        "cf": measure(lambda: providers.cloudflare(profile, lambda path: cf_get(path, cf["token"])),
                      "CF") if cf else dict(state="SKIPPED"),
        "s3": measure(lambda: providers.objects(store, request, now), "S3") if store else dict(state="SKIPPED"),
    }
    if store:
        groups["s3"].update(backup_freshness="UNKNOWN", restore="UNKNOWN")
    states = {g["state"] for g in groups.values()}
    problems = states - {"OBSERVED", "SKIPPED"}
    result = envelope()
    result.update(groups, observed_at=now, expires_at=now + 300)
    if problems:
        reason = "PARTIAL" if "OBSERVED" in states else "UNAVAILABLE"
        action = "REVIEW_ACCESS" if "BLOCKED" in states else "RECHECK"
        if any(g.get("reason") in ("QUOTA", "RATE_LIMIT") for g in groups.values()):
            action = "WAIT_FOR_QUOTA"
        result.update(reason=reason, next=action)
    else:
        result.update(outcome="SUCCESS", reason="OBSERVED", next="REVIEW_OBSERVATIONS")
    return result


def envelope():
    return dict(schema="solo-vps.discovery.v1", mutation="NONE", outcome="BLOCKED", reason="PROFILE_INVALID",
                next="CHECK_PROFILE", guide=dict(version=1, agents="/etc/solo-vps/AGENTS.md",
                                                 infra="/etc/solo-vps/INFRA.md"))


class Deadline(BaseException):
    pass


def timeout(*_):
    raise Deadline()


def run(args):
    result = envelope()
    try:
        if args == ["--demo"]:
            import demo
            result = demo.simulate(discover)
            result["simulation"] = True
        elif len(args) == 2 and args[0] == "--read-only":
            profile = json.loads(transport.private(args[1]).read_bytes(), object_pairs_hook=transport.unique)
            signal.signal(signal.SIGALRM, timeout)
            signal.alarm(120)
            try:
                result = discover(profile, transport.ssh, transport.cf_get, transport.s3_request,
                                  int(time.time()))
            finally:
                signal.alarm(0)
        else:
            result["reason"] = "EXPLICIT_MODE_REQUIRED"
    except Deadline:
        result.update(reason="DEADLINE", next="REVIEW_TIMEOUT")
    except Exception:
        result = envelope()
    line = json.dumps(result, sort_keys=True, separators=(",", ":"))
    if len(line) >= 1024:
        return json.dumps(dict(envelope(), reason="OUTPUT_LIMIT")), 2
    return line, 0 if result["outcome"] == "SUCCESS" else 2


if __name__ == "__main__":
    line, code = run(sys.argv[1:])
    print(line)
    sys.exit(code)
