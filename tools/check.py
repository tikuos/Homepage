#!/usr/bin/env python3
"""Check the built site against its own rules and the pinned TikuOS tree.

usage: check.py [--site DIR] [--only NAME[,NAME]] [--strict] [--outside]

  markup    balanced tags, one title, a description, one h1, alt text, unique ids
  parts     a page body carries no part the template owns (menu, header, style)
  one-host  no stylesheet, script, font, frame or picture from another host
  links     every link and picture inside the site names a built file
  names     identifiers, tree paths, make variables, MCU values and shell
            commands on a page exist in the pinned TikuOS revision
  boards    data/ equals what the pinned revision gives; the Boards page shows it
  version   one version on the site: tiku.h's, which is the latest release's
  prose     no word from the Banned table of prose-style.md outside code
  outside   (--outside only) every link to another host answers

A page listed in legacy.txt holds text from before the pinned revision:
names, version and prose findings on it are counted but do not fail the
run unless --strict is given.  Exits 1 on a failing finding.
"""
import ast
import html
import os
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser

import build
import sync_facts
import tree

VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
        'meta', 'source', 'track', 'wbr'}
# Elements that run inside a line of text; every other element ends a word,
# so two table cells do not read as one.
INLINE = {'a', 'abbr', 'b', 'code', 'em', 'i', 'kbd', 'span', 'strong', 'sub',
          'sup', 'var'}
TEMPLATE_PARTS = ('nav', 'header', 'footer', 'style', 'script', 'link', 'main',
                  'html', 'head', 'body', 'title', 'meta')


class Page(HTMLParser):
    """One built page: its tags, links, ids and text."""

    def __init__(self, name, text):
        super().__init__(convert_charrefs=True)
        self.name = name
        self.raw = text
        self.stack = []
        self.problems = []
        self.ids = []
        self.links = []          # (attribute, value, tag, rel)
        self.titles = 0
        self.h1 = 0
        self.description = None
        self.images_without_alt = 0
        self.has_main = False
        self.text = []           # (text, in_main, in_code, in_pre, link target)
        self.href = None
        self.first_cells = []    # code spans in the first cell of a table row
        self.rows = []           # (first cell's code span or None, text of each cell)
        self.cell = None
        self._span = None
        self._row = None
        self.feed(text)
        self.close()
        for tag in self.stack:
            self.problems.append(f'<{tag}> is never closed')

    def _edge(self, tag):
        if tag not in INLINE:
            self.handle_data('\n' if 'pre' in self.stack else ' ')

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self._edge(tag)
        if 'id' in a:
            self.ids.append(a['id'])
        for key in ('href', 'src'):
            if key in a and a[key] is not None:
                self.links.append((key, a[key], tag, a.get('rel', '')))
        if tag == 'a':
            self.href = a.get('href')
        elif tag == 'tr':
            self.cell = -1
            self._row = [None, []]
        elif tag in ('td', 'th') and self.cell is not None:
            self.cell += 1
            self._row[1].append('')
        elif tag == 'code' and self.cell == 0 and 'td' in self.stack:
            self._span = []
        if tag == 'title':
            self.titles += 1
        elif tag == 'h1':
            self.h1 += 1
        elif tag == 'main':
            self.has_main = True
        elif tag == 'meta' and a.get('name') == 'description':
            self.description = a.get('content', '')
        elif tag == 'img' and not a.get('alt'):
            self.images_without_alt += 1
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        self._edge(tag)
        if tag == 'a':
            self.href = None
        elif tag == 'tr':
            if self._row is not None:
                self.rows.append((self._row[0], self._row[1]))
            self.cell = self._row = None
        elif tag == 'code' and self._span is not None:
            self.first_cells.append(''.join(self._span))
            if self._row is not None and self._row[0] is None:
                self._row[0] = ''.join(self._span)
            self._span = None
        if not self.stack:
            self.problems.append(f'</{tag}> closes nothing')
        elif self.stack[-1] == tag:
            self.stack.pop()
        elif tag in self.stack:
            while self.stack[-1] != tag:
                self.problems.append(f'<{self.stack.pop()}> is not closed before </{tag}>')
            self.stack.pop()
        else:
            self.problems.append(f'</{tag}> closes nothing')

    def handle_data(self, data):
        if self._span is not None:
            self._span.append(data)
        if self._row is not None and self._row[1]:
            self._row[1][-1] += data
        self.text.append((data, 'main' in self.stack,
                          'code' in self.stack or 'pre' in self.stack,
                          'pre' in self.stack, self.href))

    def main_text(self, code=None):
        """Text inside <main>; code=True only code, False only prose.

        With code=True a line break stands where prose lay between two
        pieces, so that two code spans do not read as one word.
        """
        if code is not True:
            return ''.join(t for t, in_main, in_code, _, _ in self.text
                           if in_main and (code is None or in_code == code))
        out, gap = [], False
        for t, in_main, in_code, _, _ in self.text:
            if in_main and in_code:
                if gap and out:
                    out.append('\n')
                out.append(t)
                gap = False
            else:
                gap = True
        return ''.join(out)

    def pre_blocks(self):
        """The text of each <pre> inside <main>, one string per run."""
        out, run = [], []
        for t, in_main, _, in_pre, _ in self.text:
            if in_main and in_pre:
                run.append(t)
            elif run:
                out.append(''.join(run))
                run = []
        if run:
            out.append(''.join(run))
        return out


