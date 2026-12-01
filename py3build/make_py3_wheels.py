"""Build the py3 (CPython 3.10+) wheels of the Sanner lab packages from the trees built in work/.

    python make_py3_wheels.py OUTDIR [package ...]

For each package: the built package tree (Python files, compiled extensions, data, licence files;
no C/SWIG sources or build files) is laid out in src/<pkg> next to the repository's own packaging
files, with the new version and dependencies; `python -m build --wheel` makes a pure-tagged wheel,
which is retagged for this interpreter (cpXY-cpXY-linux_x86_64) and given its manylinux tag by
auditwheel. The py37 wheels (py3-none-any, holding cpython-37m extensions) are never touched.

Run it, with the interpreter of the build env (its bin/ on PATH, for patchelf and strip), in the
folder where build_exts.sh ran, which also holds clones of MolKit2 and mglutil (branch main), or set
PY3BUILD_ROOT to that folder.
"""
import fnmatch
import glob
import os
import re
import shutil
import subprocess
import sys
import sysconfig

HERE = os.path.abspath(os.environ.get('PY3BUILD_ROOT', os.getcwd()))
W = os.path.join(HERE, 'work', 'cp%d%d' % sys.version_info[:2])
PYTAG = 'cp%d%d' % sys.version_info[:2]
SOABI = sysconfig.get_config_var('EXT_SUFFIX')          # .cpython-312-x86_64-linux-gnu.so

NUMPY = 'numpy>=1.19'

# Every lab distribution is named `sanlab_<name>` on the index; the import name is unchanged, so
# sanlab_molkit2 still imports MolKit2. The prefix exists because `prody`, `mslib`, `support`,
# `volume` and `gle` are also unrelated projects on PyPI: that collision is why every documented
# install had to pass --index-url (which *replaces* PyPI) together with --no-deps, and --no-deps
# is why these wheels' dependencies have never been resolvable. Distinct names let the lab index
# be an --extra-index-url and let pip resolve the graph.
PREFIX = 'sanlab_'

