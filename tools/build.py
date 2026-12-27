#!/usr/bin/env python3
"""Build the site: pages/ + templates/ + data/ + static/ -> _site/.

usage: build.py [--out DIR]

A page is an HTML body under pages/ that opens with a comment of
`key: value` lines (title, description, menu, accent).  The body may name
blocks as {{name}}; a block is text from data/ (see BLOCKS).  The output
depends on the inputs alone: no date, no host name, so the same tree
builds the same bytes.
"""
import html
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BuildError(Exception):
    pass


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def load_json(root, name):
    return json.loads(read(os.path.join(root, 'data', name)))


def load_page(path):
    """Return (front matter dict, body) of a page source."""
    text = read(path)
    m = re.match(r'<!--\n(.*?)\n-->\n', text, re.S)
    if not m:
        raise BuildError(f'{path}: no front matter comment')
    meta = {}
    for line in m.group(1).split('\n'):
        if not line.strip():
            continue
        if ':' not in line:
            raise BuildError(f'{path}: front matter line without a key: {line!r}')
        key, value = line.split(':', 1)
        meta[key.strip()] = value.strip()
    for key in ('title', 'description'):
        if not meta.get(key):
            raise BuildError(f'{path}: front matter has no {key}')
    return meta, text[m.end():]


def page_sources(root=ROOT):
    """Yield (relative output path, source path) for every page."""
    base = os.path.join(root, 'pages')
    for folder, dirs, files in os.walk(base):
        dirs.sort()
        for name in sorted(files):
            if name.endswith('.html'):
                full = os.path.join(folder, name)
                yield os.path.relpath(full, base), full


def render_menu(menu, active, root):
    """The menu's markup; `active` is a menu id, `root` the path prefix."""
    def link(item, indent):
        href = item['href']
        if not re.match(r'https?://', href):
            href = root + href
        cls = ' class="active" aria-current="page"' if item['id'] == active else ''
        return f'{indent}<li><a href="{href}"{cls}>{item["label"]}</a>'

    out = []
    for group in menu:
        out.append(f'    <h2>{group["group"]}</h2>')
        out.append('    <ul>')
        for item in group['items']:
            kids = item.get('children', [])
            opened = active == item['id'] or any(k['id'] == active for k in kids)
            if kids and opened:
                out.append(link(item, '      '))
                out.append('        <ul>')
                out += [link(k, '          ') + '</li>' for k in kids]
                out.append('        </ul>')
                out.append('      </li>')
            else:
                out.append(link(item, '      ') + '</li>')
        out.append('    </ul>')
    return '\n'.join(out)


def menu_ids(menu):
    ids = set()
    for group in menu:
        for item in group['items']:
            ids.add(item['id'])
            ids.update(k['id'] for k in item.get('children', []))
    return ids


# --------------------------------------------------------------------------
# Blocks: text a page takes from data/ instead of holding it.
# --------------------------------------------------------------------------

def esc(text):
    return html.escape(text, quote=False)


def block_boards_table(data):
    out = []
    for group in data['boards']['groups']:
        out.append(f'<h3>{esc(group["title"])}</h3>')
        out.append('<div class="table-scroll"><table class="board-table">')
        out.append('  <thead><tr><th>Family</th><th>Board</th><th>RAM</th>'
                   '<th>Non-volatile memory</th></tr></thead>')
        out.append('  <tbody>')
        for family in group['families']:
            rows = family['boards']
            for i, board in enumerate(rows):
                cells = ''
                if i == 0:
                    span = f' rowspan="{len(rows)}"' if len(rows) > 1 else ''
                    note = (f'<br><span class="muted">{esc(family["note"])}</span>'
                            if family.get('note') else '')
                    cells = (f'<th scope="rowgroup"{span} class="family">'
                             f'{esc(family["name"])}{note}</th>')
                detail = (f' <span class="muted">&middot; {esc(board["detail"])}</span>'
                          if board.get('detail') else '')
                out.append(f'    <tr>{cells}<td>{esc(board["name"])}{detail}</td>'
                           f'<td>{esc(board["ram"])}</td><td>{esc(board["nvm"])}</td></tr>')
        out.append('  </tbody>')
        out.append('</table></div>')
    return '\n'.join(out)


def count_boards(data):
    return sum(len(f['boards']) for g in data['boards']['groups'] for f in g['families'])


