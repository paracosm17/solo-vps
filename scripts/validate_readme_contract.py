#!/usr/bin/env python3
"""Validate the public README and canonical Quick Start documentation contract."""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import NamedTuple


class Readme(NamedTuple):
    banner: str
    credit: str
    headings: tuple[str, ...]
    links: tuple[str, ...]
    boundaries: tuple[str, ...]


LANGUAGES = {"README.md": "Русский", "README.en.md": "English", "README.zh-CN.md": "简体中文"}

EDITIONS = {
    "README.md": Readme(
        "docs/assets/brand/solo-vps-banner.svg",
        "смысла.нет",
        (
            "## Возможности",
            "## Как это работает",
            "## Быстрый старт",
            "## Документация",
            "## Карта проекта",
            "## Участие и поддержка",
            "## Лицензия",
        ),
        (
            "[Настройте VPS и Coolify вручную](https://docs.solo-vps.smisla.net/ru/quick-start/)",
            "[разверните приложение и подключите CI/CD](https://docs.solo-vps.smisla.net/ru/operations/first-app/)",
        ),
        (
            "навык установки и Coolify Stable доступны на трёх системах amd64",
            "2 vCPU, 2 ГиБ памяти и 30 ГиБ свободного места",
            "одного VPS для приложений",
            "Резервные копии и мониторинг подключаются отдельно",
            "Базовая установка завершена, когда панель Coolify доступна по HTTPS и проверки прошли",
            "проверить вход администратора",
            "Миграции базы и изменения данных останутся в силе",
            "новая машина остаётся в изоляции",
        ),
    ),
    "README.en.md": Readme(
        "docs/assets/brand/solo-vps-banner.en.svg",
        "smisla.net",
        (
            "## Features",
            "## How it works",
            "## Quick Start",
            "## Documentation",
            "## Repository map",
            "## Contributing and support",
            "## License",
        ),
        (
            "[Set up the VPS and Coolify](https://docs.solo-vps.smisla.net/quick-start/)",
            "[Deploy an application and enable CI/CD](https://docs.solo-vps.smisla.net/operations/first-app/)",
        ),
        (
            "setup skill and Coolify Stable are available on all three amd64 systems",
            "2 vCPU, 2 GiB RAM and 30 GiB free disk",
            "one application VPS",
            "Backups and monitoring are optional",
            "Base setup ends at the verified Coolify dashboard",
            "administrator-login check",
            "does not undo database migrations or data changes",
            "keeps the replacement isolated",
        ),
    ),
    "README.zh-CN.md": Readme(
        "docs/assets/brand/solo-vps-banner.zh-CN.svg",
        "smisla.net",
        (
            "## 主要功能",
            "## 工作原理",
            "## 快速入门",
            "## 文档",
            "## 项目目录",
            "## 贡献和支持",
            "## 许可证",
        ),
        (
            "[手动配置 VPS 和 Coolify](https://docs.solo-vps.smisla.net/zh/quick-start/)",
            "[部署应用并启用 CI/CD](https://docs.solo-vps.smisla.net/zh/operations/first-app/)",
        ),
        (
            "智能体安装技能和 Coolify Stable 通道适用于三种 amd64 系统",
            "2 个虚拟 CPU、2 GiB 内存、30 GiB 可用磁盘空间",
            "一台应用服务器",
            "备份和监控按需启用",
            "能通过 HTTPS 登录 Coolify 面板且验证通过后，基础安装即告完成",
            "验证管理员登录",
            "无法撤销数据库迁移或数据变更",
            "新主机仍处于隔离状态",
        ),
    ),
}


PRIMARY_LIFECYCLE = (
    "make setup",
    "make apply",
    "make secure",
    "make platform",
    "make verify",
)


class ContractError(ValueError):
    pass


def make_targets(makefile_text: str) -> set[str]:
    targets: set[str] = set()
    for line in makefile_text.splitlines():
        if line.startswith(("\t", " ")) or ":=" in line or "?=" in line or "=" in line.split(":", 1)[0]:
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+):(?:\s|$)", line)
        if match:
            targets.add(match.group(1))
    return targets


def referenced_make_targets(markdown: str) -> set[str]:
    # Validate executable Make command lines. This deliberately ignores package
    # lists such as `apt-get install ... make git ...` and prose mentions.
    return set(re.findall(r"(?m)^[ \t]*make\s+([A-Za-z0-9_.-]+)\b", markdown))


def link_targets(markdown: str) -> list[str]:
    return re.findall(r"\]\(([^)]+)\)", markdown) + re.findall(
        r'''(?:href|src)=["']([^"']+)["']''', markdown
    )


def validate_links(root: Path, markdown_path: Path, markdown: str) -> None:
    for target in link_targets(markdown):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        clean = target.split("#", 1)[0]
        if not clean:
            continue
        resolved = (markdown_path.parent / clean).resolve()
        try:
            resolved.relative_to(root.resolve())
        except ValueError as exc:
            raise ContractError(f"documentation link escapes repository: {target}") from exc
        if not resolved.exists():
            raise ContractError(f"documentation link target does not exist: {target}")


