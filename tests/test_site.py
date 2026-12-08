"""SEO and hygiene checks on the generated site."""
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.h1, self.images, self.links, self.title, self.meta, self.canonical, self._in = 0, [], [], "", {}, [], None
        self.ld = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.h1 += tag == "h1"
        if tag == "img":
            self.images.append(a)
        if tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content", "")
        if tag == "link" and a.get("rel") == "canonical":
            self.canonical.append(a["href"])
        for key in ("href", "src"):
            if key in a:
                self.links.append(a[key])
        self._in = "ld" if a.get("type") == "application/ld+json" else tag

    def handle_data(self, data):
        if self._in == "title":
            self.title += data
        if self._in == "ld" and data.strip():
            self.ld.append(json.loads(data))

    def handle_endtag(self, tag):
        self._in = None


@pytest.fixture(scope="module")
def pages():
    env_url = "https://example.test/casefile-omega"
    subprocess.run([sys.executable, str(ROOT / "web" / "build.py")], check=True, capture_output=True,
                   env={"SITE_URL": env_url, "PATH": "/usr/bin:/bin"})
    out = {}
    for f in SITE.rglob("*.html"):
        p = Page()
        p.feed(f.read_text())
        out[str(f.relative_to(SITE))] = p
    yield out
    subprocess.run([sys.executable, str(ROOT / "web" / "build.py")], check=True, capture_output=True)


def test_every_page_has_unique_title_description_one_h1_and_canonical(pages):
    assert len(pages) == 6
    titles = [p.title for p in pages.values()]
    descriptions = [p.meta["description"] for p in pages.values()]
    assert len(set(titles)) == len(titles) and len(set(descriptions)) == len(descriptions)
    assert not any(re.search(r"(?i)\b(vite|react app|untitled|lorem)\b", t) for t in titles)
    for name, p in pages.items():
        assert p.h1 == 1, name
        assert all(i.get("alt") for i in p.images), name
        if name != "404.html":
            assert len(p.canonical) == 1 and p.ld, name


def test_internal_links_resolve(pages):
    for name, p in pages.items():
        for link in p.links:
            if link.startswith("/casefile-omega/"):
                target = SITE / link.removeprefix("/casefile-omega/")
                assert (target / "index.html").exists() or target.is_file(), f"{name}: {link}"


def test_discovery_files_and_no_source_maps(pages):
    urls = [e.text for e in ET.parse(SITE / "sitemap.xml").iter() if e.tag.endswith("loc")]
    assert len(urls) == 5
    for f in ("robots.txt", "llms.txt", "favicon.ico", "favicon.svg", "site.webmanifest"):
        assert (SITE / f).stat().st_size > 0
    assert not list(SITE.rglob("*.map"))
    assert not any("sourceMappingURL" in f.read_text() for f in SITE.rglob("*.js"))
    assert sum(f.stat().st_size for f in SITE.rglob("*.js")) < 40_000
