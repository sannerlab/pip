"""Which suite modules a CLI entry point can actually reach, and what porting they need.

    python reach.py <site-packages> <entry.py> [entry.py ...]

Walks imports from the entry scripts through the lab's own packages, following module-level
and function-body imports alike (a function-body import is on the path as soon as anything
calls it, and nothing here is dead enough to assume otherwise), and stopping at third-party
names. Then counts, inside that reachable set only, the Python-2 and removed-API uses that a
3.11 port has to fix.

Why not just count the whole tree: MolKit has 1052 uses of the removed `string` module
functions across 118 files, and the question that decides a schedule is how many of them are
in modules `adcp`, `adfr`, `agfr`, `prepare_ligand` or `prepare_receptor` can reach -- not how
many exist. A package is not the unit that has to work; an entry point is.
"""
import ast
import os
import re
import sys

SITE = os.path.abspath(sys.argv[1])
LAB = {'ADFR', 'ADCP', 'AutoSite', 'AutoDockTools', 'MolKit', 'MolKit2', 'Support', 'PyBabel',
       'mglutil', 'ADFRcc', 'bhtree', 'mslib', 'prody', 'Volume', 'DejaVu2', 'PmvApp',
       'AppFramework', 'UTpackages', 'geomutils', 'opengltk', 'mglkey'}
GUI = {'GUI', 'Qt', 'gui', 'PmvInterface'}
PATS = {
    'string module (py2)': r'\bstring\.(join|split|strip|replace|find|lower|upper|atoi|atof|letters|lowercase|uppercase|maketrans)\(',
    'time.clock': r'\btime\.clock\(',
    'np scalar aliases': r'\b(np|numpy|Numeric|N)\.(float|int|bool|object|str|complex|long|unicode)\b(?!\w|_)',
    'np 2.0 removals': r'\b(np|numpy|N)\.(alltrue|sometrue|product|round_|Inf|NaN|float_|cast|asfarray|mat|msort|trapz|in1d|row_stack)\b',
    'ndarray.tostring': r'\.tostring\(\)',
    'imp / distutils': r'^\s*(import imp\b|from imp import|import distutils|from distutils)',
    'collections ABC': r'\bcollections\.(Mapping|MutableMapping|Sequence|Iterable|Callable)\b',
}


def path_of(mod):
    """`A.B.C` -> the file that defines it, inside site-packages, or None."""
    base = os.path.join(SITE, *mod.split('.'))
    for cand in (base + '.py', os.path.join(base, '__init__.py')):
        if os.path.isfile(cand):
            return cand
    return None


def imports(path, pkg):
    out = set()
    try:
        tree = ast.parse(open(path, encoding='utf-8', errors='replace').read())
    except SyntaxError:
        return out, True                       # unparseable: it is reached and it is broken
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.add(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:                     # relative: resolve against the package
                out.add('%s.%s' % (pkg, node.module) if node.module else pkg)
            elif node.module:
                out.add(node.module)
                for a in node.names:
                    out.add('%s.%s' % (node.module, a.name))
    return out, False


def walk(entries):
    seen, broken, queue = set(), set(), list(entries)
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        rel = os.path.relpath(path, SITE)
        pkg = rel.split(os.sep)[0]
        mods, bad = imports(path, os.path.dirname(rel).replace(os.sep, '.'))
        if bad:
            broken.add(path)
        for m in mods:
            if m.split('.')[0] not in LAB:
                continue
            p = path_of(m)
            if p and p not in seen:
                queue.append(p)
    return seen, broken


entries = [os.path.abspath(a) for a in sys.argv[2:]]
reached, broken = walk(entries)
lab = sorted(p for p in reached if os.path.relpath(p, SITE).split(os.sep)[0] in LAB)
by_pkg = {}
for p in lab:
    by_pkg.setdefault(os.path.relpath(p, SITE).split(os.sep)[0], []).append(p)

print('reachable lab modules: %d in %d packages' % (len(lab), len(by_pkg)))
print('%-16s %6s %7s %9s  %s' % ('package', 'files', 'noparse', 'KB', 'work'))
for pkg in sorted(by_pkg):
    files = by_pkg[pkg]
    hits = {}
    for p in files:
        for i, line in enumerate(open(p, encoding='utf-8', errors='replace'), 1):
            if line.lstrip().startswith('#'):
                continue
            for k, pat in PATS.items():
                if re.search(pat, line):
                    hits[k] = hits.get(k, 0) + 1
    work = ', '.join('%s %d' % (k, v) for k, v in sorted(hits.items(), key=lambda kv: -kv[1]))
    print('%-16s %6d %7d %9.0f  %s' % (
        pkg, len(files), sum(1 for p in files if p in broken),
        sum(os.path.getsize(p) for p in files) / 1024, work or '-'))
gui = [p for p in lab if any(x in GUI for x in os.path.relpath(p, SITE).split(os.sep))]
print('\nof those, on a GUI path: %d' % len(gui))
for p in sorted(broken):
    print('UNPARSEABLE and reachable: %s' % os.path.relpath(p, SITE))
