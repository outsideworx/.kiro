#!/usr/bin/env python3
"""Check that the site lists in the sites and services repos agree.

Usage: python3 check_sites.py [workspace-root]   (default: current directory)

Compares: build matrix (sites/.github/workflows/build.yaml), sites/compose.yaml,
sites/compose-test.yaml, services/prometheus.yaml, services/prometheus-test.yaml.
Prints one JSON object. Exit code 0 = consistent, 1 = problems found.
Standard library only (no PyYAML needed). Read-only.
"""
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")


def read(rel):
    try:
        return (root / rel).read_text()
    except OSError as e:
        raise SystemExit(json.dumps({"status": "error", "message": f"{rel}: {e.strerror}"}))


def matrix_names(text):
    return set(re.findall(r"^\s+- name: ([\w-]+)\s*$", text, re.M))


def compose_services(text):
    block = re.search(r"^services:\n((?:[ ]{2,}.*\n|\n)*)", text, re.M)
    return set(re.findall(r"^  ([\w-]+):\s*$", block.group(1) if block else "", re.M))


def prom_sites(text, prefix):
    job = re.search(r"job_name: sites\n.*?targets:\s*\[(.*?)\]", text, re.S)
    names = re.findall(r'"([^"]+)"', job.group(1) if job else "")
    return {n[len(prefix):] if n.startswith(prefix) else n for n in names}


matrix = matrix_names(read("sites/.github/workflows/build.yaml"))
prod = compose_services(read("sites/compose.yaml"))
test = compose_services(read("sites/compose-test.yaml"))
prom = prom_sites(read("services/prometheus.yaml"), "sites_")
prom_test = prom_sites(read("services/prometheus-test.yaml"), "")

problems = []


def compare(label, expected, actual, name):
    for m in sorted(expected - actual):
        problems.append(f"{m}: in matrix but missing from {name}")
    for m in sorted(actual - expected):
        problems.append(f"{m}: in {name} but missing from matrix")


compare("prod", matrix, prod, "sites/compose.yaml")
compare("test", matrix, test, "sites/compose-test.yaml")
compare("prom", matrix, prom, "services/prometheus.yaml")
# The test Prometheus intentionally scrapes only a subset; flag unknown names only.
for n in sorted(prom_test - matrix):
    problems.append(f"{n}: in services/prometheus-test.yaml but not in matrix")

print(json.dumps({
    "status": "ok" if not problems else "mismatch",
    "data": {"matrix": sorted(matrix), "problems": problems},
}, indent=2))
sys.exit(1 if problems else 0)
