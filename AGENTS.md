# AGENTS.md

The source of tiku-os.org.  The published pages are built from this
repository; no page on the host is edited there.

## Layout

- `pages/`: one file per page.  A file starts with a comment that gives
  `title`, `description`, `menu` and, for a page with its own accent
  colour, `accent`; the rest is the content of the page's `<main>`.
- `templates/page.html`: the head, header, menu and footer of every page.
  `templates/menu.json`: the menu.
- `static/`: files copied as they are: the stylesheet, the headline font,
  the logo, pictures.
- `data/`: facts the pages show.  `tools/sync_facts.py` writes
  `facts.json`, `boards.json` and `releases.json`; `board_meta.json` holds
  each board's verified `MCU=` / `BOARD=` build target and capabilities;
  `release_notes.json` is written by hand, one entry per release.
- `site.lock`: the TikuOS release the site describes (tag and commit) and
  the tikukits commit.
- `legacy.txt`: pages whose text predates the pinned release.
- `tools/`: the builder (which also writes `sitemap.xml`), the checks and
  their tests.
- `_site/`: the built site (not tracked).

## Build and check

```bash
make build     # pages/ + templates/ + static/ + data/ -> _site/
make check     # build, then the checks
make strict    # the checks, with the legacy pages held to them as well
make test      # the checks' own tests
make facts     # read data/ again from the pinned TikuOS commit
make outside   # fetch every link that leaves the site
make serve     # _site/ on http://127.0.0.1:8000
make live      # compare _site/ with what tiku-os.org serves
```

The tools need Python 3 and git, and a TikuOS checkout that holds the
pinned commits: the directory above this one, or `TIKUOS_ROOT`.

## Rules

- The statement of what TikuOS is comes from the TikuOS README at the
  pinned commit, through `{{statement}}` and `{{statement_rest}}`.  A page
  does not restate it in other words.
- The current version, the board table, the counts and the release list
  come from `data/` through blocks (`{{version}}`, `{{boards_table}}`,
  `{{boards_count}}`, `{{releases}}`).  A page does not type them.
- A command, path, make variable or identifier on a page exists at the
  pinned commit; `make check` refuses one that does not.  The commands on
  `getting-started.html` are run on a fresh clone before the page changes.
- An API page matches the headers at the pinned commit.  `make check`
  compares the parameter count of each call in the first cell of a table
  row, the value of each constant and the field names of each structure
  listing.  Parameter names, types, return values and the description of
  a row are read against the header by hand.
- Prose follows TikuOS's `prose-style.md`; `make check` reads the banned
  words from the pinned tree.
- **Editorial voice:** write for human engineers, researchers and makers
  in concise, direct English. Prefer short single-concept headings and
  labels (`MCP`, `BASIC`, `NVM`, `Shell`, `Origins`). Lead with capability
  and user value rather than build flags or syscall checklists on overview
  pages. Avoid duplicate navigation bars, trailing cross-promotion links
  that repeat the sidebar, and overstated academic or marketing claims.
  Refer to "the platform" or "microwatt computers" rather than repeating
  "operating system" or "board", and avoid internal contributor jargon
  ("the tree", "the pin"). Keep one consistent third-person present tense
  across API reference tables ("Initializes...", "Returns...").
- A page loads no file from another host: no fonts, scripts or counters.
- A page rewritten for the pinned release leaves `legacy.txt`.
- A new check comes with a test seen failing on the fault it guards.

## At a TikuOS release

1. Set `site.lock` to the new tag and commit, then `make facts`.
2. Add the release's entry to `data/release_notes.json`.
3. `make check`, and correct what it reports.
4. Rewrite the sections the release changes.

## Publishing

Pushing to `main` runs `.github/workflows/pages.yml`, which builds `_site/`
with `tools/build.py` and deploys it to GitHub Pages for `tiku-os.org`
(`static/CNAME`). This repository holds no credentials. After a deploy,
`make live` compares `https://tiku-os.org` with `_site/`.

## Commits

Subject `Site: what changed`, at most 72 characters.  The commit rules are
TikuOS's: `hygiene/commit-style.md` in the TikuOS tree.
