"""Compare immutable published integrations with one observation. Never execute an update."""

from datetime import datetime, timezone
import re

from scripts import operator_release as releases
from scripts.operator_queries import ACTIONS, runtime_checks_passed, status_response
from scripts.operator_update import make_plan, PlanError


MAX_STEPS = 8
# Observation only. These Docker Hub identities are deliberately outside the
# approved upgrade manifest. See reviews/2026-12-17-traefik-382.md.
TRAEFIK_382_INDEX = "sha256:941d9c397e4e3a22376d0c7d188c441375f42ff6314330a67ab9ea5a21c32968"
TRAEFIK_382_CONFIG = "sha256:9f6c66fbd3466464626ff2f584026e83e034af24e77ba2fe3ba328eb6a07a2a5"
TRAEFIK_383_INDEX = "sha256:1b619d8d1a5b81c0669c88bb131d09e8fbf578f5105e6d4bc516121ef7db0a09"
TRAEFIK_383_CONFIG = "sha256:2a571719e34b95bef2c4a449f503f73547829fbacdc9eb96f4035f18eb3f0634"
OBSERVED_PROXIES = {
    "3.8.2": (TRAEFIK_382_INDEX, TRAEFIK_382_CONFIG),
    "3.8.3": (TRAEFIK_383_INDEX, TRAEFIK_383_CONFIG),
}
SENTINEL_110_IDS = {
    "sha256:e65a3d3eed064f7431fd51695b69485fb2d1eddda514621f9178fd598654ac6c",
    "sha256:2029ffc61d13758f7879caa56b91f7eb1e06132165528d20e7077106bc7e6df4",
}
ACTIONS_BY_REASON = {
    **ACTIONS,
    "CURRENT": "NONE",
    "UPSTREAM_NEWER": "WAIT_FOR_REVIEW",
    "IMAGE_IDS_UNAVAILABLE": "REVIEW_ARCHITECTURE",
    "LOCAL_ONLY": "CHECK_ONLINE",
    "ROUTE_FOUND": "PREVIEW_FIRST_STEP",
    "TAG_COMPARISON": "CHECK_HOST",
    "HISTORY_INCOMPLETE": "REVIEW_RELEASE",
    "MANIFEST_INCOMPLETE": "REVIEW_RELEASE",
    "UNQUALIFIED_RELEASE": "REVIEW_RELEASE",
    "ORIGIN_MISMATCH": "REVIEW_RELEASE",
    "PROXY_STEP_REQUIRED": "REVIEW_PROXY",
    "SENTINEL_MISMATCH": "REVIEW_SENTINEL",
    "SENTINEL_UNKNOWN": "REVIEW_SENTINEL",
    "PROXY_IDENTITY": "REVIEW_PROXY",
}
ADVICE = {
    "RETRY_LATER": "GitHub API rate limit reached. Wait before retrying. Use versions --offline for local registration.",
    "NONE": "The observed platform matches the latest reviewed Solo VPS release.",
    "WAIT_FOR_REVIEW": "Keep the reviewed version. Wait for Solo VPS to qualify the newer Coolify release.",
    "REVIEW_ARCHITECTURE": "Image IDs are qualified for x86_64 only. Check the host architecture and release preflight.",
    "CHECK_ONLINE": "Run bin/solo-vps versions online to check the host and published releases.",
    "PREVIEW_FIRST_STEP": "Review the first release and its recovery requirements. Preview only the first step.",
    "CHECK_HOST": "Check the registered installation with bin/solo-vps versions before planning.",
    "REVIEW_RELEASE": "Stop at the first unverified transition. Check the published Solo VPS release notes.",
    "REVIEW_PROXY": "Check the separate Traefik transition and image identities before any platform change.",
    "REVIEW_SENTINEL": "Verify the Sentinel URL, running image and dashboard sync in the release preflight.",
    "REVIEW_REGISTRATION": "Check registration or use bin/solo-vps versions --from-tag vX.Y.Z for a release comparison.",
    "REVIEW_OPERATION": "Reconcile the pending operation or reservation before planning.",
    "CHECK_CONNECTION": "Check workstation access to the host and repeat the observation.",
    "REFRESH_STATUS": "Check the controller clock and request a fresh observation.",
    "REVIEW_VERSIONS": "Reconcile the running containers and managed markers with the registered source.",
    "CHECK_RUNTIME": "Resolve failed or incomplete runtime checks before planning.",
    "CHECK_CONTROLLER": "Check the controller files and tools.",
}