class Site:
    def __init__(self, root, site_dir):
        self.root = root
        self.dir = site_dir
        self.pages = {}
        for folder, dirs, files in os.walk(site_dir):
            dirs.sort()
            for name in sorted(files):
                if name.endswith('.html'):
                    full = os.path.join(folder, name)
                    rel = os.path.relpath(full, site_dir)
                    self.pages[rel] = Page(rel, build.read(full))
        path = os.path.join(root, 'legacy.txt')
        self.legacy = set()
        if os.path.exists(path):
            self.legacy = {l.strip() for l in build.read(path).split('\n')
                           if l.strip() and not l.startswith('#')}
        self._tikuos = None
        self._nested = None
        self._subs = None

    def tikuos(self):
        if self._tikuos is None:
            self._tikuos = tree.Tree(tree.tikuos_root(),
                                     self.lock()['tikuos']['commit'])
        return self._tikuos

    def nested(self):
        if self._nested is None:
            self._nested = {
                name: tree.Tree(os.path.join(tree.tikuos_root(), name), entry['commit'])
                for name, entry in self.lock().items() if name != 'tikuos'}
        return self._nested

    def submodules(self):
        """The submodules of the pinned TikuOS commit, as {path: Tree}."""
        if self._subs is None:
            self._subs = {
                name: tree.Tree(os.path.join(tree.tikuos_root(), name), commit)
                for name, commit in self.tikuos().gitlinks().items()}
        return self._subs

    def lock(self):
        import json
        return json.loads(build.read(os.path.join(self.root, 'site.lock')))


# --------------------------------------------------------------------------

def check_markup(site):
    out = []
    for name, page in site.pages.items():
        out += [(name, p) for p in page.problems]
        if page.titles != 1:
            out.append((name, f'{page.titles} <title> elements, want 1'))
        if not page.description:
            out.append((name, 'no description'))
        if page.h1 != 1:
            out.append((name, f'{page.h1} <h1> elements, want 1'))
        if not page.has_main:
            out.append((name, 'no <main>'))
        if page.images_without_alt:
            out.append((name, f'{page.images_without_alt} picture(s) without alt text'))
        seen = set()
        for i in page.ids:
            if i in seen:
                out.append((name, f'id "{i}" is used twice'))
            seen.add(i)
    return out


def check_parts(site):
    out = []
    for rel, src in build.page_sources(site.root):
        _, body = build.load_page(src)
        for tag in TEMPLATE_PARTS:
            if re.search(rf'<{tag}[\s>]', body, re.I):
                out.append((rel, f'the page body carries its own <{tag}>'))
    return out


def is_outside(url):
    return bool(re.match(r'(?:[a-z][a-z0-9+.-]*:)?//', url, re.I))