def count_families(data):
    return sum(len(g['families']) for g in data['boards']['groups'])


MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
          'August', 'September', 'October', 'November', 'December']
WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven',
         'eight', 'nine', 'ten', 'eleven', 'twelve']


def long_date(iso):
    year, month, day = (int(x) for x in iso[:10].split('-'))
    return f'{day} {MONTHS[month - 1]} {year}'


def number_word(n):
    return WORDS[n] if n < len(WORDS) else str(n)


def block_releases(data):
    out = []
    for rel in data['releases']['releases']:
        note = data['release_notes'].get(rel['version'])
        if not note:
            raise BuildError(f'data/release_notes.json has no entry for {rel["version"]}')
        out.append(f'<article class="release" id="v{esc(rel["version"])}">')
        out.append(f'  <h3>TikuOS {esc(rel["version"])} '
                   f'<span class="muted">&middot; {long_date(rel["date"])}</span></h3>')
        out += [f'  <p>{para}</p>' for para in note['text']]
        out.append(f'  <p><a href="{esc(rel["url"])}">Release note and source</a></p>')
        out.append('</article>')
    return '\n'.join(out)


def latest(data):
    return data['releases']['releases'][0]


BLOCKS = {
    'version': lambda d: esc(d['facts']['version']),
    'tagline': lambda d: esc(d['facts']['tagline']),
    'statement': lambda d: esc(d['facts']['statement']),
    'statement_rest': lambda d: esc(d['facts']['statement_rest']),
    'boards_table': block_boards_table,
    'boards_count': lambda d: str(count_boards(d)),
    'families_count': lambda d: number_word(count_families(d)),
    'releases': block_releases,
    'releases_count': lambda d: number_word(len(d['releases']['releases'])),
    'release_date': lambda d: long_date(latest(d)['date']),
    'release_url': lambda d: esc(latest(d)['url']),
}


def expand(text, data, where):
    def sub(m):
        name = m.group(1)
        if name not in BLOCKS:
            raise BuildError(f'{where}: unknown block {{{{{name}}}}}')
        return BLOCKS[name](data)
    return re.sub(r'\{\{([a-z_]+)\}\}', sub, text)


def load_data(root=ROOT):
    return {
        'facts': load_json(root, 'facts.json'),
        'boards': load_json(root, 'boards.json'),
        'releases': load_json(root, 'releases.json'),
        'release_notes': load_json(root, 'release_notes.json'),
    }


def build(out_dir, root=ROOT):
    data = load_data(root)
    menu = json.loads(read(os.path.join(root, 'templates', 'menu.json')))
    template = read(os.path.join(root, 'templates', 'page.html'))
    known = menu_ids(menu)

    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(os.path.join(root, 'static'), out_dir)

    count = 0
    for rel, src in page_sources(root):
        meta, body = load_page(src)
        active = meta.get('menu', '')
        if active and active not in known:
            raise BuildError(f'{src}: menu id {active!r} is not in templates/menu.json')
        root = '../' * rel.count(os.sep)
        title = meta['title']
        page = template
        fields = {
            'title_full': 'TikuOS' if rel == 'index.html' else f'{title} &mdash; TikuOS',
            'description': html.escape(html.unescape(
                expand(meta['description'], data, src)), quote=True),
            'root': root,
            'body_class': f' class="accent-{meta["accent"]}"' if meta.get('accent') else '',
            'menu': render_menu(menu, active, root),
            'body': expand(body.rstrip('\n'), data, src),
        }
        # The body goes in last so text in it is not read as a template field.
        for key in ('title_full', 'description', 'root', 'body_class', 'menu'):
            page = page.replace('{{' + key + '}}', fields[key])
        page = expand(page.replace('{{body}}', '\x00'), data, 'templates/page.html')
        page = page.replace('\x00', fields['body'])
        dest = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'w', encoding='utf-8') as f:
            f.write(page)
        count += 1
    return count


def main(argv):
    out_dir = os.path.join(ROOT, '_site')
    if '--out' in argv:
        out_dir = os.path.abspath(argv[argv.index('--out') + 1])
    try:
        count = build(out_dir)
    except BuildError as e:
        print(f'build: {e}', file=sys.stderr)
        return 1
    print(f'build: {count} pages in {os.path.relpath(out_dir)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