def number(tag):
    if not isinstance(tag, str) or len(tag) > 64 or not releases.TAG_PATTERN.fullmatch(tag):
        raise releases.ReleaseError("expected an exact release version")
    return tuple(map(int, tag.removeprefix("v").split(".")))


def describe(identity, manifest):
    """Only version data is public. Never project arbitrary evidence text or a storage path."""
    number(identity["tag"])
    level = manifest["qualification"]["level"]
    return {
        "tag": identity["tag"], "coolify": manifest["version"],
        "upgrade_from": manifest["upgrade_from"]["version"],
        "traefik": manifest.get("proxy", {}).get("version"),
        "sentinel": manifest["sentinel"]["version"],
        "qualification": level if re.fullmatch(r"V[0-5]", level) else None,
    }


def incomplete(manifest):
    if "proxy" not in manifest:
        return "MANIFEST_INCOMPLETE"
    evidence = manifest["qualification"]
    if evidence["level"] not in ("V3", "V4", "V5") or not evidence["evidence"].strip():
        return "UNQUALIFIED_RELEASE"
    return None


def image_ids(spec):
    return {spec["image_id_x86_64"], spec.get("image_config_id_x86_64")} - {None}


def same_agent(source, required):
    return (source["version"] == required["version"] and source["registry"] == required["registry"]
            and image_ids(source) == image_ids(required))


def transition(previous, target):
    """Compare two real manifests. No future host is ever simulated to get a plan."""
    issue = incomplete(target)
    if issue:
        return issue
    platform_change = previous["version"] != target["version"]
    origin = target["upgrade_from"] if platform_change else target
    if previous["version"] != origin["version"]:
        return "NO_DIRECT_TRANSITION"
    if any(previous[key] != origin[key] for key in ("registry", "realtime")):
        return "ORIGIN_MISMATCH"
    if not platform_change and previous["artifacts"] != target["artifacts"]:
        return "ORIGIN_MISMATCH"
    agent = previous["sentinel"]
    accepted = platform_change and origin["sentinel"].get("accept_target") and same_agent(agent, target["sentinel"])
    if not same_agent(agent, origin["sentinel"]) and not accepted:
        return "SENTINEL_MISMATCH"
    left, right = previous["proxy"], target["proxy"]
    if left["image"] != right["image"] or image_ids(left) != image_ids(right):
        return "PROXY_STEP_REQUIRED"
    return None


def published_window(start, latest):
    """Reject missing endpoints, moved aliases and truncated or ambiguous history."""
    ordered = sorted(releases.published_tags(), key=number)
    if (start not in ordered or not ordered or ordered[-1] != latest
            or len(set(map(number, ordered))) != len(ordered)):
        raise releases.ReleaseError("release history cannot establish the complete interval")
    return ordered[ordered.index(start) + 1:]