def check_one_host(site):
    out = []
    origin = build.SITE_ORIGIN + '/'
    for name, page in site.pages.items():
        for key, value, tag, rel in page.links:
            if tag == 'a':
                continue
            if tag == 'link' and rel.lower() == 'canonical' and value.startswith(origin):
                continue
            if is_outside(value):
                out.append((name, f'<{tag} {key}> loads {value} from another host'))
        if re.search(r'url\(\s*["\']?(?:https?:)?//', page.raw):
            out.append((name, 'a style in the page loads from another host'))
    for folder, _, files in os.walk(site.dir):
        for f in files:
            if f.endswith('.css'):
                css = build.read(os.path.join(folder, f))
                rel = os.path.relpath(os.path.join(folder, f), site.dir)
                if re.search(r'@import', css):
                    out.append((rel, 'the stylesheet imports another stylesheet'))
                if re.search(r'url\(\s*["\']?(?:https?:)?//', css):
                    out.append((rel, 'the stylesheet loads from another host'))
    return out


def check_links(site):
    out = []
    for name, page in site.pages.items():
        base = os.path.dirname(name)
        for key, value, tag, _ in page.links:
            if is_outside(value) or re.match(r'(mailto|tel):', value):
                continue
            target, _, frag = value.partition('#')
            rel = os.path.normpath(os.path.join(base, target)) if target else name
            if rel.startswith('..'):
                out.append((name, f'{value} points outside the site'))
                continue
            full = os.path.join(site.dir, rel)
            if os.path.isdir(full):
                rel = os.path.join(rel, 'index.html')
                full = os.path.join(site.dir, rel)
            if not os.path.isfile(full):
                out.append((name, f'{value} names no built file'))
            elif frag and rel in site.pages and frag not in site.pages[rel].ids:
                out.append((name, f'{value}: no element with id "{frag}"'))
    return out


IDENT = re.compile(r'\b(?:tiku|TIKU)_[A-Za-z0-9_]*[A-Za-z0-9]')
MAKEVAR = re.compile(r'(?<![\w$({/-])([A-Z][A-Z0-9_]{2,})=([^\s<>&;]*)')
PROMPT = re.compile(r'^\s*tikuOS(?::[^>\s]*)?>\s*(\S+)', re.M)


def mcu_values(t):
    """MCU names the Makefile accepts: those with a default board that the
    refused list does not hold."""
    mk = t.show('Makefile')
    refused = set()
    m = re.search(r'^REFUSED_BOARDS\s*:?=\s*(.*)$', mk, re.M)
    if m:
        refused = set(m.group(1).split())
    return {mcu for mcu, board in
            re.findall(r'^DEFAULT_BOARD_(\S+)\s*:?=\s*(\S+)', mk, re.M)
            if board not in refused}


def shell_commands(t):
    return set(re.findall(r'^\s*\{"([^"]+)",\s*"', t.show('shell/tiku_shell.c'), re.M))


def check_names(site):
    t = site.tikuos()
    nested = {**site.submodules(), **site.nested()}
    trees = [t, *nested.values()]
    top = t.top_dirs() | set(nested)
    mcus = mcu_values(t)
    commands = shell_commands(t)
    path_re = re.compile(r'(?<![\w/.<-])((?:%s)/[A-Za-z0-9_./<>*-]*)'
                         % '|'.join(sorted(re.escape(d) for d in top)))
    seen = {}

    def known(word, prefix=False):
        key = (word, prefix)
        if key not in seen:
            if prefix:
                seen[key] = any(tree._git(x.repo, 'grep', '-q', '-F', '-e', word,
                                          x.commit, check=False).returncode == 0
                                for x in trees)
            else:
                seen[key] = any(x.has_word(word) for x in trees)
        return seen[key]

    def path_known(path):
        first, _, rest = path.partition('/')
        if first in nested:
            return not rest or nested[first].has_path(rest)
        return t.has_path(path)

    out = []
    for name, page in site.pages.items():
        text = page.main_text()
        for m in IDENT.finditer(text):
            word = m.group(0)
            tail = text[m.end():m.end() + 2]
            prefix = bool(re.match(r'_?[*<]', tail))
            if not known(word, prefix):
                out.append((name, f'{word}{"*" if prefix else ""} is not in the pinned tree'))
        for m in path_re.finditer(text):
            path = m.group(1).rstrip('.,;:')
            cut = re.search(r'[<*]', path)
            if cut:                          # a pattern: check the part before it
                path = path[:cut.start()].rsplit('/', 1)[0]
            if path and not path_known(path):
                out.append((name, f'{m.group(1)} is not a path of the pinned tree'))
        code = page.main_text(code=True)
        for m in MAKEVAR.finditer(code):
            var, value = m.groups()
            if var == 'MCU':
                if value and not value.startswith(('<', '$')) and value not in mcus:
                    out.append((name, f'MCU={value} is not an MCU the pinned Makefile builds'))
            elif not any(x.has_word(var, 'Makefile', '*.mk') for x in trees):
                out.append((name, f'{var}= is not a make variable of the pinned tree'))
        for block in page.pre_blocks():
            aliases = set(re.findall(r'>\s*alias\s+(\S+)', block))
            for m in PROMPT.finditer(block):
                cmd = m.group(1)
                if cmd not in commands and cmd not in aliases:
                    out.append((name, f'"{cmd}" is not in the pinned shell command table'))
    return sorted(set(out))


