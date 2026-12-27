#!/usr/bin/env python3
"""Write data/ from the pinned TikuOS revision and the GitHub releases.

usage: sync_facts.py [--offline] [--check]

  facts.json     version and tagline from tiku.h, the statement from the
                 first paragraph of README.md
  boards.json    the two board tables of README.md
  releases.json  the published releases of tikuos/tikuOS (skipped with
                 --offline; it is the one fact read from the network)

--check writes nothing: it exits 1 when a file under data/ differs from
what the pinned revision gives.
"""
import json
import os
import re
import sys
import urllib.request

import tree

ROOT = tree.ROOT
RELEASES_API = 'https://api.github.com/repos/tikuos/tikuOS/releases?per_page=100'


def facts(t, lock=None):
    header = t.show('tiku.h')
    version = re.search(r'#define\s+TIKU_VERSION\s+"([^"]+)"', header).group(1)
    tagline = re.search(r'#define\s+TIKU_TAGLINE\s+"([^"]+)"', header).group(1)
    readme = t.show('README.md')
    lines = []
    for line in readme.split('\n'):
        if line.startswith('#') and not lines:
            continue
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line.strip())
    para = ' '.join(lines)
    m = re.match(r'(TikuOS is .*?\.)\s+(.*)', para)
    if not m:
        raise SystemExit('sync_facts: README.md does not open with the statement')
    first, rest = m.groups()
    lock = lock or tree.lock()['tikuos']
    return {'version': version, 'tagline': tagline, 'statement': first,
            'statement_rest': rest, 'tag': lock['tag'], 'commit': lock['commit']}


def plain(cell):
    cell = re.sub(r'<[^>]+>', '', cell)
    return cell.replace('**', '').strip()


def boards(t):
    readme = t.show('README.md')
    m = re.search(r'(?ms)^## [^\n]*Supported boards\n(.*?)^## ', readme)
    if not m:
        raise SystemExit('sync_facts: README.md has no "Supported boards" section')
    groups, group, family = [], None, None
    for line in m.group(1).split('\n'):
        if line.startswith('### '):
            title = re.sub(r'^[^A-Za-z]+', '', line[4:]).strip()
            group = {'title': title, 'families': []}
            groups.append(group)
            family = None
        elif line.startswith('|') and group is not None:
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
            if len(cells) != 4 or cells[0] == 'Family' or re.fullmatch(r':?-+:?', cells[0]):
                continue
            if cells[0]:
                name, _, note = cells[0].partition('<br>')
                family = {'name': plain(name), 'note': plain(note), 'boards': []}
                group['families'].append(family)
            board, _, detail = cells[1].partition(' · ')
            family['boards'].append({'name': plain(board), 'detail': plain(detail),
                                     'ram': plain(cells[2]), 'nvm': plain(cells[3])})
        elif group is not None and group['families'] and line.strip() and not line.startswith('|'):
            group = None                    # prose after the tables
    if not groups:
        raise SystemExit('sync_facts: no board table found in README.md')
    return {'groups': groups}


def version_of(name):
    m = re.search(r'(\d+)\.(\d+)(?:\.(\d+))?', name)
    if not m:
        raise SystemExit(f'sync_facts: no version in release name {name!r}')
    a, b, c = m.groups()
    return f'{a}.{b}{c}' if c is not None else f'{a}.{b}'


def releases():
    req = urllib.request.Request(RELEASES_API, headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': 'site-build'})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = json.load(r)
    out = [{'version': version_of(x['name']), 'tag': x['tag_name'],
            'date': x['published_at'][:10], 'name': x['name'],
            'url': x['html_url']}
           for x in raw if not x['draft'] and not x['prerelease']]
    out.sort(key=lambda x: x['date'], reverse=True)
    return {'releases': out}


def dump(obj):
    return json.dumps(obj, indent=2, ensure_ascii=False) + '\n'


def main(argv):
    t = tree.tikuos()
    files = {'facts.json': facts(t), 'boards.json': boards(t)}
    if '--offline' not in argv:
        files['releases.json'] = releases()
    bad = 0
    for name, obj in files.items():
        path = os.path.join(ROOT, 'data', name)
        text = dump(obj)
        if '--check' in argv:
            have = open(path, encoding='utf-8').read() if os.path.exists(path) else ''
            if have != text:
                print(f'sync_facts: data/{name} differs from the pinned revision')
                bad += 1
        else:
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
            print(f'sync_facts: wrote data/{name}')
    return 1 if bad else 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except tree.TreeError as e:
        print(f'sync_facts: {e}', file=sys.stderr)
        sys.exit(1)