def route(doc, start, latest):
    """Return the first candidate for a real preflight. Keep only a verified prefix on failure."""
    current, previous = start
    final, _ = latest
    start_tag, end_tag = current["tag"], final["tag"]
    problem = incomplete(previous)
    if problem:
        doc["blocked_at"] = {"tag": start_tag}
        return problem, None
    if number(start_tag) >= number(end_tag):
        if any(current[key] != final[key] for key in ("tag", "commit", "manifest_sha256", "fingerprint")):
            doc["blocked_at"] = {"tag": start_tag}
            return "RELEASE_UNVERIFIED", None
        return None, None
    try:
        tags = published_window(start_tag, end_tag)
    except releases.GitHubRateLimit:
        raise
    except releases.ReleaseError:
        return "HISTORY_INCOMPLETE", None
    first = None
    for index, tag in enumerate(tags):
        doc["blocked_at"] = {"tag": tag, "from": previous["version"]}
        if index >= MAX_STEPS:
            return "HISTORY_INCOMPLETE", first
        try:
            identity, target = latest if tag == end_tag else releases.target_release(tag)
        except releases.GitHubRateLimit:
            raise
        except releases.ReleaseError:
            return "RELEASE_UNVERIFIED", first
        if identity["tag"] != tag or identity["commit"] == current["commit"]:
            return "RELEASE_UNVERIFIED", first
        problem = transition(previous, target)
        if problem:
            if problem == "NO_DIRECT_TRANSITION":
                doc["blocked_at"]["required_from"] = target["upgrade_from"]["version"]
            if problem == "PROXY_STEP_REQUIRED":
                doc["blocked_at"].update(proxy_from=previous["proxy"]["version"], proxy_to=target["proxy"]["version"])
            return problem, first
        step = {
            "tag": tag, "from": previous["version"], "to": target["version"],
            "kind": "SOURCE_ONLY" if previous["version"] == target["version"] else "COOLIFY_UPGRADE",
            "qualification": target["qualification"]["level"],
        }
        doc["steps"].append(step)
        doc["blocked_at"] = None
        first = first or (identity, target)
        current, previous = identity, target
    return None, first


def installed(observation):
    runtime = observation["runtime"]
    return {
        "architecture": observation.get("architecture"),
        "coolify": runtime["observed_coolify"] if runtime["observation"] == "OBSERVED" else None,
        "managed": observation["managed_version"],
        "traefik": runtime["traefik"]["observed_version"],
        "sentinel": (observation.get("sentinel") or {}).get("version"),
        "reboot_required": observation.get("reboot_required"),
    }


def matches_agent(agent, spec):
    registries = {"docker.io", "ghcr.io"} if spec["registry"] == "ghcr.io" else {"docker.io"}
    return (agent["version"] == spec["version"] and agent["registry"] in registries
            and agent["image_id"] in image_ids(spec))


def host_blocker(doc, record, active, observation, phase, sentinel_url, first, now):
    status = status_response(record["release"], active, observation, phase, now=now)
    doc.update(freshness=status["freshness"], observed_at=status["observed_at"], drift=status["drift"])
    if not status["request_ok"]:
        return status["reason_code"]
    agent = observation.get("sentinel")
    if not agent or not agent["version"] or not agent["image_id"]:
        return "SENTINEL_UNKNOWN"
    if observation.get("architecture") != "x86_64":
        return "IMAGE_IDS_UNAVAILABLE"
    if observation["runtime"]["traefik"]["image_id"] not in image_ids(active["proxy"]):
        return "PROXY_IDENTITY"
    early = (first and first[1]["version"] != active["version"]
             and first[1]["upgrade_from"]["sentinel"].get("accept_target")
             and matches_agent(agent, first[1]["sentinel"]))
    if (agent["health"] != "healthy" or agent["state"] != "running"
            or not (matches_agent(agent, active["sentinel"]) or early)):
        return "SENTINEL_MISMATCH"
    if first:
        try:
            make_plan(record, observation, *first, sentinel_url, now=now)
        except PlanError as exc:
            return exc.reason_code
    return None


def result(doc, reason, ok=False):
    return {
        "schema": "solo-vps.versions.v1", "request_ok": ok, "exit_code": 0 if ok else 2,
        "reason_code": reason, "next_action": ACTIONS_BY_REASON[reason], "executable": False, **doc,
    }