def check_boards(site):
    t = site.tikuos()
    out = []
    for fname, want in (('boards.json', sync_facts.boards(t)),
                        ('facts.json', sync_facts.facts(t, site.lock()['tikuos']))):
        have = build.load_json(site.root, fname)
        if have != want:
            out.append((f'data/{fname}', 'differs from the pinned revision: run tools/sync_facts.py'))
    meta_path = os.path.join(site.root, 'data', 'board_meta.json')
    if os.path.exists(meta_path):
        meta = build.load_json(site.root, 'board_meta.json')
        mcus = mcu_values(t)
        for group in build.load_json(site.root, 'boards.json')['groups']:
            for family in group['families']:
                for board in family['boards']:
                    entry = meta.get(board['name'])
                    if not entry:
                        out.append(('data/board_meta.json',
                                    f'missing build metadata for {board["name"]}'))
                    else:
                        for key in ('mcu', 'alt_mcu'):
                            if entry.get(key) and entry[key] not in mcus:
                                out.append(('data/board_meta.json',
                                            f'{board["name"]}: {key}={entry[key]} is not a built MCU'))
    page = site.pages.get('support-platforms.html')
    if page is None:
        out.append(('support-platforms.html', 'the Boards page is not built'))
    else:
        text = ' '.join(page.main_text().split())
        for group in build.load_json(site.root, 'boards.json')['groups']:
            for family in group['families']:
                for board in family['boards']:
                    if board['name'] not in text:
                        out.append(('support-platforms.html',
                                    f'the page does not show {board["name"]}'))
    return out


VERSION = re.compile(r'(?<![\w.])v?(0\.0[0-9])(?![\w]|\.[0-9])')


def check_version(site):
    data = build.load_data(site.root)
    version = data['facts']['version']
    out = []
    newest = data['releases']['releases'][0]['version']
    if newest != version:
        out.append(('data/releases.json',
                    f'the latest release is {newest}, tiku.h at the pin says {version}'))
    for rel in data['releases']['releases']:
        if rel['version'] not in data['release_notes']:
            out.append(('data/release_notes.json', f'no paragraph for release {rel["version"]}'))
    for name, page in site.pages.items():
        if name == 'releases.html':
            continue
        for text, in_main, _, _, href in page.text:
            if not in_main:
                continue
            for m in VERSION.finditer(text):
                found = m.group(1)
                # An earlier release is named through a link to its entry.
                entry = re.search(r'(?:^|/)releases\.html#v([0-9.]+)$', href or '')
                if found != version and not (entry and entry.group(1) == found):
                    out.append((name, f'names version {found}; the pinned version is {version}'))
    return sorted(set(out))


def banned_patterns(t):
    """The Banned table as the pinned tools/check_prose_style.py holds it."""
    module = ast.parse(t.show('tools/check_prose_style.py'))
    for node in module.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and getattr(node.targets[0], 'id', '') == 'BANNED'):
            out = []
            for item in node.value.elts:
                call, reason = item.elts
                pattern = ast.literal_eval(call.args[0])
                flags = re.I if len(call.args) > 1 else 0
                out.append((re.compile(pattern, flags), ast.literal_eval(reason)))
            return out
    raise tree.TreeError('tools/check_prose_style.py at the pin has no BANNED list')


SIGNATURE = re.compile(r'^((?:tiku|TIKU)_\w+) ?\((.*)\)$')
C_COMMENT = re.compile(r'/\*.*?\*/|//[^\n]*', re.S)
NOT_A_TYPE = {'return', 'else', 'do', 'case', 'sizeof', 'define'}


