#!/usr/bin/env python3
"""Each check of check.py on a planted fault and on the page without it.

usage: test_checks.py        (TIKUOS_ROOT names the TikuOS checkout)

A fixture is a copy of this repository's templates, static files, data and
site.lock with a few pages written for the test.  A check counts only
when it reports the fault and is silent on the same page without it.
"""
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build
import check

ROOT = build.ROOT


def menu_page_stems(menu_path):
    menu = json.loads(build.read(menu_path))
    stems = []
    for group in menu:
        for item in group['items']:
            for entry in [item, *item.get('children', [])]:
                href = entry['href']
                if href.endswith('.html') and not href.startswith(('http://', 'https://')):
                    stems.append(href[:-5])
    return stems


class Fixture:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix='site-test-')
        for d in ('templates', 'static', 'data'):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.root, d))
        shutil.copy(os.path.join(ROOT, 'site.lock'), self.root)
        os.makedirs(os.path.join(self.root, 'pages'))
        releases = self.data('releases.json')['releases']
        self.write_data('release_notes.json',
                        {r['version']: {'text': ['A paragraph.']} for r in releases})
        for name in menu_page_stems(os.path.join(self.root, 'templates', 'menu.json')):
            self.page(name, '<section><h2>Stub</h2><p>Text.</p></section>')
        self.page('support-platforms', '<section><h2>Boards</h2>\n{{boards_table}}\n</section>')
        self.page('releases', '<section><h2>Releases</h2>\n{{releases}}\n</section>')

    def data(self, name):
        return json.loads(build.read(os.path.join(self.root, 'data', name)))

    def write_data(self, name, obj):
        with open(os.path.join(self.root, 'data', name), 'w', encoding='utf-8') as f:
            json.dump(obj, f)

    def page(self, name, body, front='title: T\ndescription: D'):
        path = os.path.join(self.root, 'pages', name + '.html')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(f'<!--\n{front}\n-->\n{body}\n')

    def findings(self, fn, **kw):
        out = os.path.join(self.root, '_site')
        build.build(out, self.root)
        return [f'{where}: {what}' for where, what in fn(check.Site(self.root, out), **kw)]

    def close(self):
        shutil.rmtree(self.root)


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.addCleanup(self.fx.close)

    def body(self, text):
        self.fx.page('index', f'<section><h2>H</h2>{text}</section>')

    def assertClean(self, fn):
        found = self.fx.findings(fn)
        self.assertEqual(found, [], 'the page without the fault is reported')

    def assertFound(self, fn, needle):
        found = self.fx.findings(fn)
        self.assertTrue(any(needle in f for f in found),
                        f'{needle!r} not reported; findings: {found}')

    # ---- the fixture without a fault passes every check ----

    def test_fixture_passes_every_check(self):
        for name, fn in check.CHECKS:
            self.assertEqual(self.fx.findings(fn), [], name)

    # ---- names ----

    def test_names_identifier(self):
        self.body('<p><code>tiku_vfs_read()</code> and <code>TIKU_CLOCK_SECOND</code></p>')
        self.assertClean(check.check_names)
        self.body('<p><code>tiku_no_such_function()</code></p>')
        self.assertFound(check.check_names, 'tiku_no_such_function is not in the pinned tree')

    def test_names_identifier_in_adjacent_table_cells(self):
        self.body('<table><tr><td><code>TIKU_CLOCK_SECOND</code></td><td>Number</td></tr></table>')
        self.assertClean(check.check_names)

    def test_names_identifier_pattern(self):
        self.body('<p><code>tiku_vfs_*</code> and <code>tiku_kits_net_*</code></p>')
        self.assertClean(check.check_names)
        self.body('<p><code>tiku_nosuchprefix_*</code></p>')
        self.assertFound(check.check_names, 'tiku_nosuchprefix* is not in the pinned tree')

    def test_names_tree_path(self):
        self.body('<p><code>kernel/vfs/</code>, <code>arch/esp32p4/README.md</code>, '
                  '<code>/sys/boot/stage</code>, <code>tikukits/net/</code>, '
                  '<code>arch/&lt;family&gt;/</code></p>')
        self.assertClean(check.check_names)
        self.body('<p><code>kernel/shell/</code></p>')
        self.assertFound(check.check_names, 'kernel/shell/ is not a path of the pinned tree')
        self.body('<p><code>tikukits/nosuchkit/</code></p>')
        self.assertFound(check.check_names, 'tikukits/nosuchkit/ is not a path')

    def test_names_path_in_a_submodule(self):
        self.body('<p><code>python3 drivers/wifi/esp/s31/fetch.py</code></p>')
        self.assertClean(check.check_names)
        self.body('<p><code>drivers/wifi/nosuchdriver/</code></p>')
        self.assertFound(check.check_names, 'drivers/wifi/nosuchdriver/ is not a path')

    def test_names_make_variable_and_mcu(self):
        self.body('<pre><code>make MCU=nrf54l15 TIKU_SHELL_ENABLE=1\nmake MCU=&lt;mcu&gt;</code></pre>')
        self.assertClean(check.check_names)
        self.body('<pre><code>make MCU=msp430fr5969</code></pre>')
        self.assertFound(check.check_names, 'MCU=msp430fr5969 is not an MCU')
        self.body('<pre><code>make MCU=nrf54l15 TIKU_NO_SUCH_FLAG=1</code></pre>')
        self.assertFound(check.check_names, 'TIKU_NO_SUCH_FLAG= is not a make variable')

    def test_names_make_variable_after_another_code_span(self):
        self.body('<table><tr><td><code>TIKU_EVENT_IPC</code></td><td>in a build with '
                  '<code>TIKU_IPC_ENABLE=1</code></td></tr></table>')
        self.assertClean(check.check_names)
        self.body('<p><code>TIKU_EVENT_IPC</code>, <code>TIKU_NO_SUCH_FLAG=1</code></p>')
        self.assertFound(check.check_names, 'TIKU_NO_SUCH_FLAG= is not a make variable')

    def test_names_shell_command(self):
        self.body('<pre><code>tikuOS:/&gt; ls /sys\ntikuOS&gt; read /sys/cpu/freq\n'
                  'tikuOS:/&gt; alias blink "toggle /dev/led0"\ntikuOS:/&gt; blink\n'
                  'ok&gt; 10 PRINT 1</code></pre>')
        self.assertClean(check.check_names)
        self.body('<pre><code>tikuOS:/&gt; frobnicate /sys</code></pre>')
        self.assertFound(check.check_names, '"frobnicate" is not in the pinned shell command table')

    # ---- boards ----

    def test_boards_data_differs(self):
        data = self.fx.data('boards.json')
        gone = data['groups'][0]['families'][1]['boards'].pop()
        self.fx.write_data('boards.json', data)
        self.assertFound(check.check_boards, 'data/boards.json: differs from the pinned revision')
        self.assertTrue(gone['name'])

    def test_boards_page_without_table(self):
        self.fx.page('support-platforms', '<section><h2>Boards</h2><p>FR5994 LaunchPad</p></section>')
        self.assertFound(check.check_boards, 'the page does not show nRF54L15 DK')

    def test_boards_facts_differ(self):
        facts = self.fx.data('facts.json')
        facts['tagline'] = 'Another line.'
        self.fx.write_data('facts.json', facts)
        self.assertFound(check.check_boards, 'data/facts.json: differs from the pinned revision')

    def test_boards_meta_faults(self):
        meta = self.fx.data('board_meta.json')
        meta.pop('nRF54L15 DK')
        self.fx.write_data('board_meta.json', meta)
        self.assertFound(check.check_boards, 'missing build metadata for nRF54L15 DK')
        meta['nRF54L15 DK'] = {'mcu': 'msp430fr5969', 'caps': 'bad'}
        self.fx.write_data('board_meta.json', meta)
        self.assertFound(check.check_boards, 'mcu=msp430fr5969 is not a built MCU')

    # ---- version ----

    def test_version_on_a_page(self):
        version = self.fx.data('facts.json')['version']
        self.body(f'<p>TikuOS {version} and v{version}, at 192.168.0.05 and 10.0.02.1.</p>')
        self.assertClean(check.check_version)
        self.body('<p>TikuOS 0.05 runs here.</p>')
        self.assertFound(check.check_version, 'names version 0.05')

    def test_signatures_parameter_count(self):
        row = '<table><tr><td><code>{}</code></td><td>Text.</td></tr></table>'
        self.body(row.format('tiku_timer_set_event(t, ticks)'))
        self.assertClean(check.check_signatures)
        self.body(row.format('tiku_timer_set_event(t)'))
        self.assertFound(check.check_signatures,
                         'tiku_timer_set_event() has 1 parameter(s) on the page; the header declares 2')
        self.body(row.format('tiku_timer_init()'))
        self.assertClean(check.check_signatures)
        self.body(row.format('tiku_timer_init(t)'))
        self.assertFound(check.check_signatures, 'tiku_timer_init() has 1 parameter(s)')

    def test_signatures_macro_and_unknown(self):
        row = '<table><tr><td><code>{}</code></td><td>Text.</td></tr></table>'
        self.body(row.format('TIKU_PROCESS_WAIT_EVENT_UNTIL(cond)'))
        self.assertClean(check.check_signatures)
        self.body(row.format('TIKU_PROCESS_WAIT_EVENT_UNTIL(cond, other)'))
        self.assertFound(check.check_signatures, 'TIKU_PROCESS_WAIT_EVENT_UNTIL() has 2 parameter(s)')
        self.body(row.format('tiku_no_such_call(a)'))
        self.assertFound(check.check_signatures, 'tiku_no_such_call() is declared in no header')

    def test_signatures_only_the_first_cell(self):
        # A call form in prose or in a later cell is a mention, not a signature.
        self.body('<p>Call <code>tiku_timer_set_event()</code> first.</p>'
                  '<table><tr><td>Text</td><td><code>tiku_timer_set_event()</code></td></tr></table>')
        self.assertClean(check.check_signatures)

    def test_signatures_constant_value(self):
        row = '<table><tr><td><code>TIKU_EVENT_INIT</code></td><td>{}</td><td>Text.</td></tr></table>'
        self.body(row.format('0x01'))
        self.assertClean(check.check_signatures)
        self.body(row.format('1'))
        self.assertClean(check.check_signatures)
        self.body(row.format('0x02'))
        self.assertFound(check.check_signatures, 'TIKU_EVENT_INIT is 0x02 on the page; the header says 0x1')
        self.body('<table><tr><td><code>TIKU_PROCESS_BEGIN</code></td><td>7</td></tr></table>')
        self.assertFound(check.check_signatures, 'the headers give it no number')

    def test_signatures_structure_fields(self):
        struct = ('<pre><code>struct tiku_timer {{\n'
                  '    struct tiku_timer *next;   /* internal */\n'
                  '    tiku_clock_time_t start;\n'
                  '    tiku_clock_time_t interval;\n'
                  '    uint8_t mode;\n'
                  '    uint8_t active;\n'
                  '    struct tiku_process *p;\n'
                  '    tiku_timer_callback_t func;\n'
                  '{}'
                  '}};</code></pre>')
        self.body(struct.format('    void *ptr;\n'))
        self.assertClean(check.check_signatures)
        self.body(struct.format(''))
        self.assertFound(check.check_signatures, "tiku_timer lacks the header's field ptr")
        self.body(struct.format('    void *ptr;\n    int extra;\n'))
        self.assertFound(check.check_signatures, 'tiku_timer shows a field extra that the header does not have')
        # A structure of the page's own is not compared.
        self.body('<pre><code>struct my_state { int counter; };</code></pre>')
        self.assertClean(check.check_signatures)

    def test_signatures_helpers(self):
        self.assertEqual(check.split_params('void'), [])
        self.assertEqual(check.split_params(''), [])
        self.assertEqual(check.split_params('int a, void (*f)(int, int), char *c'),
                         ['int a', 'void (*f)(int, int)', 'char *c'])
        self.assertTrue(check.params_fit(['a', 'b'], ['const char *fmt', '...']))
        self.assertFalse(check.params_fit([], ['const char *fmt', '...']))
        self.assertFalse(check.params_fit(['a'], ['int a', 'int b']))
        self.assertEqual(check.struct_fields('int a;\n#if X\n  int b[4];\n#endif\n'
                                             'PT_THREAD((*thread)(struct pt *));\n unsigned c : 3;'),
                         ['a', 'b', 'thread', 'c'])
        # A conditional field at the end leaves no field named after #endif.
        self.assertEqual(check.struct_fields('int a;\n#if X\n    int b;\n#endif\n'), ['a', 'b'])

    def test_version_of_an_earlier_release(self):
        self.body('<p>It left with <a href="releases.html#v0.05">release 0.05</a>.</p>')
        self.assertClean(check.check_version)
        self.assertClean(check.check_links)
        self.body('<p>It left with <a href="releases.html#v0.04">release 0.05</a>.</p>')
        self.assertFound(check.check_version, 'names version 0.05')
        self.body('<p>It left with <a href="architecture.html">release 0.05</a>.</p>')
        self.assertFound(check.check_version, 'names version 0.05')

    def test_version_release_list_behind(self):
        data = self.fx.data('releases.json')
        data['releases'].pop(0)
        self.fx.write_data('releases.json', data)
        self.assertFound(check.check_version, 'the latest release is')

    def test_version_release_without_paragraph(self):
        notes = self.fx.data('release_notes.json')
        notes.pop(self.fx.data('releases.json')['releases'][-1]['version'])
        self.fx.write_data('release_notes.json', notes)
        self.fx.page('releases', '<section><h2>Releases</h2></section>')
        self.assertFound(check.check_version, 'no paragraph for release')

    # ---- links ----

    def test_links_inside(self):
        self.body('<p id="here"><a href="architecture.html">q</a> <a href="#here">h</a> '
                  '<img src="logo.jpeg" alt="logo"> <a href="mailto:a@example.org">m</a></p>')
        self.assertClean(check.check_links)
        self.body('<p><a href="documentation.html">d</a></p>')
        self.assertFound(check.check_links, 'documentation.html names no built file')
        self.body('<p><a href="architecture.html#nowhere">d</a></p>')
        self.assertFound(check.check_links, 'no element with id "nowhere"')
        self.body('<p><img src="images/none.png" alt="x"></p>')
        self.assertFound(check.check_links, 'images/none.png names no built file')

    def test_links_outside(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == '/ok' else 404)
                self.end_headers()

            def log_message(self, *a):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}'
        local_only = lambda u: check.fetch_status(u) if u.startswith('http://127.0.0.1:') else 200
        self.body(f'<p><a href="{base}/ok">ok</a></p>')
        self.assertEqual(self.fx.findings(check.check_outside, status=local_only), [])
        self.body(f'<p><a href="{base}/missing">gone</a></p>')
        found = self.fx.findings(check.check_outside, status=local_only)
        self.assertTrue(any('/missing answers 404' in f for f in found), found)
        self.body('<p><a href="http://127.0.0.1:9/refused">gone</a></p>')
        found = self.fx.findings(check.check_outside, status=local_only)
        self.assertTrue(any('/refused answers' in f for f in found), found)

    # ---- prose ----

    def test_prose(self):
        self.body('<p>The scheduler runs one event at a time.</p>'
                  '<pre><code>simply typed</code></pre><p><code>quick</code> is a name.</p>')
        self.assertClean(check.check_prose)
        self.body('<p>You simply type the command.</p>')
        self.assertFound(check.check_prose, '"simply"')
        self.body('<table><tr><td>A robust kernel.</td></tr></table>')
        self.assertFound(check.check_prose, '"robust"')

    def test_prose_in_release_paragraph(self):
        notes = self.fx.data('release_notes.json')
        first = self.fx.data('releases.json')['releases'][0]['version']
        notes[first] = {'text': ['An elegant release.']}
        self.fx.write_data('release_notes.json', notes)
        self.assertFound(check.check_prose, '"elegant"')

    # ---- one host ----

    def test_one_host_picture(self):
        self.body('<p><a href="https://example.org/">a link is allowed</a></p>')
        self.assertClean(check.check_one_host)
        self.body('<p><img src="https://example.org/x.png" alt="x"></p>')
        self.assertFound(check.check_one_host, 'loads https://example.org/x.png from another host')
        self.body('<p><iframe src="//example.org/f"></iframe></p>')
        self.assertFound(check.check_one_host, 'from another host')
        self.body('<p style="background: url(https://example.org/b.png)">x</p>')
        self.assertFound(check.check_one_host, 'a style in the page loads from another host')

    def test_one_host_stylesheet(self):
        css = os.path.join(self.fx.root, 'static', 'site.css')
        text = build.read(css)
        with open(css, 'w', encoding='utf-8') as f:
            f.write("@import url('https://fonts.googleapis.com/css2?family=X');\n" + text)
        self.assertFound(check.check_one_host, 'the stylesheet imports another stylesheet')
        with open(css, 'w', encoding='utf-8') as f:
            f.write(text + '\n.x { background: url(https://example.org/b.png); }\n')
        self.assertFound(check.check_one_host, 'the stylesheet loads from another host')

    def test_one_host_template(self):
        tpl = os.path.join(self.fx.root, 'templates', 'page.html')
        text = build.read(tpl)
        # Canonical link to tiku-os.org itself is allowed; another host is refused.
        self.assertClean(check.check_one_host)
        with open(tpl, 'w', encoding='utf-8') as f:
            f.write(text.replace(
                '</head>', '  <link rel="canonical" href="https://other.example/x.html">\n</head>'))
        self.assertFound(check.check_one_host, 'other.example')
        with open(tpl, 'w', encoding='utf-8') as f:
            f.write(text.replace(
                '</head>', '  <link href="https://fonts.googleapis.com/css2?family=X" '
                'rel="stylesheet">\n</head>'))
        self.assertFound(check.check_one_host, 'fonts.googleapis.com')

    # ---- markup ----

    def test_markup(self):
        self.assertClean(check.check_markup)
        self.fx.page('index', '<section><h2>H</h2><p>Text.</p>')
        self.assertFound(check.check_markup, '<section> is not closed')
        self.body('<p>Text.</p></div>')
        self.assertFound(check.check_markup, 'index.html: ')
        self.body('<p><img src="logo.jpeg"></p>')
        self.assertFound(check.check_markup, 'without alt text')
        self.body('<p id="a">1</p><p id="a">2</p>')
        self.assertFound(check.check_markup, 'id "a" is used twice')
        self.body('<h1>Second</h1>')
        self.assertFound(check.check_markup, '2 <h1> elements')

    def test_markup_stray_close(self):
        self.body('<p>Text.</p></table>')
        self.assertFound(check.check_markup, '</table> closes nothing')

    def test_markup_page_ends_open(self):
        tpl = os.path.join(self.fx.root, 'templates', 'page.html')
        text = build.read(tpl)
        with open(tpl, 'w', encoding='utf-8') as f:
            f.write(text.replace('</body>\n</html>', ''))
        self.assertFound(check.check_markup, '<body> is never closed')
        with open(tpl, 'w', encoding='utf-8') as f:
            f.write(text.rstrip('\n') + '\n</div>\n')
        self.assertFound(check.check_markup, '</div> closes nothing')

    def test_markup_description(self):
        tpl = os.path.join(self.fx.root, 'templates', 'page.html')
        text = build.read(tpl).replace('<meta name="description" content="{{description}}">', '')
        with open(tpl, 'w', encoding='utf-8') as f:
            f.write(text)
        self.assertFound(check.check_markup, 'no description')

    # ---- parts ----

    def test_parts(self):
        self.assertClean(check.check_parts)
        self.body('<nav><a href="index.html">Home</a></nav>')
        self.assertFound(check.check_parts, 'carries its own <nav>')
        self.body('<style>p { color: red; }</style>')
        self.assertFound(check.check_parts, 'carries its own <style>')
        self.body('<script>var a;</script>')
        self.assertFound(check.check_parts, 'carries its own <script>')

    # ---- build ----

    def test_build_refuses(self):
        self.body('<p>{{no_such_block}}</p>')
        with self.assertRaises(build.BuildError):
            self.fx.findings(check.check_markup)
        self.fx.page('index', '<p>x</p>', front='title: T')
        with self.assertRaises(build.BuildError):
            self.fx.findings(check.check_markup)
        self.fx.page('index', '<p>x</p>', front='title: T\ndescription: D\nmenu: nowhere')
        with self.assertRaises(build.BuildError):
            self.fx.findings(check.check_markup)

    def test_build_same_bytes_twice(self):
        a = os.path.join(self.fx.root, 'a')
        b = os.path.join(self.fx.root, 'b')
        build.build(a, self.fx.root)
        build.build(b, self.fx.root)
        for name in sorted(os.listdir(a)):
            if name.endswith('.html'):
                self.assertEqual(build.read(os.path.join(a, name)),
                                 build.read(os.path.join(b, name)))

    def test_build_sitemap(self):
        self.fx.page('404', '<section><h2>404</h2></section>')
        out = os.path.join(self.fx.root, '_site')
        build.build(out, self.fx.root)
        sm = build.read(os.path.join(out, 'sitemap.xml'))
        self.assertIn('<loc>https://tiku-os.org/</loc>', sm)
        self.assertIn('<loc>https://tiku-os.org/guide/</loc>', sm)
        self.assertNotIn('404.html', sm)

    def test_menu_marks_the_page(self):
        self.fx.page('api-vfs', '<section><h2>V</h2></section>',
                     front='title: V\ndescription: D\nmenu: api-vfs')
        out = os.path.join(self.fx.root, '_site')
        build.build(out, self.fx.root)
        page = build.read(os.path.join(out, 'api-vfs.html'))
        self.assertEqual(page.count('aria-current="page"'), 1)
        self.assertIn('<a href="api-vfs.html" class="active" aria-current="page">', page)
        self.assertIn('api-memory.html', page)
        home = build.read(os.path.join(out, 'architecture.html'))
        self.assertNotIn('api-memory.html', home)


if __name__ == '__main__':
    unittest.main(verbosity=1)
