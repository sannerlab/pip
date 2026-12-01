"""Import every module of a package that is not on a GUI path, and report what fails.

    cd <the site-packages or source root>
    python import_sweep.py ADFR AutoSite Volume Support

The parity harnesses walk one path each. This walks the rest: a module that does not parse,
or that uses an API the new interpreter removed, fails here and nowhere else.

Run it in BOTH environments and diff the two lists. The number alone means nothing -- these
trees carry Python 2 corpses that have failed since Python 3.0 (`from string import split`,
`print` statements, tabs mixed with spaces) and a port neither causes nor fixes them. What a
port must not do is add one. 2026-11-30, ADFR/AutoSite/Volume/Support: 65 imported, 26
failed, identical module for identical module on 3.7 and on 3.11.

Two details that cost a run each:
  * BaseException, not Exception. Importing a module with a CLI in it runs argparse, which
    raises SystemExit, and that is not an Exception.
  * Anything named *gui* is skipped and QT_QPA_PLATFORM=offscreen is worth setting anyway:
    importing a PySide2 module with no display aborts the *process*, so one GUI module ends
    the sweep with no output at all rather than one failure line.
"""
import importlib, os, sys, traceback, warnings
warnings.filterwarnings('ignore')
SKIP = ('/GUI/', '/VisionInterface/', '/PmvInterface/', '/tests/', '/Tests/', '/packaging/')
ok = bad = skipped = 0
fails = []
for root in sys.argv[1:]:
    pkg = os.path.basename(root)
    for d, dirs, fs in os.walk(root):
        dirs[:] = [x for x in dirs if x not in ('.git', '__pycache__', 'build', 'packaging')]
        for f in sorted(fs):
            if not f.endswith('.py'):
                continue
            p = os.path.join(d, f)
            if any(s in p + '/' for s in SKIP) or 'gui' in f.lower():
                skipped += 1
                continue
            rel = os.path.relpath(p, os.path.dirname(root))[:-3].replace(os.sep, '.')
            if rel.endswith('.__init__'):
                rel = rel[:-9]
            try:
                importlib.import_module(rel)
                ok += 1
            except BaseException as e:   # SystemExit too: some modules exit on import
                bad += 1
                fails.append((rel, '%s: %s' % (type(e).__name__, str(e)[:110])))
print('imported %d, failed %d, skipped %d (GUI/tests)' % (ok, bad, skipped))
for name, why in fails:
    print('  FAIL %-45s %s' % (name, why))