PACKAGES = {
    # name: (repo, package dir name, built tree, version, dependencies, licence files at the repo root)
    # `name` is the key used here and in work/; the distribution is PREFIX + name.
    'bhtree': ('bhtreeDIST', 'bhtree', 'bhtree/bhtree', '0.0.2', [NUMPY],
               ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # 0.0.6: setBonds' bond order is defined now (kind='stable'). It CHANGES ANSWERS against
    # 0.0.5 -- different torsion trees in ADFR -- which is why it is a version and not a
    # rebuild. See the commit in prodyDIST and ADMiral's docs/distribution.md.
    'prody': ('prodyDIST', 'prody', 'prody/prody', '0.0.6', [NUMPY, 'biopython', 'scipy'],
              ['LICENSE.md', 'ProDy-1.5.1-LICENSE.rst', 'Python-License.txt', 'THIRD_PARTY_NOTICES.md']),
    'mslib': ('mslibDIST', 'mslib', 'mslib/mslib', '0.0.2', [NUMPY],
              ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    'utpackages': ('UTpackagesDIST', 'UTpackages', 'utpkg/UTpackages', '0.0.2', [NUMPY],
                   ['GPL-2.0.txt', 'LICENSE.md', 'THIRD_PARTY_NOTICES.md', 'UTpackages_license.txt']),
    'mglutil': ('mglutil', 'mglutil', 'mglutil', '0.0.5', [NUMPY],
                ['LGPL-2.1.txt', 'LICENSE.md', 'MPL-1.1.txt', 'Python-License.txt', 'THIRD_PARTY_NOTICES.md']),
    # Open Babel 3 is not a dependency: pip users install openbabel-wheel, conda users openbabel.
    # The `openbabel` extra that makes the pip path one command is declared in the repository's
    # own pyproject.toml, which this script does not rewrite.
    # ADFRcc ships its force field (Data/AD42PARAM.DAT, 16 kB) but NOT Tests/, which is 28 MB
    # of docking fixtures -- 13x the extension itself. The parity harness reads them from a
    # checkout through ADFRCC_TEST_DATA instead. Built with GCC 10, so manylinux_2_24; see
    # PLAT below and the repository's packaging/BUILD.md.
    'adfrcc': ('ADFRcc-py3', 'ADFRcc', 'adfrcc/ADFRcc', '0.0.2', [NUMPY],
               ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # 0.0.8 only moves the prody pin. prody 0.0.6 changes the stored bond order, which
    # changes torsion trees downstream, so an exact pin left at 0.0.5 would quietly keep
    # every molkit2 install on the version with the undefined order.
    'molkit2': ('MolKit2', 'MolKit2', 'MolKit2', '0.0.8',
                [NUMPY, 'biopython', 'mmtf-python',
                 'sanlab_prody==0.0.6', 'sanlab_bhtree>=0.0.2', 'sanlab_mglutil>=0.0.5'],
                ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # NOT PUBLISHED YET -- held deliberately, and `HOLD` below stops a bare run shipping it.
    #
    # The blocker is the binaries, not their size. `agfr` finds autogrid4 through
    # $ADS_ROOT/bin and `MolKit2.protonate` finds reduce the same way; when they are not
    # there, runAGFR.py's `except Exception: print(e)` swallows a bare assert whose message
    # is the empty string, so agfr exits 0 having written nothing. A wheel that installs and
    # then silently does nothing is worse than no wheel. Publish adfr when sanlab_autogrid4
    # and sanlab_reduce exist, and add them to the dependencies below.
    #
    # Two different things get confused here, so to be explicit: reduce's 39 MB
    # reduce_wwPDB_het_dict.txt is DATA THE SOFTWARE USES and ships -- with sanlab_reduce,
    # which is where it belongs, and refreshed from upstream. ADFR/tests/Data is TEST data
    # and does not ship; see SKIP_PER_PACKAGE. The py37 adfr wheel carries both, which is
    # why it is 63 MB, and only one of the two is worth dropping.
    # The Python 3 line of ADFR lives on the repository's `py3` branch, NOT on main, and
    # that is permanent rather than untidy: py3 reads and writes AutoGrid maps through
    # volcore, which requires-python >=3.10 and so cannot be installed into the 3.7 suite.
    # main stays the source of the py37 `adfr` wheels. Check out py3 before building.
    'adfr': ('ADFR', 'ADFR', 'ADFR', '0.0.25',
             [NUMPY, 'biopython', 'sanlab_adfrcc>=0.0.2', 'sanlab_molkit2>=0.0.8',
              'sanlab_autosite>=0.0.5', 'sanlab_volcore>=0.0.1', 'sanlab_support>=0.0.3',
              'sanlab_mglutil>=0.0.5', 'sanlab_mslib>=0.0.2', 'sanlab_bhtree>=0.0.2'],
             ['GPL-2.0.txt', 'LICENSE.md', 'NLopt-2.5.0-LICENSE.txt',
              'THIRD_PARTY_NOTICES.md']),
    'autosite': ('AutoSite', 'AutoSite', 'AutoSite', '0.0.5',
                 [NUMPY, 'sanlab_adfrcc>=0.0.2', 'sanlab_molkit2>=0.0.8',
                  'sanlab_bhtree>=0.0.2', 'sanlab_prody>=0.0.6'],
                 ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    'support': ('Support', 'Support', 'Support', '0.0.3', [],
                ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # New. Replaces Volume, which is retired; see volcore/packaging/BUILD.md.
    'volcore': ('volcore', 'volcore', 'volcore', '0.0.1', [NUMPY], ['LICENSE.md']),
}
# left out of the package trees: sources, build products, VCS and editor files, packaging
SKIP_DIRS = {'.git', 'build', '__pycache__', 'packaging', 'dist', '_out'}
SKIP_FILES = ['*.c', '*.cpp', '*.cxx', '*.h', '*.hpp', '*.i', '*.i.*', '*.swg', '*.o', '*.a', '*_wrap.*',
              '*.pyc', '*.bak', '*.orig', '*.rej', '*~', '.gitignore', '.gitattributes', 'build.log',
              'setup.py', 'setup.cfg', 'version.py', 'MANIFEST', 'MANIFEST.in', 'Makefile*',
              '*.cpython-3[0-9]m-*.so']               # a py37 extension must never ride along
COMPILED = {'bhtree', 'prody', 'mslib', 'utpackages', 'adfrcc'}
#: Declared in PACKAGES but not built by a bare run: a package whose entry is written and
#: whose prerequisites are not met. Build it by naming it on the command line.
HOLD = {'adfr'}
# The manylinux tag each compiled package is repaired to. ADFRcc needs a newer one than the
# rest, in two steps. Its own code stops at GLIBCXX_3.4.21 -- the C++11 string ABI, above
# manylinux2014's 3.4.19 ceiling -- which would make it manylinux_2_24. But auditwheel vendors
# libnlopt.so.1 into the wheel and judges the result as a whole, and conda-forge's nlopt is
# built with a current GCC, so it carries GLIBCXX_3.4.29 and drags the tag to manylinux_2_34.
# Every machine this lab runs on clears that (garibaldi is Rocky 9.6 / glibc 2.34, the
# workstations are Ubuntu 22.04 / 2.35), but it rules out RHEL 8. Reaching 2_24 needs either
# an nlopt built with the same GCC 10. Dropping nlopt is NOT an option: it is linked for
# GradientMinimizer.cpp, whose class BFGSQuat is ADFR's default local search (GA.py:493).
PLAT = {'adfrcc': 'manylinux_2_34_x86_64'}
DEFAULT_PLAT = 'manylinux2014_x86_64'
# Directories left out of one package's tree, beyond SKIP_DIRS.
SKIP_PER_PACKAGE = {'adfrcc': {'Tests'},
                    # Test fixtures, not data the software uses: ADFR/Data (the force
                    # field) ships, ADFR/tests/Data (12 MB of PDB files) does not. GUI and
                    # PmvInterface are the Qt line, which is legacy and never ported.
                    'adfr': {'tests', 'GUI', 'PmvInterface'}}
STRIP = shutil.which('x86_64-conda-linux-gnu-strip') or 'strip'


def run(cmd, cwd=None, env=None):
    print('+', ' '.join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True, env=env)


def copy_tree(src, dst, skip=()):
    for d, dirs, files in os.walk(src, followlinks=True):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and x not in skip]
        rel = os.path.relpath(d, src)
        for f in files:
            if any(fnmatch.fnmatch(f, p) for p in SKIP_FILES):
                continue
            if f.endswith('.so') and not f.endswith(SOABI):
                continue                               # only this interpreter's extensions
            os.makedirs(os.path.join(dst, rel), exist_ok=True)
            shutil.copy2(os.path.join(d, f), os.path.join(dst, rel, f))
            if f.endswith('.so'):                      # no debug information in the wheel
                run([STRIP, '--strip-debug', os.path.join(dst, rel, f)])


def check_deps(name, deps):
    """A dependency on a lab package must name the distribution, not the import.

    `prody==0.0.5` resolves to the unrelated PyPI project called prody, which is the exact
    collision the prefix exists to end -- reappearing silently inside a wheel's metadata, where
    nothing would catch it until someone installed without --no-deps. Fail the build instead.
    """
    for d in deps:
        bare = re.split(r'[<>=!~\[; ]', d, 1)[0].strip()
        if bare in PACKAGES:
            raise SystemExit('%s: dependency %r names the import, not the distribution; '
                             'write "%s%s"' % (name, d, PREFIX, d))


def build(name, out):
    repo, pkg, tree, version, deps, lic = PACKAGES[name]
    check_deps(name, deps)
    repo = os.path.join(HERE, repo)
    B = os.path.join(W, 'wheelbuild', name)
    shutil.rmtree(B, ignore_errors=True)
    shutil.copytree(os.path.join(repo, 'packaging'), B)
    os.remove(os.path.join(B, 'BUILD.md'))
    dst = os.path.join(B, 'src', pkg)
    copy_tree(os.path.join(W, tree) if name in COMPILED else os.path.join(HERE, tree), dst,
              SKIP_PER_PACKAGE.get(name, ()))
    for f in lic:
        shutil.copy2(os.path.join(repo, f), os.path.join(dst, f))
    if name in COMPILED and not glob.glob(os.path.join(dst, '**', '*' + SOABI), recursive=True):
        raise SystemExit('%s: no %s extension in %s' % (name, SOABI, tree))
    p = os.path.join(B, 'pyproject.toml')
    s = open(p).read()
    s = re.sub(r'(?m)^name = ".*"$', 'name = "%s"' % (PREFIX + name), s, count=1)
    s = re.sub(r'(?m)^version = ".*"$', 'version = "%s"' % version, s, count=1)
    s = re.sub(r'(?ms)^dependencies = \[.*?\n\]', 'dependencies = [\n%s\n]' % ',\n'.join('"%s"' % d for d in deps), s, count=1)
    s = re.sub(r'(?m)^requires-python = ".*"$', 'requires-python = ">=3.10"', s, count=1)
    open(p, 'w').write(s)
    dist = os.path.join(B, 'dist')
    run([sys.executable, '-m', 'build', '--wheel', '--no-isolation', '--outdir', dist, B])
    whl = glob.glob(os.path.join(dist, '*.whl'))
    assert len(whl) == 1, whl
    if name in COMPILED:
        run([sys.executable, '-m', 'wheel', 'tags', '--remove', '--python-tag', PYTAG, '--abi-tag', PYTAG,
             '--platform-tag', 'linux_x86_64', whl[0]])
        whl = glob.glob(os.path.join(dist, '*-linux_x86_64.whl'))
        # auditwheel vendors the non-whitelisted shared libraries into the wheel, and it can
        # only vendor what the loader can find. ADFRcc links libnlopt.so.1 from the build env,
        # which is on no default search path, so without this the repair fails with
        # "required library libnlopt.so.1 could not be located".
        env = dict(os.environ)
        env['LD_LIBRARY_PATH'] = os.pathsep.join(
            [os.path.join(sys.prefix, 'lib')] + ([env['LD_LIBRARY_PATH']] if env.get('LD_LIBRARY_PATH') else []))
        run([sys.executable, '-m', 'auditwheel', 'repair', '--only-plat',
             '--plat', PLAT.get(name, DEFAULT_PLAT), '-w', out, whl[0]], env=env)
    else:
        shutil.copy2(whl[0], out)


if __name__ == '__main__':
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    for n in sys.argv[2:] or [k for k in PACKAGES if k not in HOLD]:
        build(n, out)
    # A wheel still tagged plain linux_x86_64 is one auditwheel did not repair. pip on most
    # hosts ignores that tag, so it would sit in the release folder looking like a build and
    # install nowhere -- and a folder uploaded wholesale would carry it to the index. One
    # appeared here after a failed repair, so the check is cheap insurance, not theory.
    stray = sorted(os.path.basename(w) for w in glob.glob(os.path.join(out, '*-linux_x86_64.whl')))
    if stray:
        raise SystemExit('unrepaired wheels left in %s: %s' % (out, ', '.join(stray)))