def proxy_compatibility(doc, observation, active):
    """Explain a verified running proxy without granting an upgrade origin."""
    if (doc.get("drift") != ["traefik"] or observation.get("architecture") != "x86_64"
            or not runtime_checks_passed(observation) or not active
            or active["version"] != "4.7.10" or active["proxy"]["version"] != "3.7.16"):
        return None
    proxy = observation["runtime"]["traefik"]
    ids = OBSERVED_PROXIES.get(proxy["observed_version"])
    if not ids or proxy["digest"] != ids[0] or proxy["image_id"] not in ids:
        return None
    return {"running": proxy["observed_version"], "upgrade_pin": "3.7.16", "health": "healthy",
            "eligibility": "NO_REVIEWED_TRANSITION"}


def sentinel_compatibility(observation, active):
    agent = observation.get("sentinel") or {}
    if (active and active["version"] == "4.7.10" and active["sentinel"]["version"] == "1.1.5"
            and observation.get("architecture") == "x86_64" and runtime_checks_passed(observation)
            and agent.get("version") == "1.1.10" and agent.get("registry") == "docker.io"
            and agent.get("image_id") in SENTINEL_110_IDS and agent.get("state") == "running"
            and agent.get("health") == "healthy"):
        return {"running": "1.1.10", "upgrade_pin": "1.1.5", "eligibility": "VERIFY_ONLY"}
    return None


def versions_report(*, from_tag=None, record=None, active=None, observation=None, phase=None,
                    sentinel_url=None, offline=False, now=None):
    """Read independent release channels, then check observation freshness at decision time."""
    doc = {
        "mode": "TAG" if from_tag is not None else ("OFFLINE" if offline else "LIVE"),
        "installed": installed(observation) if observation else None,
        "start": describe(record["release"], active) if record and active else None,
        "reviewed": None, "upstream_coolify": None, "upstream_state": "UNKNOWN",
        "steps": [], "blocked_at": None,
    }
    if offline:
        doc["checked_at"] = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        if phase:
            return result(doc, "PENDING_OPERATION")
        return result(doc, "LOCAL_ONLY", True) if active else result(doc, "RELEASE_UNVERIFIED")
    if from_tag is not None:
        number(from_tag)
    problem, first = None, None
    try:
        latest = releases.target_release()
        if not incomplete(latest[1]):
            doc["reviewed"] = describe(*latest)
        if from_tag is not None:
            start = latest if from_tag == latest[0]["tag"] else releases.target_release(from_tag)
            doc["start"] = describe(*start)
        else:
            if not active:
                raise releases.ReleaseError("unverified registration")
            identity = record["release"]
            start = (identity, active)
            if identity["tag"] != latest[0]["tag"]:
                remote = releases.resolve_release(identity["tag"])
                if remote["commit"] != identity["commit"]:
                    doc["blocked_at"] = {"tag": identity["tag"]}
                    raise releases.ReleaseError("published source has changed")
        problem, first = route(doc, start, latest)
    except releases.GitHubRateLimit as exc:
        problem = "GITHUB_RATE_LIMIT"
        doc["github_retry_at"] = exc.retry_at
    except releases.ReleaseError:
        problem = "RELEASE_UNVERIFIED"
    # Use the remaining quota for advisory news only after the Solo VPS comparison.
    if problem != "GITHUB_RATE_LIMIT":
        try:
            upstream = releases.upstream_coolify()
            doc["upstream_coolify"] = upstream
            if doc["reviewed"]:
                a, b = number(upstream), number(doc["reviewed"]["coolify"])
                doc["upstream_state"] = "NEWER" if a > b else "SAME" if a == b else "OLDER"
        except releases.GitHubRateLimit as exc:
            doc.update(upstream_reason_code="GITHUB_RATE_LIMIT", github_retry_at=exc.retry_at)
        except releases.ReleaseError:
            pass
    now = now or datetime.now(timezone.utc)
    doc["checked_at"] = now.isoformat(timespec="seconds")
    if observation:
        # Old releases without a proxy pin are readable, but cannot establish a managed route.
        verified = active if active and active.get("proxy") else None
        blocked = host_blocker(doc, record, verified, observation, phase, sentinel_url, first, now)
        if blocked and not (blocked == "RELEASE_UNVERIFIED" and problem == "MANIFEST_INCOMPLETE"):
            doc["steps"] = []
            doc["blocked_at"] = None
            if blocked == "SENTINEL_MISMATCH" or (blocked == "VERSION_DRIFT" and doc["drift"] == ["traefik"]):
                if agent := sentinel_compatibility(observation, verified):
                    doc["sentinel_compatibility"] = agent
            if blocked == "VERSION_DRIFT":
                detail = proxy_compatibility(doc, observation, verified)
                if detail:
                    doc["proxy_compatibility"] = detail
                    return {**result(doc, blocked), "next_action": "REVIEW_PROXY"}
            return result(doc, blocked)
    if problem:
        return result(doc, problem)
    if from_tag is not None:
        return result(doc, "TAG_COMPARISON", True)
    if doc["steps"]:
        return result(doc, "ROUTE_FOUND", True)
    return result(doc, "UPSTREAM_NEWER" if doc["upstream_state"] == "NEWER" else "CURRENT", True)


