"""Package tracked skill files or add the notices to a fresh documentation build."""
import argparse
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import zipfile


BASE = "946328835aa679201f3e7e78720eb9c066c86303"
UPSTREAM = "https://github.com/smisla-net/solo-vps"
NOTICES = ("LICENSE", "LICENSES/Apache-2.0.txt", "LICENSES/Solo-VPS-grant.md")
UI_NOTICE = "docs-ui/COSS-LICENSE"
SKILLS = ("solo-vps-setup", "solo-vps-operator")


def payload(revision, kind):
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or kind not in ("docs", *SKILLS):
        raise ValueError("expected a release commit and a supported asset")
    docs = kind == "docs"
    paths = (*NOTICES, UI_NOTICE if docs else f"skills/{kind}")
    data = subprocess.check_output(["git", "--no-replace-objects", "archive", "--format=tar",
                                    revision, "--", *paths], timeout=60)
    result = {}
    with tarfile.open(fileobj=BytesIO(data), mode="r:") as snapshot:
        for entry in snapshot:
            if entry.isdir():
                continue
            path = PurePosixPath(entry.name)
            if (not entry.isreg() or path.is_absolute() or ".." in path.parts or "\\" in entry.name
                    or str(path) != entry.name or entry.size > 2 << 20):
                raise ValueError("unexpected release member")
            if entry.name in paths:
                name = entry.name
            elif not docs and entry.name.startswith(f"skills/{kind}/"):
                name = entry.name.removeprefix(f"skills/{kind}/")
            else:
                raise ValueError("outside release scope")
            if (any(piece.startswith(".") for piece in PurePosixPath(name).parts)
                    and name != ".env.example"):
                raise ValueError("unexpected private input")
            if name in result or name == "RELEASE.txt":
                raise ValueError("notice collision")
            result[name] = snapshot.extractfile(entry).read()
    if not all(result.get(f) for f in (*NOTICES, UI_NOTICE if docs else "SKILL.md")):
        raise ValueError("incomplete release payload")
    result["RELEASE.txt"] = (
        f"Solo VPS by paracosm17 and contributors\nSource: {UPSTREAM}/tree/{revision}\n"
        f"Changes since the Apache baseline: {UPSTREAM}/compare/{BASE}...{revision}\n"
        "Apache-2.0: LICENSE, LICENSES/Apache-2.0.txt\n"
        "Дополнительное разрешение / Additional grant / 补充授权: LICENSES/Solo-VPS-grant.md\n"
        "Сохраняйте уведомления третьих лиц. Keep third-party notices. 保留第三方声明。\n"
    ).encode()
    return result


def write(kind, target, files):
    if kind == "docs":
        if target.is_symlink() or not (target / "index.html").is_file():
            raise ValueError("expected a newly built site")
        for folder in ("LICENSES", "docs-ui"):
            if (target / folder).is_symlink():
                raise ValueError("unsafe notice directory")
        for name in files:
            path = target / name
            if path.is_symlink() or path.exists():
                raise ValueError("notice destination occupied")
        for name, content in files.items():
            path = target / name
            path.parent.mkdir(exist_ok=True)
            with path.open("xb") as output:
                output.write(content)
    elif kind in SKILLS:
        with zipfile.ZipFile(target, mode="x") as archive:
            for name, content in sorted(files.items()):
                info = zipfile.ZipInfo(f"{kind}/{name}")
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED)
    else:
        raise ValueError("unsupported release asset")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("docs", *SKILLS))
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    write(args.kind, args.output, payload(args.revision, args.kind))
