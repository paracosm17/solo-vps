#!/usr/bin/env python3
"""Validate the published English, Russian and Chinese documentation and i18n shell."""

from __future__ import annotations

import argparse
import fnmatch
import re
from pathlib import Path


class ContractError(ValueError):
    pass


def parse_excluded(mkdocs: str) -> set[str]:
    match = re.search(r"^exclude_docs:\s*\|\s*\n(?P<body>(?:  .*(?:\n|$))*)", mkdocs, re.MULTILINE)
    if not match:
        return set()
    excluded: set[str] = set()
    for line in match.group("body").splitlines():
        value = line.strip()
        if value:
            excluded.add(value)
    return excluded


def validate(root: Path) -> None:
    root = root.resolve()
    mkdocs_path = root / "mkdocs.yml"
    requirements_path = root / "requirements-docs.txt"
    docs = root / "docs"

    mkdocs = mkdocs_path.read_text(encoding="utf-8")
    requirements = requirements_path.read_text(encoding="utf-8")

    required_config = (
        "docs_structure: suffix",
        "reconfigure_material: true",
        "locale: en",
        "default: true",
        "locale: ru",
        "name: Русский",
        "locale: zh",
        "name: 简体中文",
        "custom_dir: overrides",
    )
    for needle in required_config:
        if needle not in mkdocs:
            raise ContractError(f"mkdocs.yml missing i18n requirement: {needle!r}")

    # MkDocs owns URLs and article HTML. COSS UI enhances the static template.
    shell = (root / "overrides/main.html").read_text(encoding="utf-8")
    app = (root / "docs-ui/src/main.tsx").read_text(encoding="utf-8")
    for marker in (
        "page.content", "item.url | url", "page.previous_page", "page.next_page",
        "alt.link | url", "hreflang=", "assets/ui/main.css", "assets/ui/docs.js",
        "search/search_index.json", "javascripts/operator-values.js", "javascripts/planners.js",
    ):
        if marker not in shell:
            raise ContractError(f"missing documentation template feature: {marker}")
    if "https://fonts.googleapis.com" in shell or "font: false" not in mkdocs:
        raise ContractError("use local fonts for the documentation")
    for marker in ("line_spans: __span", "pygments_lang_class: true"):
        if marker not in mkdocs:
            raise ContractError(f"syntax-highlighting configuration missing: {marker}")
    for marker in ("SearchBox", "CopyButton", "enhanceShellBlocks", "navigation", "overview"):
        if marker not in app:
            raise ContractError(f"missing documentation enhancement: {marker}")
    if not (root / "docs-ui/package-lock.json").is_file():
        raise ContractError("the documentation UI requires a locked build")

    for homepage in (docs / "index.md", docs / "index.ru.md", docs / "index.zh.md"):
        text = homepage.read_text(encoding="utf-8")
        if "solo-hero" in text:
            raise ContractError(f"documentation homepage must not use a marketing hero: {homepage.name}")
        if re.search(r'href=["\'][^"\']+\.md(?:#[^"\']*)?["\']', text):
            raise ContractError(f"raw HTML links must use built pretty URLs, not .md source URLs: {homepage.name}")

    if "mkdocs==1.6.1" not in requirements:
        raise ContractError("requirements-docs.txt must pin mkdocs==1.6.1 while the site uses MkDocs 1.x plugins/overrides")
    if "mkdocs-material==9.7.7" not in requirements:
        raise ContractError("requirements-docs.txt must pin mkdocs-material==9.7.7 for the reviewed theme override contract")
    if "mkdocs-static-i18n==1.3.1" not in requirements:
        raise ContractError("requirements-docs.txt must pin mkdocs-static-i18n==1.3.1")

    if re.search(r"^\s*admonition_translations:\s*\n\s*-\s+\w+:", mkdocs, re.MULTILINE):
        raise ContractError("admonition_translations must be a mapping, not a YAML list")

    excluded = parse_excluded(mkdocs)
    locales = {"en": "", "ru": ".ru", "zh": ".zh"}
    published = [
        path for path in sorted(docs.rglob("*.md"))
        if not any(fnmatch.fnmatchcase(path.relative_to(docs).as_posix(), pattern) for pattern in excluded)
    ]
    sources = {re.sub(r"\.(?:ru|zh)\.md$", ".md", path.relative_to(docs).as_posix()) for path in published}
    for source in sorted(sources):
        for language, suffix in locales.items():
            path = docs / (source.removesuffix(".md") + suffix + ".md")
            if not path.is_file():
                raise ContractError(f"missing {language} translation: {path.relative_to(docs)}")
            if suffix and path.read_bytes() == (docs / source).read_bytes():
                raise ContractError(f"untranslated copy: {path.relative_to(docs)}")
            if language == "zh" and not re.search(r"[\u4e00-\u9fff]", path.read_text(encoding="utf-8")):
                raise ContractError(f"missing Chinese content: {path.relative_to(docs)}")

    readmes = {f"README{suffix}.md" for suffix in locales.values()}
    for name in sorted(readmes):
        text = (root / name).read_text(encoding="utf-8")
        for other in readmes - {name}:
            if f'href="{other}"' not in text and f"]({other})" not in text:
                raise ContractError(f"{name} must link {other}")

    # Fully qualified GitHub links to maintainer translations are not rewritten by MkDocs.
    localized_link = re.compile(r"(?:\]\(|href=[\"'])(?!https?://)[^)\"']+\.(?:ru|zh)\.md(?:[#?)\"']|$)")
    raw_md_href = re.compile(r'href=["\'][^"\']+\.md(?:#[^"\']*)?["\']')
    bad_links: list[str] = []
    bad_raw_html: list[str] = []
    for path in published:
        text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
        # Ignore inline-code examples such as `href="page.md"`; only rendered
        # raw HTML attributes can bypass MkDocs' Markdown link rewriting.
        text = re.sub(r"`[^`\n]*`", "", text)
        rel = path.relative_to(docs).as_posix()
        if localized_link.search(text):
            bad_links.append(rel)
        if raw_md_href.search(text):
            bad_raw_html.append(rel)
    if bad_links:
        raise ContractError(
            "published Markdown must use language-neutral .md links, found locale suffixes in: "
            + ", ".join(bad_links)
        )
    if bad_raw_html:
        raise ContractError(
            "raw HTML href values are not rewritten by MkDocs; use pretty built URLs instead of .md in: "
            + ", ".join(bad_raw_html)
        )

    nav_paths = re.findall(r":\s+([^\s]+\.md)\s*$", mkdocs, flags=re.MULTILINE)
    for rel in nav_paths:
        source = docs / rel
        if not source.is_file():
            raise ContractError(f"nav page missing: {rel}")

    print(
        "PASS docs i18n: COSS UI assets, EN/RU/ZH navigation and README links, "
        f"{len(sources)} guides in all three languages"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", default=".")
    args = parser.parse_args()
    try:
        validate(Path(args.root))
    except (OSError, ContractError) as exc:
        print(f"ERROR docs i18n: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