def watch_report():
    """One poll for a workstation timer, without reading private registration or contacting a host."""
    doc = {"schema": "solo-vps.watch.v1", "request_ok": False, "exit_code": 2,
           "reason_code": "RELEASE_UNVERIFIED", "next_action": "REVIEW_RELEASE",
           "executable": False, "reviewed_tag": None, "components": []}
    try:
        identity, manifest = releases.target_release()
        if incomplete(manifest):
            return doc
        reviewed = describe(identity, manifest)
        doc["reviewed_tag"] = reviewed["tag"]
        for key in releases.PROVIDERS:
            selected = reviewed[key]
            value = None
            state = "UNKNOWN"
            try:
                value = releases.upstream_version(key)
                provider, supported = number(value), number(selected)
                if provider > supported:
                    state = next(label for label, a, b in zip(("MAJOR", "MINOR", "PATCH"), provider, supported)
                                 if a != b)
                else:
                    state = "SAME" if provider == supported else "OLDER"
            except releases.GitHubRateLimit:
                raise
            except releases.ReleaseError:
                value = None
            doc["components"].append({"name": key, "reviewed": selected, "upstream": value, "change": state})
    except releases.GitHubRateLimit as error:
        return dict(doc, reason_code="GITHUB_RATE_LIMIT", next_action="RETRY_LATER", github_retry_at=error.retry_at)
    except releases.ReleaseError:
        return doc
    states = {item["change"] for item in doc["components"]}
    if states & {"UNKNOWN", "OLDER"}:
        return dict(doc, reason_code="UPSTREAM_UNCERTAIN", next_action="RECHECK_PROVIDER")
    pending = states != {"SAME"}
    return dict(doc, request_ok=True, exit_code=0, reason_code="REVIEW_NEEDED" if pending else "CURRENT",
                next_action="KEEP_REVIEWED_PINS" if pending else "NONE")


def watch_text(doc):
    lines = [f"Solo VPS {doc['reviewed_tag'] or 'unknown'} · {doc['reason_code']} · upstream advisory only"]
    for row in doc["components"]:
        lines.append(f"{row['name']} · reviewed {row['reviewed']} · upstream {row['upstream'] or '?'} · {row['change']}")
    lines.append("Keep the reviewed pins. New upstream versions require separate compatibility and recovery checks.")
    if doc["exit_code"]:
        lines.append("Incomplete check · " + doc["next_action"])
    return "\n".join(lines)


