#!/usr/bin/env python3
"""Scan agent documentation for phrases known to be stale.

Usage: python3 check_stale_docs.py [workspace-root]   (default: current directory)

Scans every <repo>/AGENTS.md, <repo>/.agents/**/*.md and <root>/.kiro/{prompts,skills,steering}/**/*.md.
Each rule is (regex, reason, allow-regex). A line matching the regex is reported unless it also matches
the allow-regex (used for lines that mention the stale claim in order to correct it).
Prints one JSON object; exit 0 = clean, 1 = findings. Read-only, stdlib only.
Add a rule whenever a doc fix reveals a claim that could creep back.
"""
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")

RULES = [
    (r"Apache httpd \+ Node|httpd:2\.4.*nodejs|apk add[^\n]*nodejs|node dist/server\.js\s*&",
     "npm image is a single node:22-alpine stage with no Apache (Dockerfile.npm)",
     r"no Apache|not a plain|predates|stale|previously|used to"),
    (r"only if (the )?pointer (actually )?moved|commit if moved|\(if moved\)",
     "update-submodule job is unguarded (git add/commit/push, no guard)",
     r"unguarded|no guard|unconditional|not guarded|without a guard|previously|stale"),
    (r"as `?outsideworx <info@outsideworx\.net>`?",
     "update-submodule sets no git identity",
     r"no git identity|does not set|sets no"),
    (r"deploy\.sh --install|\| `--install`",
     "deploy.sh has no --install flag (only --host, --network, --secrets)",
     r"no `?--install|does not exist"),
    (r"tunde-divat\.localhost",
     "test domain is tundedivat.localhost",
     r"^$"),
    (r"<name>@swarm|`compress`[^.\n]*defined (on|in) `?compose-test",
     "middlewares are referenced by plain name; compose-test.yaml defines none",
     r"^$"),
    (r"\ball 8 sites\b|\b7 static\b|\bthe (three|four|seven|eight) (static )?sites\b",
     "hardcoded site counts go stale; list names or say 'every site'",
     r"^$"),
    (r"Traefik dashboard",
     "Traefik port 81 serves metrics and /ping only; no dashboard",
     r"no dashboard|not a dashboard|no Traefik dashboard"),
    (r"image:\s*\S+:(v?\d+|v?\d+\.\d+|latest)\s*$|tracks the `v\d+` tag",
     "third-party images are pinned to exact versions (services compose files); services' own image uses latest",
     r"outsideworx/|python:|postgres:19-vectorchord|^$"),
    (r"NODE_ENV=production[^\n]*(toggles|enables)[^\n]*CSP",
     "NODE_ENV does not control the CSP (apps/api/src/app.ts)",
     r"^$"),
]


def files():
    for p in sorted(root.glob("*/AGENTS.md")):
        yield p
    for p in sorted(root.glob("*/.agents/**/*.md")):
        yield p
    for sub in ("prompts", "skills", "steering"):
        for p in sorted((root / ".kiro" / sub).glob("**/*.md")):
            if not any(part.endswith("-workspace") for part in p.parts):
                yield p


findings = []
for f in files():
    try:
        lines = f.read_text().splitlines()
    except OSError:
        continue
    for n, line in enumerate(lines, 1):
        for rx, reason, allow in RULES:
            if re.search(rx, line) and not re.search(allow, line):
                findings.append({"file": str(f.relative_to(root)), "line": n, "reason": reason, "text": line.strip()[:160]})

print(json.dumps({"status": "ok" if not findings else "stale", "data": {"findings": findings}}, indent=2))
sys.exit(1 if findings else 0)
