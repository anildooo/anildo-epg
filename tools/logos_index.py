#!/usr/bin/env python3
"""1019: index van tv-logo/tv-logos voor RoffaTV (roffatv/logos-index.json).

Gebruik: python3 tools/logos_index.py <pad-naar-tv-logos-clone>
De clone mag blobloos zijn (git clone --filter=blob:none --no-checkout --depth 1): alleen de bestandsnamen tellen.
Formaat: {"base": raw-url, "updated": datum, "dirs": {"countries/netherlands": ["npo1-nl", ...], ...}}
"""
import json, subprocess, sys, datetime, collections

repo = sys.argv[1]
files = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", "HEAD"], capture_output=True, text=True, check=True).stdout.split("\n")
dirs = collections.defaultdict(list)
for f in files:
    if not f.startswith("countries/") or not f.lower().endswith(".png"):
        continue
    d, _, name = f.rpartition("/")
    dirs[d].append(name[:-4])
out = {
    "base": "https://raw.githubusercontent.com/tv-logo/tv-logos/main/",
    "source": "https://github.com/tv-logo/tv-logos",
    "updated": datetime.date.today().isoformat(),
    "count": sum(len(v) for v in dirs.values()),
    "dirs": {k: sorted(v) for k, v in sorted(dirs.items())},
}
# Datum alleen vernieuwen als de lijst echt veranderd is (anders elke week een lege wijziging)
try:
    old = json.load(open("roffatv/logos-index.json"))
    if old.get("dirs") == out["dirs"]:
        out["updated"] = old.get("updated", out["updated"])
except (OSError, ValueError):
    pass
json.dump(out, open("roffatv/logos-index.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(out["count"], "logo's in", len(dirs), "mappen")
