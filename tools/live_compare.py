#!/usr/bin/env python3
"""Compare the files of a site directory with what a host serves.

usage: live_compare.py <site dir> <base url>

Prints one line per file (same, DIFFERS, or the HTTP status) and exits 1
when any file differs or is not served.  Dot files, files under a dot
directory and a file named LICENSE are not compared.
"""
import hashlib, os, sys, urllib.request, urllib.error

site, base = sys.argv[1], sys.argv[2].rstrip('/')
bad = 0
names = []
for root, dirs, files in os.walk(site):
    dirs[:] = [d for d in dirs if not d.startswith('.')]
    for f in files:
        if f.startswith('.') or f == 'LICENSE':
            continue
        names.append(os.path.relpath(os.path.join(root, f), site))
for name in sorted(names):
    local = open(os.path.join(site, name), 'rb').read()
    try:
        with urllib.request.urlopen(base + '/' + name, timeout=30) as r:
            live = r.read()
    except urllib.error.HTTPError as e:
        print(f'{name}: HTTP {e.code}')
        bad += 1
        continue
    if live == local:
        print(f'{name}: same ({len(local)} bytes, sha256 {hashlib.sha256(local).hexdigest()[:12]})')
    else:
        print(f'{name}: DIFFERS (local {len(local)} bytes, live {len(live)} bytes)')
        bad += 1
print(f'{len(names)} files, {bad} not the same')
sys.exit(1 if bad else 0)
