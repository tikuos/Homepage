#!/usr/bin/env python3
"""Read the pinned TikuOS revision.

site.lock names a TikuOS commit; every fact the site states about the tree
is read from that commit's objects, never from a working tree, so local
edits in the checkout do not reach the site.  The checkout is found through
TIKUOS_ROOT, or is the directory that holds this repository.
"""
import json
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TreeError(Exception):
    pass


def lock():
    with open(os.path.join(ROOT, 'site.lock'), encoding='utf-8') as f:
        return json.load(f)


def tikuos_root():
    root = os.environ.get('TIKUOS_ROOT') or os.path.dirname(ROOT)
    if not os.path.exists(os.path.join(root, '.git')):
        raise TreeError(f'no TikuOS checkout at {root}: set TIKUOS_ROOT')
    return root


def _git(repo, *args, check=True):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True)
    if check and r.returncode != 0:
        raise TreeError(f'git {" ".join(args)} in {repo}: {r.stderr.strip()}')
    return r


class Tree:
    """One repository at one commit."""

    def __init__(self, repo, commit):
        self.repo, self.commit = repo, commit
        if _git(repo, 'cat-file', '-e', commit + '^{commit}', check=False).returncode != 0:
            raise TreeError(f'{repo} does not hold commit {commit}')

    def show(self, path):
        return _git(self.repo, 'show', f'{self.commit}:{path}').stdout

    def has_path(self, path):
        path = path.rstrip('/')
        return _git(self.repo, 'cat-file', '-e', f'{self.commit}:{path}',
                    check=False).returncode == 0

    def has_word(self, word, *pathspecs):
        """True when `word` stands as a whole word in a tracked file."""
        args = ['grep', '-q', '-w', '-F', '-e', word, self.commit]
        if pathspecs:
            args += ['--', *pathspecs]
        return _git(self.repo, *args, check=False).returncode == 0

    def files_with_word(self, word, *pathspecs):
        """Paths of the tracked files where `word` stands as a whole word."""
        args = ['grep', '-l', '-w', '-F', '-e', word, self.commit]
        if pathspecs:
            args += ['--', *pathspecs]
        prefix = self.commit + ':'
        out = _git(self.repo, *args, check=False).stdout
        return [line[len(prefix):] for line in out.split('\n') if line.startswith(prefix)]

    def gitlinks(self):
        """The submodules of this commit, as {path: commit}."""
        out = {}
        for line in _git(self.repo, 'ls-tree', self.commit).stdout.split('\n'):
            parts = line.split(None, 3)
            if len(parts) == 4 and parts[1] == 'commit':
                out[parts[3]] = parts[2]
        return out

    def top_dirs(self):
        out = _git(self.repo, 'ls-tree', '-d', '--name-only', self.commit).stdout
        return set(out.split())


def tikuos():
    return Tree(tikuos_root(), lock()['tikuos']['commit'])


def nested():
    """The nested repositories site.lock pins, as {name: Tree}."""
    out = {}
    for name, entry in lock().items():
        if name == 'tikuos':
            continue
        out[name] = Tree(os.path.join(tikuos_root(), name), entry['commit'])
    return out