def split_params(text):
    """The parameters of a parenthesised list; none for an empty list or void."""
    text = text.strip()
    if text in ('', 'void'):
        return []
    out, depth, cur = [], 0, ''
    for ch in text:
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
        if ch == ',' and depth == 0:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    out.append(cur.strip())
    return out


def closing_paren(text, start):
    """Index of the ')' that closes the '(' just before `start`, or None."""
    depth = 1
    for i in range(start, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i
    return None


def declared_params(t, name):
    """The parameter list of each declaration of `name` in the pinned headers:
    function-like macros, prototypes and inline definitions."""
    found = []
    for path in t.files_with_word(name, '*.h'):
        text = C_COMMENT.sub(' ', t.show(path))
        for m in re.finditer(r'#[ \t]*define[ \t]+' + re.escape(name) + r'\(([^)]*)\)', text):
            found.append(split_params(m.group(1)))
        for m in re.finditer(r'\b' + re.escape(name) + r'\s*\(', text):
            end = closing_paren(text, m.end())
            before = re.search(r'([\w*]+)\s*$', text[:m.start()])
            if end is None or not before or before.group(1) in NOT_A_TYPE:
                continue
            after = text[end + 1:end + 40].lstrip()
            if after[:1] in (';', '{') or after.startswith('__attribute__'):
                found.append(split_params(text[m.end():end]))
    return found


STRUCT = re.compile(r'(?:typedef\s+)?struct\s*(\w*)\s*\{(.*?)\}\s*(\w*)\s*;', re.S)
CONSTANT = re.compile(r'^TIKU_[A-Z0-9_]+$')
NUMBER = re.compile(r'^(0[xX][0-9a-fA-F]+|\d+)$')


def struct_fields(body):
    """The field names of a structure body, conditional fields included."""
    body = C_COMMENT.sub(' ', body)
    body = '\n'.join(line for line in body.split('\n') if not line.lstrip().startswith('#'))
    out = []
    for decl in body.split(';'):
        decl = ' '.join(decl.split())
        if not decl:
            continue
        pointer = re.search(r'\(\s*\*\s*(\w+)\s*\)\s*\(', decl)
        if pointer:                       # a function pointer, PT_THREAD((*name)(...))
            out.append(pointer.group(1))
            continue
        decl = re.sub(r'\[[^\]]*\]', '', decl)
        decl = re.sub(r':\s*\d+$', '', decl).strip()
        word = re.search(r'(\w+)$', decl)
        if word:
            out.append(word.group(1))
    return out


def declared_structs(t, name):
    """The field list of each definition of structure `name` in the pinned headers."""
    found = []
    for path in t.files_with_word(name, '*.h'):
        for m in STRUCT.finditer(t.show(path)):
            if name in (m.group(1), m.group(3)):
                found.append(struct_fields(m.group(2)))
    return found


def declared_values(t, name):
    """The numbers the pinned headers give `name`: #define or enumerator."""
    found = set()
    for path in t.files_with_word(name, '*.h'):
        text = C_COMMENT.sub(' ', t.show(path))
        for m in re.finditer(r'(?:#[ \t]*define[ \t]+' + re.escape(name) + r'[ \t]+|\b'
                             + re.escape(name) + r'\s*=\s*)\(?(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\)?',
                             text):
            found.add(int(m.group(1), 0))
    return found


def params_fit(shown, declared):
    if declared and declared[-1] == '...':
        return len(shown) >= len(declared) - 1
    return len(shown) == len(declared)


def check_signatures(site):
    """What a page shows of the C interface equals the pinned headers: the
    parameter count of a call form in the first cell of a table row, the
    number beside a constant, and the fields of a structure in a <pre>."""
    t = site.tikuos()
    out, cache = [], {}
    for name, page in site.pages.items():
        for span in page.first_cells:
            m = SIGNATURE.match(' '.join(span.split()))
            if not m:
                continue
            fn, shown = m.group(1), split_params(m.group(2))
            if fn not in cache:
                cache[fn] = declared_params(t, fn)
            if not cache[fn]:
                out.append((name, f'{fn}() is declared in no header of the pinned tree'))
            elif not any(params_fit(shown, d) for d in cache[fn]):
                counts = ' or '.join(sorted({str(len(d)) for d in cache[fn]}))
                out.append((name, f'{fn}() has {len(shown)} parameter(s) on the page; '
                                  f'the header declares {counts}'))
        # A constant with a number in the next cell has that number at the pin.
        for first, cells in page.rows:
            first = (first or '').strip()
            if not CONSTANT.match(first) or len(cells) < 2 or not NUMBER.match(cells[1].strip()):
                continue
            values = declared_values(t, first)
            shown = int(cells[1].strip(), 0)
            if not values:
                out.append((name, f'{first} has a value on the page; the headers give it no number'))
            elif shown not in values:
                have = ' or '.join(sorted(hex(v) for v in values))
                out.append((name, f'{first} is {cells[1].strip()} on the page; the header says {have}'))
        # A structure shown in a <pre> has the fields its header gives it.
        for block in page.pre_blocks():
            for m in STRUCT.finditer(block):
                struct = m.group(3) or m.group(1)
                declared = declared_structs(t, struct) if struct else []
                if not declared:
                    continue              # the page's own example structure
                shown = struct_fields(m.group(2))
                best = min(declared, key=lambda d: len(set(d) ^ set(shown)))
                for field in shown:
                    if field not in best:
                        out.append((name, f'{struct} shows a field {field} that the header does not have'))
                for field in best:
                    if field not in shown:
                        out.append((name, f'{struct} lacks the header\'s field {field}'))
    return out


def check_prose(site):
    banned = banned_patterns(site.tikuos())
    out = []
    for name, page in site.pages.items():
        text = ' '.join(page.main_text(code=False).split())
        for pattern, reason in banned:
            for m in pattern.finditer(text):
                out.append((name, f'"{m.group(0)}": {reason}'))
    return sorted(set(out))


def fetch_status(url, timeout=25):
    """HTTP status of an anonymous GET, or a word for a failed connection."""
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (link check)'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:                     # DNS, TLS, timeout
        return type(e).__name__ + ': ' + str(getattr(e, 'reason', e))[:80]


def check_outside(site, status=fetch_status):
    urls = {}
    for name, page in site.pages.items():
        for key, value, tag, _ in page.links:
            if tag == 'a' and re.match(r'https?://', value):
                urls.setdefault(value.split('#')[0], []).append(name)
    out = []
    for url in sorted(urls):
        code = status(url)
        where = urls[url][0]
        if code in (401, 403, 429):
            print(f'  note: {url} refused the automated request ({code}); open it by hand')
        elif not isinstance(code, int) or code >= 400:
            out.append((where, f'{url} answers {code}'))
    return out


CHECKS = [('markup', check_markup), ('parts', check_parts),
          ('one-host', check_one_host), ('links', check_links),
          ('names', check_names), ('boards', check_boards),
          ('version', check_version), ('signatures', check_signatures),
          ('prose', check_prose)]
LEGACY_TOLERANT = {'names', 'version', 'signatures', 'prose'}


def main(argv):
    root = build.ROOT
    site_dir = os.path.join(root, '_site')
    if '--site' in argv:
        site_dir = os.path.abspath(argv[argv.index('--site') + 1])
    only = set(argv[argv.index('--only') + 1].split(',')) if '--only' in argv else None
    strict = '--strict' in argv
    checks = list(CHECKS)
    if '--outside' in argv:
        checks.append(('outside', check_outside))
    site = Site(root, site_dir)
    if not site.pages:
        print(f'check: no pages in {site_dir}: run tools/build.py first', file=sys.stderr)
        return 1
    failing = legacy = 0
    for name, fn in checks:
        if only and name not in only:
            continue
        try:
            findings = fn(site)
        except tree.TreeError as e:
            print(f'{name}: cannot run: {e}')
            failing += 1
            continue
        hard = [f for f in findings
                if strict or name not in LEGACY_TOLERANT or f[0] not in site.legacy]
        soft = [f for f in findings if f not in hard]
        for where, what in hard:
            print(f'{name}: {where}: {what}')
        failing += len(hard)
        legacy += len(soft)
        state = 'ok' if not hard else f'{len(hard)} finding(s)'
        extra = f', {len(soft)} on legacy pages' if soft else ''
        print(f'{name}: {state}{extra}')
    if site.legacy:
        print(f'legacy pages ({len(site.legacy)}): {" ".join(sorted(site.legacy))}')
    print(f'check: {failing} failing finding(s), {legacy} on legacy pages')
    return 1 if failing else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
