#!/usr/bin/env python3
"""Validate the SEO/health files of a static site repo.

Usage: python3 check_seo.py <site-repo-dir>
Checks robots.txt, sitemap.xml and metrics.txt against the conventions in SKILL.md.
Prints one JSON object; exit code 0 = ok, 1 = problems. Read-only, stdlib only.
"""
import json
import re
import sys
from pathlib import Path

site = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
problems = []


def read(name):
    p = site / name
    if not p.is_file():
        problems.append(f"{name}: missing")
        return None
    return p.read_text()


robots = read("robots.txt")
if robots is not None:
    lines = [l.strip() for l in robots.splitlines() if l.strip()]
    if "Disallow: /" not in lines:
        problems.append("robots.txt: missing 'Disallow: /'")
    if "Allow: /sitemap.xml" not in lines:
        problems.append("robots.txt: missing 'Allow: /sitemap.xml'")
    if not any(l.startswith("Sitemap: https://") for l in lines):
        problems.append("robots.txt: missing HTTPS 'Sitemap:' line")
    if "Allow: /favicon.ico" not in lines:
        problems.append("robots.txt: no 'Allow: /favicon.ico' (older sites omit it; new sites should include it)")

sitemap = read("sitemap.xml")
if sitemap is not None:
    locs = re.findall(r"<loc>(.*?)</loc>", sitemap)
    if len(locs) != 1:
        problems.append(f"sitemap.xml: expected exactly 1 <loc>, found {len(locs)}")
    for loc in locs:
        if loc.endswith(".html"):
            problems.append(f"sitemap.xml: <loc> should be extensionless: {loc}")
    if "<changefreq>monthly</changefreq>" not in sitemap:
        problems.append("sitemap.xml: changefreq should be 'monthly'")
    if "<priority>1.0</priority>" not in sitemap:
        problems.append("sitemap.xml: priority should be '1.0'")

metrics = read("metrics.txt")
if metrics is not None and metrics.strip() != "up 1":
    problems.append(f"metrics.txt: expected 'up 1', found {metrics.strip()!r}")

print(json.dumps({"status": "ok" if not problems else "problems", "data": {"site": str(site), "problems": problems}}, indent=2))
sys.exit(1 if problems else 0)
