#!/usr/bin/env python3
"""Fail if the repository contains API keys, private keys, or forbidden runtime files.

By default scans every file that would be committed: tracked files plus untracked
files that are not ignored by .gitignore (git ls-files -co --exclude-standard).
Outside a git work tree it walks the directory while skipping the same runtime
folders.  Run it before every push (CI runs it too):

    python scripts/check_secrets.py
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# (name, compiled regex)
PATTERNS = [
    ('Groq API key', re.compile(r'gsk_[A-Za-z0-9]{20,}')),
    ('OpenAI API key', re.compile(r'sk-(?:proj-)?[A-Za-z0-9_-]{24,}')),
    ('xAI API key', re.compile(r'xai-[A-Za-z0-9]{20,}')),
    ('Anthropic API key', re.compile(r'sk-ant-[A-Za-z0-9_-]{20,}')),
    ('Google API key', re.compile(r'AIza[0-9A-Za-z_\-]{35}')),
    ('GitHub token', re.compile(r'(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}')),
    ('GitHub fine-grained token', re.compile(r'github_pat_[A-Za-z0-9_]{30,}')),
    ('Hugging Face token', re.compile(r'hf_[A-Za-z0-9]{30,}')),
    ('private key block', re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----')),
]

FORBIDDEN_ANYWHERE = {
    'api_key.txt',
    'ключ_api.txt',
}
SKIP_DIRS = {'.git', '.venv', 'venv', 'env', 'models', 'logs', 'unsent_recordings',
             'dist', 'build', '_build', '__pycache__', '.pytest_cache', '.mypy_cache',
             'node_modules'}
MAX_BYTES = 3 * 1024 * 1024


def _git_files() -> list[str] | None:
    try:
        top = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--show-toplevel'],
                             capture_output=True, text=True, timeout=15)
        if top.returncode != 0:
            return None
        out = subprocess.run(
            ['git', '-C', ROOT, 'ls-files', '-z', '-co', '--exclude-standard'],
            capture_output=True, timeout=30)
        if out.returncode != 0:
            return None
        files = [os.path.normpath(p) for p in out.stdout.decode('utf-8', 'replace').split('\0') if p]
        return [p for p in files if os.path.isfile(os.path.join(ROOT, p))]
    except Exception:
        return None


def _walk_files() -> list[str]:
    files = []
    for base, dirs, names in os.walk(ROOT):
        rel_base = os.path.relpath(base, ROOT)
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.venv')]
        for name in names:
            rel = os.path.normpath(os.path.join(rel_base, name))
            if rel.split(os.sep)[0] in SKIP_DIRS:
                continue
            # Without git there is no ignore list: skip the same local runtime
            # files .gitignore excludes (API_KEY.txt, src/config.yaml, .env*).
            if is_forbidden_runtime(rel) or name == '.env' or name.startswith('.env.'):
                continue
            if name in ('history.jsonl', 'history.jsonl.tmp'):
                continue
            files.append(rel)
    return files


def is_forbidden_runtime(path: str) -> bool:
    norm = path.replace('\\', '/').lower()
    base = os.path.basename(norm)
    if base in FORBIDDEN_ANYWHERE:
        return True
    if norm == 'src/config.yaml':
        return True
    return False


def scan(files: list[str]) -> tuple[list[str], list[str]]:
    findings, forbidden = [], []
    for rel in sorted(files):
        if is_forbidden_runtime(rel):
            forbidden.append(rel)
            continue
        full = os.path.join(ROOT, rel)
        try:
            if os.path.getsize(full) > MAX_BYTES:
                continue
            with open(full, 'rb') as f:
                data = f.read()
            if b'\x00' in data[:4096]:
                continue
            text = data.decode('utf-8', 'replace')
        except Exception:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for label, rx in PATTERNS:
                if rx.search(line):
                    findings.append(f'{rel}:{lineno}: possible {label}')
    return findings, forbidden


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--all', action='store_true',
                        help='walk the directory instead of asking git for non-ignored files')
    args = parser.parse_args(argv)
    files = None if args.all else _git_files()
    if files is None:
        files = _walk_files()
    findings, forbidden = scan(files)
    if forbidden:
        print('Forbidden runtime/secret files are present in the repository set:')
        for f in forbidden:
            print(f'  {f}')
    if findings:
        print('Possible secrets found:')
        for f in findings:
            print(f'  {f}')
    if findings or forbidden:
        print('\nRemove the secrets/files above, rotate any exposed key, and re-run.')
        return 1
    print(f'Secret scan clean ({len(files)} files checked).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