def versions_text(doc):
    reason = doc["reason_code"]
    lines = [f"Versions · {reason} · {doc.get('checked_at', 'time unknown')}"]
    if "mode" in doc:
        if doc["mode"] == "LIVE":
            values = doc["installed"]
            lines.append(f"Observed {doc.get('observed_at') or 'UNKNOWN'} · {doc.get('freshness', 'UNKNOWN')}"
                         f" · {values['architecture'] or 'architecture unknown'}")
            lines.append("Observed    " + components(values) + f" · managed Coolify {values['managed'] or 'UNKNOWN'}")
            reboot = {True: "required", False: "not requested", None: "unknown"}[values["reboot_required"]]
            lines.append(f"OS reboot   {reboot} (separate from platform updates)")
            if doc.get("drift"):
                lines.append("Drift       " + ", ".join(doc["drift"]))
            if detail := doc.get("proxy_compatibility"):
                lines.append(f"Proxy       Traefik {detail['running']} is healthy. Managed updates require "
                             f"{detail['upgrade_pin']}. Keep the running proxy until a transition is reviewed.")
            if agent := doc.get("sentinel_compatibility"):
                lines.append(f"Sentinel    {agent['running']} can be verified on amd64. "
                             f"Managed updates still require {agent['upgrade_pin']}.")
        else:
            lines.append("Host not observed · installed versions unknown")
        start = doc["start"]
        if start:
            label = "From tag" if doc["mode"] == "TAG" else "Registered"
            lines.append(f"{label:<12}{start['tag']} · {components(start)}")
        end = doc["reviewed"]
        if end:
            lines.append(f"Reviewed    {end['tag']} · {components(end)} · {end['qualification'] or 'unrated'}")
            evidence = {"V3": "controlled environment", "V4": "clean-host replay", "V5": "production use"}
            lines.append(f"Evidence    {evidence[end['qualification']]} · Coolify {end['upgrade_from']} → {end['coolify']}")
        elif doc["mode"] == "OFFLINE":
            lines.append("Published releases not checked offline.")
        else:
            lines.append("Reviewed    UNKNOWN")
        lines.append(f"Upstream    Coolify {doc['upstream_coolify'] or 'UNKNOWN'} · {doc['upstream_state']}")
        if doc["upstream_state"] == "NEWER":
            lines.append("A newer upstream release has no reviewed Solo VPS path yet.")
        elif doc.get("upstream_reason_code") == "GITHUB_RATE_LIMIT":
            lines.append("GitHub API rate limit reached while checking Coolify news.")
        elif "github_retry_at" not in doc and doc["mode"] != "OFFLINE" and not doc["upstream_coolify"]:
            lines.append("Coolify release discovery unavailable. Retry later for upstream news.")
        for i, step in enumerate(doc["steps"], 1):
            change = (f"Coolify {step['from']} → {step['to']}" if step["kind"] == "COOLIFY_UPGRADE"
                      else f"source only · Coolify {step['to']}")
            lines.append(f"  {i}. {step['tag']} · {change} · {step['qualification']}")
        blocked = doc["blocked_at"]
        if blocked:
            detail = ""
            if "required_from" in blocked:
                detail = f" · requires Coolify {blocked['required_from']}, previous step gives {blocked['from']}"
            if "proxy_to" in blocked:
                detail = f" · Traefik {blocked['proxy_from']} → {blocked['proxy_to']}"
            lines.append(f"Stop before {blocked['tag']}{detail}")
    if doc.get("github_retry_at"):
        lines.append(f"Retry GitHub after {doc['github_retry_at']}")
    lines.append("Next        " + ADVICE.get(doc["next_action"], "Check the registered controller and release."))
    if reason == "ROUTE_FOUND":
        lines.append("            bin/solo-vps update --plan --tag " + doc["steps"][0]["tag"])
    if doc.get("steps"):
        lines.append("Release comparison only. Verify backups and preflight. Recheck the host after every step.")
    return "\n".join(lines)


def components(data):
    return " · ".join(f"{name} {data[key] or 'UNKNOWN'}" for name, key in (
        ("Coolify", "coolify"), ("Traefik", "traefik"), ("Sentinel", "sentinel"),
    ))
