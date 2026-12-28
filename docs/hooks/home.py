"""Publish a Russian entry page without moving existing translated articles."""

from copy import deepcopy
import gzip
import json
from pathlib import Path
from posixpath import relpath
import re
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree as ET

from mkdocs.plugins import event_priority


# URLs in the controlled MkDocs template and Markdown output. Rebase only local
# relative paths. In particular an SVG fragment or page anchor stays local.
LINK = re.compile(r'(?P<attr>\s(?:href|src|data-index)=")(?P<url>[^"]*)"')
NS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def relocate(html, source, destination, root):
    canonical = f'<link rel="canonical" href="{root}{source}">'
    if html.count(canonical) != 1:
        raise ValueError("Expected one canonical address for the documentation home")
    html = html.replace(canonical, f'<link rel="canonical" href="{root}{destination}">')

    def rebase(match):
        url = match["url"]
        parts = urlsplit(url)
        if parts.scheme or parts.netloc or not parts.path or parts.path.startswith("/"):
            return match[0]
        absolute = urljoin("/" + source, parts.path)
        relative = relpath(absolute, "/" + destination)
        if absolute.endswith("/"):
            relative += "/"
        return match["attr"] + parts._replace(path=relative).geturl() + '"'

    return LINK.sub(rebase, html)


def publish(site):
    home = site / "index.html"
    russian = site / "ru/index.html"
    english = site / "en/index.html"
    original = home.read_text(encoding="utf-8")
    if '<html lang="en">' not in original:
        raise ValueError("Expected the original English home from MkDocs")
    sitemap = site / "sitemap.xml"
    tree = ET.parse(sitemap)
    entries = tree.findall(f"{{{NS}}}url")
    locations = {node.findtext(f"{{{NS}}}loc"): node for node in entries}
    roots = [url for url in locations if url + "ru/" in locations and url + "zh/" in locations]
    if len(roots) != 1 or roots[0] + "en/" in locations:
        raise ValueError("Unexpected language roots in sitemap")
    root = roots[0]
    en_home = relocate(original, "", "en/", root)
    ru_home = relocate(russian.read_text(encoding="utf-8"), "ru/", "", root)
    if '<html lang="ru">' not in ru_home:
        raise ValueError("Missing Russian documentation home")

    # English detail pages remain at their old URLs, Russian and Chinese keep
    # their prefixes. Search entries for English headings move with the page.
    index = site / "search/search_index.json"
    data = json.loads(index.read_bytes())
    for entry in data["docs"]:
        if not entry["location"] or entry["location"].startswith("#"):
            entry["location"] = "en/" + entry["location"]
    index.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    english.parent.mkdir(exist_ok=True)
    english.write_text(en_home, encoding="utf-8")
    home.write_text(ru_home, encoding="utf-8")
    entry = deepcopy(locations[root])
    entry.find(f"{{{NS}}}loc").text = root + "en/"
    tree.getroot().append(entry)
    for alternate in tree.findall(".//{*}link"):
        if alternate.get("hreflang") == "en" and alternate.get("href") == root:
            alternate.set("href", root + "en/")
    ET.register_namespace("", NS)
    ET.register_namespace("xhtml", "http://www.w3.org/1999/xhtml")
    tree.write(sitemap, encoding="utf-8", xml_declaration=True)
    sitemap.with_suffix(".xml.gz").write_bytes(gzip.compress(sitemap.read_bytes(), mtime=0))


# i18n runs nested builds at priority -100. Wait for the combined search index.
@event_priority(-150)
def on_post_build(config):
    if not config.plugins["i18n"].building:
        publish(Path(config.site_dir))
