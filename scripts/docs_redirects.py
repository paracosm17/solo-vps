"""Check the public build and create only fixed-destination legacy bookmarks."""

import argparse
import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener
from xml.etree import ElementTree


ROOT = "https://docs.solo-vps.smisla.net/"


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify(site: Path, paths: set[str]) -> None:
    def check(path):
        content = (site / path).read_bytes()
        url = ROOT + path.removesuffix("index.html")
        with build_opener(DirectOnly).open(url, timeout=20) as result:
            if result.status != 200 or result.read(len(content) + 1) != content:
                raise ValueError(f"Unexpected public content at {path}")

    check("revision.txt")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, sorted(paths)))
    try:
        with build_opener(DirectOnly).open(ROOT + "missing-solo-vps-page/", timeout=20):
            raise ValueError("Missing article returned success")
    except HTTPError as error:
        if error.code != 404:
            raise
    check("revision.txt")


def build(site: Path, output: Path, revision=None, live=False) -> None:
    paths = {page.relative_to(site).as_posix() for page in site.rglob("index.html")}
    expected = {"index.html", "ru/index.html", "zh/index.html", "quick-start/index.html"}
    if not expected <= paths or not (site / "search/search_index.json").is_file():
        raise ValueError("Incomplete documentation build")
    sitemap = ElementTree.parse(site / "sitemap.xml")
    urls = {node.text for node in sitemap.findall(".//{*}loc")}
    pages = {}
    for path in sorted(paths):
        if not re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)*index\.html", path):
            raise ValueError(f"Unexpected article path {path}")
        page = (site / path).read_text(encoding="utf-8")
        url = ROOT + path.removesuffix("index.html")
        if url not in urls or f'<link rel="canonical" href="{url}">' not in page:
            raise ValueError(f"Wrong public origin or missing sitemap entry for {path}")
        pages[path] = url
    files = paths | {"search/search_index.json", "assets/ui/main.css", "assets/ui/docs.js"}
    if revision is not None:
        if not re.fullmatch("[a-f0-9]{40}", revision):
            raise ValueError("Expected full Git revision")
        digest = hashlib.sha256()
        for path in sorted(files):
            digest.update(hashlib.sha256((site / path).read_bytes()).digest())
        marker = f"{revision}\n{digest.hexdigest()}\n".encode()
        if live:
            if (site / "revision.txt").read_bytes() != marker:
                raise ValueError("Build changed after validation")
            verify(site, files)
        else:
            (site / "revision.txt").write_bytes(marker)
    elif live:
        raise ValueError("Live verification needs a revision")
    output.mkdir()
    for path, url in pages.items():
        target = output / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="referrer" content="no-referrer"><title>Solo VPS</title>'
            f'<link rel="canonical" href="{url}">'
            f'<script>location.replace("{url}"+location.hash)</script>'
            f'<meta http-equiv="refresh" content="0;url={url}">'
            f'<a href="{url}">Solo VPS documentation</a></html>\n',
            encoding="utf-8",
        )
    print(f"Verified {len(pages)} canonical articles and prepared legacy redirects")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--verify-live", action="store_true")
    args = parser.parse_args()
    build(args.site, args.output, args.revision, args.verify_live)
