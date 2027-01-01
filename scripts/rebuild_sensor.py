"""Reproduce the exact captured Sentinel on a matching private replacement."""
from scripts import inspect_coolify_sentinel as inspector, rebuild_model as model, stable_host as host
from scripts.existing_common import Stop, decode, require
from scripts.operator_versions import SENTINEL_110_IDS


START = {
    "1.1.5": r"App\Actions\Server\StartSentinel::run($server, true, '1.1.5');",
    "1.1.10": r"App\Actions\Server\StartSentinel::run($server, true, '1.1.10');",
}


def version(platform):
    # The generation already pins a literal image ID. Never substitute the
    # corresponding config digest for an index digest, even at the same version.
    base = host.load_release(host.MANIFEST)
    spec = base["sentinel"]
    image = platform["images"]["coolify-sentinel"]
    original = {spec["image_id_x86_64"], spec["image_config_id_x86_64"]}
    require(platform["version"] == base["version"] == model.VERSION and spec["version"] == "1.1.5"
            and original.isdisjoint(SENTINEL_110_IDS) and image in original | SENTINEL_110_IDS,
            "SENTINEL_PROFILE")
    return "1.1.5" if image in original else "1.1.10"


def match(components, platform):
    require(components["sentinel"] == version(platform)
            and components["agent_id"] == platform["images"]["coolify-sentinel"], "SENTINEL_PROFILE")


def instance():
    ref = host.docker("container", "inspect", "-f", "{{.Id}}", "coolify-sentinel")
    require(model.HEX.fullmatch(ref), "CHECK_SENSOR")
    return ref


def verify(ref, platform, domain):
    """Verify the actual process between the two network/started-at witnesses."""
    expected = version(platform)
    rows = decode(host.docker("container", "inspect", ref))
    require(len(rows) == 1 and rows[0]["Id"] == ref
            and rows[0]["Image"] == platform["images"]["coolify-sentinel"], "CHECK_SENSOR")
    actual = host.docker("exec", ref, "curl", "-fsS", "--max-time", "8", "http://127.0.0.1:8888/api/version")
    try:
        inspector.evaluate_inspect(rows, expected_push_endpoint="https://" + domain,
                                   expected_image="docker.io/coollabsio/sentinel:" + expected,
                                   expected_image_id=rows[0]["Image"], observed_version=actual,
                                   expected_version=expected)
    except inspector.SentinelInspectionError:
        raise Stop("CHECK_SENSOR") from None
