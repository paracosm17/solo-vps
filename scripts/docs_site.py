"""Validate the documentation artifact for the studio domain and optionally check its public copy."""

import argparse
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urljoin
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree


ROOT = "https://docs.solo-vps.smisla.net/"
GUIDES = {"describedby": ("application/json", "solo-vps.json"), "help": ("text/plain", "llms.txt")}


class GuideLinks(HTMLParser):
    """Resolve both discovery links as a client opening a nested article would."""

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.found = set()

    def handle_starttag(self, tag, attrs):
        if tag == "base":
            raise ValueError(f"AGENT_BASE_URL {self.url}")
        if tag != "link":
            return
        # Browsers keep the first occurrence, dict(attrs) would keep the last.
        fields = [key for key, _ in attrs if key in {"href", "type", "rel"}]
        if len(set(fields)) != len(fields):
            raise ValueError(f"AGENT_LINK_AMBIGUOUS {self.url}")
        values = dict(attrs)
        for rel in (values.get("rel") or "").lower().split():
            if rel not in GUIDES:
                continue
            mime, path = GUIDES[rel]
            if (rel in self.found or values.get("type") != mime or
                    urljoin(self.url, values.get("href") or "") != ROOT + path):
                raise ValueError(f"AGENT_LINK_INVALID {self.url} {rel}")
            self.found.add(rel)


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify(site: Path, paths: set[str]) -> None:
    def get(url):
        request = Request(url, headers={"User-Agent": "SoloVPS-Documentation/1.0 (+https://github.com/smisla-net/solo-vps)"})
        return build_opener(DirectOnly).open(request, timeout=20)

    def check(path):
        content = (site / path).read_bytes()
        url = ROOT + path.removesuffix("index.html")
        with get(url) as result:
            if result.status != 200 or result.read(len(content) + 1) != content:
                raise ValueError(f"Unexpected public content at {path}")

    check("revision.txt")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, sorted(paths)))
    try:
        with get(ROOT + "missing-solo-vps-page/"):
            raise ValueError("Missing article returned success")
    except HTTPError as error:
        expected = (site / "404.html").read_bytes()
        if error.code != 404 or error.read(len(expected) + 1) != expected:
            raise
    check("revision.txt")


def build(site: Path, revision=None, live=False) -> None:
    paths = {page.relative_to(site).as_posix() for page in site.rglob("index.html")}
    expected = {"index.html", "en/index.html", "ru/index.html", "zh/index.html", "quick-start/index.html"}
    if not expected <= paths or not (site / "search/search_index.json").is_file():
        raise ValueError("Incomplete documentation build")
    # Older immutable releases may have neither guide. Their entire file set is
    # still checked against revision.txt and the live bytes below.
    guides = [site / name for _, name in GUIDES.values()]
    discovery = not live or any(file.exists() for file in guides)
    if discovery:
        source = Path(__file__).resolve().parents[1] / "docs"
        for file in guides:
            if not file.is_file() or file.is_symlink() or not file.stat().st_size:
                raise ValueError(f"AGENT_FILE_MISSING {file.name}")
            if not live and file.read_bytes() != (source / file.name).read_bytes():
                raise ValueError(f"AGENT_FILE_CHANGED {file.name}")
    sitemap = ElementTree.parse(site / "sitemap.xml")
    urls = {node.text for node in sitemap.findall(".//{*}loc")}
    languages = {"ru": "Документация Solo VPS", "en": "Solo VPS documentation", "zh": "Solo VPS 文档"}
    for path in sorted(paths):
        if not re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*index\.html", path):
            raise ValueError(f"Unexpected article path {path}")
        page = (site / path).read_text(encoding="utf-8")
        url = ROOT + path.removesuffix("index.html")
        if url not in urls or f'<link rel="canonical" href="{url}">' not in page:
            raise ValueError(f"Wrong public origin or missing sitemap entry for {path}")
        if discovery:
            links = GuideLinks(url)
            links.feed(page.partition("</head>")[0])
            links.close()
            if links.found != GUIDES.keys():
                raise ValueError(f"AGENT_LINK_MISSING {url}")
        lang = "ru" if path == "index.html" else path.partition("/")[0]
        lang = lang if lang in languages else "en"
        if f'<html lang="{lang}">' not in page or 'href="https://smisla.net/"' not in page:
            raise ValueError(f"Wrong language or missing studio credit for {path}")
    files = paths | {"search/search_index.json", "assets/ui/main.css", "assets/ui/docs.js",
                     "javascripts/operator-values.js", "javascripts/planners.js", "assets/ui/icons.svg",
                     "assets/brand/solo-vps-mark.svg", "sitemap.xml"}
    files.update(file.relative_to(site).as_posix() for file in site.rglob("*")
                 if file.is_file() and file.name not in {"404.html", "revision.txt", "sitemap.xml.gz"})
    if revision is not None:
        if not re.fullmatch("[a-f0-9]{40}", revision):
            raise ValueError("Expected full Git revision")
        digest = hashlib.sha256()
        for path in sorted(files | {"404.html"}):
            digest.update(path.encode() + b"\0")
            digest.update(hashlib.sha256((site / path).read_bytes()).digest())
        marker = f"{revision}\n{digest.hexdigest()}\n".encode()
        if live:
            if (site / "revision.txt").read_bytes() != marker:
                raise ValueError("Build changed after validation")
            verify(site, files)
        else:
            with (site / "revision.txt").open("xb") as stream:
                stream.write(marker)
    elif live:
        raise ValueError("Live verification needs a revision")
    print(f"Verified {len(paths)} canonical articles on {ROOT}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--verify-live", action="store_true")
    args = parser.parse_args()
    build(args.site, args.revision, args.verify_live)
