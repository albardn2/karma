#!/usr/bin/env python3
"""Checks the built site/ folder. CI runs it after the build; it exits 1 on any problem.
Covers: one <h1> per page, viewport tag, title and description present, every
<img> has alt and width/height, JSON-LD parses, and every internal link or
asset points at a file that exists. Run from website/: python3 src/check.py"""
import glob, json, os, re, sys

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'site')
files = {os.path.relpath(p, ROOT) for p in glob.glob(ROOT + '/**/*', recursive=True) if os.path.isfile(p)}
pages = sorted(f for f in files if f.endswith('.html'))
problems = []
for rel in pages:
    h = open(os.path.join(ROOT, rel), encoding='utf-8').read()
    def bad(msg): problems.append(f'{rel}: {msg}')
    if len(re.findall(r'<h1[\s>]', h)) != 1: bad('needs exactly one <h1>')
    if 'name="viewport"' not in h: bad('missing viewport meta tag')
    if not re.search(r'<title>[^<]+</title>', h): bad('missing <title>')
    if not re.search(r'<meta name="description" content="[^"]+"', h): bad('missing meta description')
    for tag in re.findall(r'<img\b[^>]*>', h):
        if 'alt=' not in tag: bad(f'img without alt: {tag[:70]}')
        if 'width=' not in tag or 'height=' not in tag: bad(f'img without width/height: {tag[:70]}')
    for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', h, re.S):
        try: json.loads(block)
        except ValueError as err: bad(f'JSON-LD does not parse: {err}')
    refs = re.findall(r'(?:href|src|poster)="(/[^"#?]*)', h)
    refs += [part.split()[0] for s in re.findall(r'srcset="([^"]*)"', h) for part in s.split(',')]
    for u in refs:
        u = u.split('?')[0]
        if not u.startswith('/'): continue
        f = u.lstrip('/')
        if f == '' or f.endswith('/'): f += 'index.html'
        if f not in files: bad(f'broken link {u}')
for need in ('sitemap.xml', 'robots.txt', 'llms.txt', '404.html'):
    if need not in files: problems.append(f'missing {need}')
print(f'checked {len(pages)} pages')
if problems:
    print('\n'.join(problems)); sys.exit(1)
print('all checks passed')
