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
SITE_ORIGIN = 'https://tiku-os.org'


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


def format_target(meta):
    parts = [f'<code>MCU={esc(meta["mcu"])}</code>']
    if meta.get('board'):
        parts.append(f'<code>BOARD={esc(meta["board"])}</code>')
    if meta.get('alt_mcu'):
        parts.append(f'<span class="muted">or</span> <code>MCU={esc(meta["alt_mcu"])}</code>')
    return '<br>'.join(parts)


def block_boards_table(data):
    board_meta = data.get('board_meta', {})
    has_meta = bool(board_meta)
    out = []
    for group in data['boards']['groups']:
        out.append(f'<h3>{esc(group["title"])}</h3>')
        out.append('<div class="table-scroll"><table class="board-table'
                   + (' board-table-5' if has_meta else '') + '">')
        if has_meta:
            out.append('  <thead><tr><th>Family</th><th>Board</th><th>Build target</th>'
                       '<th>RAM</th><th>Non-volatile</th></tr></thead>')
        else:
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
                meta = board_meta.get(board['name']) if has_meta else None
                caps = ''
                if meta and meta.get('caps'):
                    caps = f'<br><span class="board-caps">{esc(meta["caps"])}</span>'
                target_cell = f'<td>{format_target(meta)}</td>' if has_meta and meta else ('<td></td>' if has_meta else '')
                out.append(f'    <tr>{cells}<td>{esc(board["name"])}{detail}{caps}</td>'
                           f'{target_cell}'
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
        out.append(f'  <p><a href="{esc(rel["url"])}">Release notes and source archive</a></p>')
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
    data = {
        'facts': load_json(root, 'facts.json'),
        'boards': load_json(root, 'boards.json'),
        'releases': load_json(root, 'releases.json'),
        'release_notes': load_json(root, 'release_notes.json'),
    }
    meta_path = os.path.join(root, 'data', 'board_meta.json')
    if os.path.exists(meta_path):
        data['board_meta'] = load_json(root, 'board_meta.json')
    return data


def canonical_for(rel):
    rel_url = rel.replace(os.sep, '/')
    if rel_url == 'index.html':
        return f'{SITE_ORIGIN}/'
    if rel_url.endswith('/index.html'):
        return f'{SITE_ORIGIN}/{rel_url[:-len("index.html")]}'
    return f'{SITE_ORIGIN}/{rel_url}'


def write_sitemap(out_dir, rels):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for rel in sorted(rels):
        if rel == '404.html':
            continue
        lines.append(f'  <url><loc>{esc(canonical_for(rel))}</loc></url>')
    lines.append('</urlset>')
    with open(os.path.join(out_dir, 'sitemap.xml'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def build(out_dir, root=ROOT):
    data = load_data(root)
    menu = json.loads(read(os.path.join(root, 'templates', 'menu.json')))
    template = read(os.path.join(root, 'templates', 'page.html'))
    known = menu_ids(menu)

    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(os.path.join(root, 'static'), out_dir)

    count = 0
    built_rels = []
    for rel, src in page_sources(root):
        meta, body = load_page(src)
        active = meta.get('menu', '')
        if active and active not in known:
            raise BuildError(f'{src}: menu id {active!r} is not in templates/menu.json')
        prefix = '../' * rel.count(os.sep)
        title = meta['title']
        og_title = 'TikuOS' if rel == 'index.html' else f'{html.unescape(title)} — TikuOS'
        og_image = meta.get('og_image', f'{SITE_ORIGIN}/images/tikusurface-desktop.png')
        page = template
        fields = {
            'title_full': 'TikuOS' if rel == 'index.html' else f'{title} &mdash; TikuOS',
            'og_title': html.escape(og_title, quote=True),
            'og_image': html.escape(og_image, quote=True),
            'canonical_url': html.escape(canonical_for(rel), quote=True),
            'description': html.escape(html.unescape(
                expand(meta['description'], data, src)), quote=True),
            'root': prefix,
            'body_class': f' class="accent-{meta["accent"]}"' if meta.get('accent') else '',
            'menu': render_menu(menu, active, prefix),
            'body': expand(body.rstrip('\n'), data, src),
        }
        # The body goes in last so text in it is not read as a template field.
        for key in ('title_full', 'og_title', 'og_image', 'canonical_url',
                    'description', 'root', 'body_class', 'menu'):
            page = page.replace('{{' + key + '}}', fields[key])
        page = expand(page.replace('{{body}}', '\x00'), data, 'templates/page.html')
        page = page.replace('\x00', fields['body'])
        dest = os.path.join(out_dir, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'w', encoding='utf-8') as f:
            f.write(page)
        built_rels.append(rel)
        count += 1
    write_sitemap(out_dir, built_rels)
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
