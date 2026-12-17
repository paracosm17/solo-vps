"""Compare CLI stdout on fixed scenario types. Run as python3 -m tools.measure_operator_next."""

import argparse
from datetime import datetime, timezone
import json
from unittest.mock import patch

from scripts import solo_vps_cli as cli
from tests.test_operator_cli import OperatorCliTests, SHA
from tests.test_operator_operation_contract import examples
from tests.test_operator_update import V028_PLAN_MANIFEST, matching_release_fixture


SCENARIOS = {
    "registered": "OK",
    "failed-audit": "AUDIT_FAILED",
    "conflict": "REPORT_UNCLEAR",
    "interrupted": "OPERATION_UNRESOLVED",
    "active": "TARGET_ACTIVE",
    "stale": "STALE_OBSERVATION",
    "offline": "OBSERVATION_UNAVAILABLE",
    "legacy": "MARKDOWN_ONLY",
    "no-report": "OK",
    "changed": "VERSION_DRIFT",
}


def fixture(case, key):
    record = case.registered()
    store = cli.OperationRecordStore(case.file.parent)
    manifest, _, _, observation = matching_release_fixture(V028_PLAN_MANIFEST)
    if key != "stale":
        observation["observed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if key == "failed-audit":
        record["release"]["coolify_version"] = "4.7.3"
        case.file.write_text(json.dumps(record))
    if key in ("failed-audit", "conflict", "interrupted", "changed"):
        outcome = "RESUME_REQUIRED" if key == "interrupted" else "FAILED"
        previous = next(x["result"] for x in examples() if x["result"]["outcome"] == outcome)
        previous["source"]["active_commit"] = SHA
        if key == "conflict":
            previous["checks"]["failed"].append("host")
        if key == "changed":
            observation["runtime"]["observed_coolify"] = "4.7.10"
        store.publish(previous)
    if key == "legacy":
        marker = store.metadata / (json.loads(store.pointer.read_text())["report"] + ".json")
        metadata = json.loads(marker.read_text())
        del metadata["result"]
        marker.write_text(json.dumps(metadata))
    if key == "no-report":
        store.pointer.unlink()
    if key == "active":
        observation["target_operation"]["state"] = "active"
    return manifest, observation


def replies(key):
    case = OperatorCliTests()
    try:
        case.setUp()
        manifest, observation = fixture(case, key)
        error = cli.ObservationError("fixture") if key == "offline" else None

        def snapshot():
            return {p: p.read_bytes() for p in case.data.rglob("*") if p.is_file()}

        with patch.object(cli, "registered_manifest", return_value=manifest), \
                patch.object(cli, "observe", return_value=observation, side_effect=error):
            before = snapshot()
            status, logs, answer = [case.call([cmd, "--json"])[1] for cmd in ("status", "logs", "next")]
            code, human = case.call(["next"])
            case.assertEqual(snapshot(), before)
            doc = json.loads(answer)
            case.assertEqual(doc["exit_code"], code)
            case.assertFalse(doc["executable"])
            case.assertEqual(doc["reason_code"], SCENARIOS[key])
            return status, logs, answer, human
    finally:
        case.doCleanups()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tokens", action="store_true", help="use optional tiktoken, which may download o200k_base")
    parser.add_argument("--examples", action="store_true", help="include synthetic next answers")
    args = parser.parse_args()
    if args.tokens:
        import tiktoken

        encoding = tiktoken.get_encoding("o200k_base")

    def size(*outputs):
        counts = [sum(len(s.encode()) for s in outputs)]
        if args.tokens:
            counts.append(sum(len(encoding.encode(s)) for s in outputs))
        return counts

    rows = []
    for key in SCENARIOS:
        status, logs, answer, human = replies(key)
        row = dict(key=key, old=size(status, logs), new=size(answer))
        if args.examples:
            row.update(reply=answer.strip(), human=human.strip())
        rows.append(row)
    print(json.dumps(rows, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