def validate_edition(root: Path, name: str, edition: Readme, targets: set[str]) -> None:
    path = root / name
    readme = path.read_text(encoding="utf-8")
    header = "\n".join(readme.splitlines()[:15])
    if not re.match(
        r'<h1 align="center">\s*<a href="https://smisla\.net/"><img src="'
        + re.escape(edition.banner)
        + r'" width="100%" alt="Solo VPS · [^"<>]+"></a>\s*</h1>', header
    ):
        raise ContractError(f"{name} must open with the local Solo VPS banner and accessible title")
    nav = re.search(r'</h1>\s*<p align="center">(.*?)</p>', header, re.DOTALL)
    if not nav:
        raise ContractError(f"{name} must center the studio credit and language switcher below the banner")
    mark = "docs/assets/brand/smisla-mark.svg"
    credit = (
        f'<a href="https://smisla.net/"><img src="{mark}" width="22" height="22" '
        f'align="top" alt="">&nbsp;<strong>{edition.credit}</strong></a>'
    )
    if credit not in nav[1] or not (root / mark).is_file():
        raise ContractError(f"{name} missing localized studio mark and link")
    for other, label in LANGUAGES.items():
        entry = f'<strong>{label}</strong>' if other == name else f'<a href="{other}">{label}</a>'
        if entry not in nav[1]:
            raise ContractError(f"{name} missing language entry for {other}")
    locale = name.removeprefix("README").removesuffix(".md")
    fleet = {"": "ru", ".en": "en", ".zh-CN": "zh"}[locale]
    for diagram in (f"fleet-{fleet}.svg", f"delivery-flow{locale}.svg"):
        if f'src="docs/assets/brand/{diagram}"' not in readme:
            raise ContractError(f"{name} missing localized diagram {diagram}")
    validate_links(root, path, readme)
    svg = (root / edition.banner).read_text(encoding="utf-8")
    if f">{edition.credit}</text>" not in svg or 'href="https://smisla.net/"' not in svg:
        raise ContractError(f"{name} missing localized banner credit")

    positions = []
    for heading in edition.headings:
        pos = readme.find(heading)
        if pos < 0:
            raise ContractError(f"README missing required heading: {heading}")
        positions.append(pos)
    if positions != sorted(positions):
        raise ContractError("README onboarding sections are out of the required order")

    quick_start_pos = readme.index(edition.headings[2])
    documentation_pos = readme.index(edition.headings[3])
    readme_quick_start = readme[quick_start_pos:documentation_pos]

    for link in edition.links:
        if link not in readme_quick_start:
            raise ContractError(f"README Quick Start missing canonical runbook link: {link}")

    for command in PRIMARY_LIFECYCLE:
        if command not in readme_quick_start:
            raise ContractError(f"README Quick Start missing lifecycle command: {command}")
    ordered = [readme_quick_start.index(command) for command in PRIMARY_LIFECYCLE]
    if ordered != sorted(ordered):
        raise ContractError("README Quick Start must order setup -> apply -> secure -> platform -> verify")

    for phrase in ("Ubuntu 26.04 LTS", "Ubuntu 24.04 LTS", "Debian 13", "docs/solo-vps.json", *edition.boundaries):
        if phrase not in readme:
            raise ContractError(f"{name} missing product/safety boundary: {phrase}")
    if readme.index("Ubuntu 26.04 LTS") >= readme.index("Ubuntu 24.04 LTS"):
        raise ContractError(f"{name} must prioritize Ubuntu 26.04 LTS")
    for example in ("bin/solo-vps agent --task worker", "bin/solo-vps nodes demo | bin/solo-vps agent --result -"):
        if example not in readme.splitlines():
            raise ContractError(f"{name} missing offline example: {example}")
    if len(readme.splitlines()) > 240:
        raise ContractError(f"{name} is too long for the first-minute entry-point contract (>240 lines)")
    validate_commands(name, readme, targets)


def validate_commands(name: str, text: str, targets: set[str]) -> None:
    unknown = sorted(referenced_make_targets(text) - targets)
    if unknown:
        raise ContractError(f"{name} references unknown Makefile targets: {', '.join(unknown)}")


def validate_readme(root: Path) -> None:
    targets = make_targets((root / "Makefile").read_text(encoding="utf-8"))
    for name, edition in EDITIONS.items():
        validate_edition(root, name, edition, targets)

    quick_start_path = root / "docs" / "quick-start.md"
    command_reference_path = root / "docs" / "command-reference.md"
    quick_start_doc = quick_start_path.read_text(encoding="utf-8")
    command_reference = command_reference_path.read_text(encoding="utf-8")

    # Detailed first-install actions belong to the canonical tutorial, not README.
    for phrase in (
        "fresh amd64 VPS running **Ubuntu 26.04 LTS** (recommended), **Ubuntu 24.04 LTS** or **Debian 13**",
        "provider's recovery console",
        "SERVER_IP",
        "ADMIN_USER",
        "make setup",
        "make human-admin-key-stdin",
        "make apply",
        "sudo -n id -u",
        "make secure",
        "make platform",
        "make verify",
        "timezone: UTC",
        "~/.ssh/id_ed25519",
    ):
        if phrase not in quick_start_doc:
            raise ContractError(f"canonical Quick Start missing onboarding detail: {phrase}")

    if "203.0.113.10" in quick_start_doc or re.search(r"(?m)^\s*ops@", quick_start_doc):
        raise ContractError(
            "canonical Quick Start must use semantic SERVER_IP / ADMIN_USER placeholders, "
            "not a copyable example address or account"
        )

    validate_commands("Quick Start", quick_start_doc, targets)
    validate_commands("command reference", command_reference, targets)
    validate_links(root, quick_start_path, quick_start_doc)
    validate_links(root, command_reference_path, command_reference)
    print(
        "PASS README contract: RU, EN and zh-CN stay concise while the canonical Quick Start "
        "contains complete onboarding commands, safety boundaries, valid Make targets, and local links"
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args()
    try:
        validate_readme(Path(args.root).resolve())
    except (OSError, ContractError) as exc:
        print(f"ERROR README contract: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
