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
    # autogrid4 and reduce are DEPENDENCIES, not payload. `agfr` finds autogrid4 through
    # $ADS_ROOT/bin and `MolKit2.protonate` finds reduce the same way; when they are not
    # there, runAGFR.py's `except Exception: print(e)` swallows a bare assert whose message
    # is the empty string, so agfr exits 0 having written nothing. Declaring them is what
    # makes `pip install sanlab_adfr` give a working agfr instead of that.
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
              'sanlab_autosite>=0.0.5', 'sanlab_volcore>=0.0.1', 'sanlab_support>=0.0.4',
              'sanlab_mglutil>=0.0.5', 'sanlab_mslib>=0.0.2', 'sanlab_bhtree>=0.0.2',
              'sanlab_autogrid4>=4.2.7', 'sanlab_reduce>=3.23'],
             ['GPL-2.0.txt', 'LICENSE.md', 'NLopt-2.5.0-LICENSE.txt',
              'THIRD_PARTY_NOTICES.md']),
    'autosite': ('AutoSite', 'AutoSite', 'AutoSite', '0.0.5',
                 [NUMPY, 'sanlab_adfrcc>=0.0.2', 'sanlab_molkit2>=0.0.8',
                  'sanlab_bhtree>=0.0.2', 'sanlab_prody>=0.0.6'],
                 ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # 0.0.4 restores Support/version.py, which 0.0.3 shipped without. See SKIP_FILES.
    'support': ('Support', 'Support', 'Support', '0.0.4', [],
                ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # New. Replaces Volume, which is retired; see volcore/packaging/BUILD.md.
    # 0.0.2: requires-python lowered to >=3.7 so the 3.7 suite can use it too; 0.0.1
    # said >=3.10, which was the template's floor rather than the package's.
    'volcore': ('volcore', 'volcore', 'volcore', '0.0.2', [NUMPY], ['LICENSE.md']),
    # NOT PUBLISHED -- held by HOLD below, and the reason is a decision, not a bug.
    #
    # The distribution plan says to ship the released engine CrankiteAD_Linux-x86_64_1.1.
    # That is no longer possible as a pair with this Python layer, and an end-to-end run
    # is what showed it. The 2026 layer requires rotamer libraries with SCBONDS sections
    # (each residue template declaring its covalent connectivity) and REFUSES one without
    # them: "This engine needs each residue template to declare its bonds". The 1.1
    # engine predates SCBONDS and cannot read a library that has them: it dies in its own
    # startup self-test with "Could not find SideChainTemplateIndex for amino acid B".
    # upgrade_lib.py remaps the name 'stdaa' to 'stdaa_20260812' precisely so that newer
    # engines get the newer library, so the two halves disagree by design.
    #
    # So "ADCP 1.1" is not a thing that can be assembled from today's parts, and which
    # pairing becomes the distributable ADCP is a decision about the science line, not
    # about packaging. Everything else is ready: the wheel builds, installs, finds its
    # rotamers and its force fields, and the engine binary resolves its own data folder.
    #
    # The source is CrankiteAD_unified/pylayer, the authoritative repository since
    # 2026-11-06 -- NOT sannerlab/ADCP, which is the older published package and whose
    # runADCP.py is still Python 2 and does not parse.
    'adcp': ('CrankiteAD_unified', 'ADCP', 'CrankiteAD_unified/pylayer', '1.1',
             [NUMPY, 'sanlab_adfr>=0.0.25', 'sanlab_adcp_data>=1.1',
              'openmm>=7.6', 'parmed', 'pdbfixer'],
             ['LICENSE']),
}
#: Engine binaries. These packages carry no source of their own, so they have no repository:
#: the provenance IS the metadata, and it lives here.
#:
#:   name -> (distribution version, the file to ship, its sha256, summary,
#:            the THIRD_PARTY_NOTICES.md section to carry, extra files, dependencies)
#:
#: The sha256 is checked at build time and a mismatch fails the build. That is invariant 8 of
#: ADMiral applied to a wheel: a rebuilt binary at the same path and version is a DIFFERENT
#: tool, and the only honest way to say which one a wheel carries is to name its bytes.
#:
#: Redistribution: both are already published inside the py37 `adfr` wheel on this index
#: (adfr-0.0.24.data/data/bin/{autogrid4,reduce}), so these wheels move no new bytes to any
#: new place. AutoGrid 4 is GPL-2.0-or-later; reduce 3.23 is under the reduce notice, which
#: permits redistribution provided the notice travels unchanged. Both notices ship in the
#: wheel rather than being left behind in ADFR.
#:
#: Versions are PEP 440, so the build strings do not fit: autogrid4 calls itself
#: "4.2.7.x.2020-07-06" and reduce "3.23.130521". The sha256 below is what identifies the
#: build; the version only orders it.
BINARIES = {
    'autogrid4': ('4.2.7', 'autogrid4',
                  '174188adafca3f374f916bc11d7488f770fec0a0994bf6e8b69dccd7ed1b84c3',
                  'AutoGrid 4 -- computes the affinity maps ADFR, AGFR and AutoDock dock into',
                  'AutoGrid 4', ['GPL-2.0.txt'], []),
    # 32-bit i386, statically linked, from 2013. It runs on x86-64 Linux through the kernel's
    # ia32 emulation, which is normally on but is not guaranteed -- test before trusting it on
    # a new cluster. That, and twelve years of fixes, is the argument for the 64-bit rebuild
    # from v4.15 the distribution plan calls for; this wheel mirrors what the suite ships
    # today so that nothing changes, and the rebuild gets its own version AND its own
    # protonation parity gate, because it changes answers.
    'reduce': ('3.23', 'reduce',
               '6d066f88bff740627d7c1d2fb0200d326978fe70a0c041a2528c8853e682b1ce',
               'reduce 3.23 -- adds and optimises hydrogens on a receptor',
               'reduce 3.23 and its hetero-group dictionary', [],
               ['sanlab_reduce_data>=3.23']),
    # Versioned apart from the binary, as the distribution plan asks, because the dictionary
    # is maintained upstream and should be refreshable without rebuilding reduce. It still
    # has to land NEXT TO the binary: ADFR/recFromPDB.py:1772 does not look it up, it
    # derives the path from reducePath -- "-build -DB <reducePath>_wwPDB_het_dict.txt".
    # Both wheels write into <prefix>/bin, so: separate versions, one directory.
    # sanlab_reduce depends on it rather than merely suggesting it. reduce without the
    # dictionary does not fail; it protonates hetero-groups worse. Silent degradation is the
    # failure mode this distribution keeps running into, and a dependency is how you say
    # "this is not optional" in packaging.
    # Mirrored from the vendor byte for byte, and the digest is the same one ADMiral's
    # catalog/manifests/vina.toml already pins, so the lab's copy and the vendor's download
    # are interchangeable -- which is exactly what "vendor first, lab mirror second" needs.
    'vina': ('1.2.5', 'vina', 'fa0126a28a9ea9162d1b161dfa92bc76e632416db28ca246278ea4b2dc6860cb',
             'AutoDock Vina 1.2.5 -- the vendor build, mirrored',
             'notices/vina.md', ['Apache-2.0.txt'], []),
    'msms': ('2.6.1', 'msms', 'fbcc63e1882e53dc67888bf9a49d09dc393dac32c724e3cc34650891d0881d7c',
             'MSMS 2.6.1 -- solvent-excluded molecular surfaces',
             'notices/msms.md', ['MSMS-LICENSE.txt'], []),
    'reduce_data': ('3.23', 'reduce_wwPDB_het_dict.txt',
                    '7ca274154c09958ef1cfc8316b202a731bd01be775bc70d527e0249b8eb992d4',
                    "reduce's wwPDB hetero-group dictionary, as shipped with reduce 3.23",
                    'reduce 3.23 and its hetero-group dictionary', [], []),
}
#: Data trees that ship as their own distribution, installed INTO another package's
#: directory. The distribution plan asks for these to be versioned apart from the code
#: they serve, because they are maintained on their own schedule -- and they still have to
#: land where the code looks for them, which is not negotiable.
#:
#:   name -> (version, source directory under datasets/, where it installs, summary)
#:
#: ADCP finds its rotamer libraries relative to the ENGINE BINARY
#: (runADCP.py:270, `os.path.join(os.path.dirname(binary), 'data', 'rotamers')`) and its
#: force fields relative to the MODULE (openMMmethods.py:26). Both resolve to ADCP/data/,
#: so that is where this installs -- beside sanlab_adcp's files, not instead of them.
DATASETS = {
    'adcp_data': ('1.1', 'adcp_data', 'ADCP/data',
                  "ADCP's rotamer libraries and force fields, versioned apart from the code"),
}
#: Where build_dataset() looks for the trees named in DATASETS.
DATADIR = os.path.join(HERE, 'datasets')

#: Where build_binary() looks for the files named in BINARIES.
BINDIR = os.path.join(HERE, 'binaries')
#: Engine wheels install into the 3.7 suite as well as the 3.11 line, so they do not take the
#: >=3.10 floor the source packages do. They carry no Python, so there is nothing to floor.
BIN_REQUIRES_PYTHON = '>=3.7'
#: Source packages take a >=3.10 floor, because that is the line this index serves and
#: the ported code assumes NumPy 2. volcore does not: it is pure Python on numpy, every
#: one of its 19 modules imports under the 3.7 suite, and WEWoS runs there. One package
#: serving both lines is the whole point of extracting it -- a second copy for 3.7 would
#: be the duplication this was meant to end. Verified, not assumed, before lowering it.
REQUIRES_PYTHON = {'volcore': '>=3.7'}
DEFAULT_REQUIRES_PYTHON = '>=3.10'
#: One platform tag, no ABI tag. manylinux_2_17 is the oldest glibc these were built for
#: (autogrid4 says "for GNU/Linux 2.6.18"); every machine the lab runs on clears it.
BIN_PLAT = 'manylinux_2_17_x86_64'
#: ...except for a package that holds no machine code. The het dictionary is a text file;
#: tagging it x86-64 would stop it installing where it is perfectly usable.
BIN_PLAT_ANY = {'reduce_data'}

# left out of the package trees: sources, build products, VCS and editor files, packaging.
# NOT version.py. It was here, and it shipped a broken sanlab_support 0.0.3: Support/version.py
# is a real module that ADFR imports in three places (recFromPDB.py:1635, utils/ADprep.py:316,
# utils/runAGFR.py:1195), and without it agfr dies -- quietly, because runAGFR.py's broad
# except swallows it and exits 0. The entry was aimed at the version.py that bhtreeDIST,
# mslibDIST and UTpackagesDIST keep at their REPOSITORY root, which is outside the tree copied
# here, so it never had anything to skip in the first place.
SKIP_DIRS = {'.git', 'build', '__pycache__', 'packaging', 'dist', '_out'}
SKIP_FILES = ['*.c', '*.cpp', '*.cxx', '*.h', '*.hpp', '*.i', '*.i.*', '*.swg', '*.o', '*.a', '*_wrap.*',
              '*.pyc', '*.bak', '*.orig', '*.rej', '*~', '.gitignore', '.gitattributes', 'build.log',
              'setup.py', 'setup.cfg', 'MANIFEST', 'MANIFEST.in', 'Makefile*',
              '*.docx', '*.doc', '*.odt',            # notes-to-self, not distribution
              '*.cpython-3[0-9]m-*.so']               # a py37 extension must never ride along
COMPILED = {'bhtree', 'prody', 'mslib', 'utpackages', 'adfrcc'}
#: Declared in PACKAGES but not built by a bare run: a package whose entry is written and
#: whose prerequisites are not met. Build it by naming it on the command line.
HOLD = {'adcp'}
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
        src_lic = os.path.join(repo, f)
        if not os.path.isfile(src_lic):
            # Some repositories keep the licence beside the package rather than at
            # their root (CrankiteAD_unified holds the whole engine too, so its root
            # licence is not the package's).
            src_lic = os.path.join(HERE, tree, f)
        shutil.copy2(src_lic, os.path.join(dst, f))
    if name in COMPILED and not glob.glob(os.path.join(dst, '**', '*' + SOABI), recursive=True):
        raise SystemExit('%s: no %s extension in %s' % (name, SOABI, tree))
    p = os.path.join(B, 'pyproject.toml')
    s = open(p).read()
    s = re.sub(r'(?m)^name = ".*"$', 'name = "%s"' % (PREFIX + name), s, count=1)
    s = re.sub(r'(?m)^version = ".*"$', 'version = "%s"' % version, s, count=1)
    s = re.sub(r'(?ms)^dependencies = \[.*?\n\]', 'dependencies = [\n%s\n]' % ',\n'.join('"%s"' % d for d in deps), s, count=1)
    s = re.sub(r'(?m)^requires-python = ".*"$',
               'requires-python = "%s"' % REQUIRES_PYTHON.get(name, DEFAULT_REQUIRES_PYTHON),
               s, count=1)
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


def notice_section(title):
    """Pull one `## <title>` section out of ADFR's THIRD_PARTY_NOTICES.md.

    Carried rather than rewritten: that file is where the lab already recorded the
    copyright, the licence and the upstream source of these binaries, and a second copy
    written by hand is a second copy to get wrong.
    """
    # A notice that is not in ADFR's file lives in notices/ as its own markdown.
    if title.endswith('.md'):
        return open(os.path.join(HERE, title)).read()
    src = os.path.join(HERE, 'ADFR', 'THIRD_PARTY_NOTICES.md')
    out, keep = [], False
    for line in open(src):
        if line.startswith('## '):
            keep = line[3:].strip() == title
        if keep:
            out.append(line)
    if not out:
        raise SystemExit('no "## %s" section in %s' % (title, src))
    return ''.join(out)


def build_dataset(name, out):
    version, tree, dest, summary = DATASETS[name]
    src = os.path.join(DATADIR, tree)
    if not os.path.isdir(src):
        raise SystemExit('%s: no %s in %s' % (name, tree, DATADIR))
    B = os.path.join(W, 'wheelbuild', name)
    shutil.rmtree(B, ignore_errors=True)
    dst = os.path.join(B, 'src', *dest.split('/'))
    copy_tree(src, dst)
    open(os.path.join(B, 'README.md'), 'w').write(
        '# %s%s\n\n%s\n\nInstalls into `%s`, which is where the code looks for it.\n'
        % (PREFIX, name, summary, dest))
    # No __init__.py anywhere: the owning package brings its own, and two distributions
    # shipping the same __init__.py would be a file conflict rather than a layering.
    # find_namespace_packages sees ADCP/data without one, which is exactly what is wanted.
    open(os.path.join(B, 'pyproject.toml'), 'w').write(
        '[build-system]\nrequires = ["setuptools>=59.8.0"]\n'
        'build-backend = "setuptools.build_meta"\n\n'
        '[project]\nname = "%s%s"\nversion = "%s"\n'
        'description = "%s"\nreadme = "README.md"\nrequires-python = ">=3.10"\n'
        % (PREFIX, name, version, summary))
    open(os.path.join(B, 'setup.py'), 'w').write(
        'from setuptools import setup, find_namespace_packages\n'
        'setup(packages=find_namespace_packages(where="src"),\n'
        '      package_dir={"": "src"},\n'
        '      include_package_data=True,\n'
        '      package_data={"": ["*"]})\n')
    open(os.path.join(B, 'MANIFEST.in'), 'w').write('graft src\n')
    dist = os.path.join(B, 'dist')
    run([sys.executable, '-m', 'build', '--wheel', '--no-isolation', '--outdir', dist, B])
    whl = glob.glob(os.path.join(dist, '*.whl'))
    assert len(whl) == 1, whl
    shutil.copy2(whl[0], out)


def build_binary(name, out):
    version, binary, digest, summary, notice, extra, deps = BINARIES[name]
    src = os.path.join(BINDIR, binary)
    if not os.path.isfile(src):
        raise SystemExit('%s: no %s in %s -- see binaries/README.md' % (name, binary, BINDIR))
    import hashlib
    got = hashlib.sha256(open(src, 'rb').read()).hexdigest()
    if got != digest:
        raise SystemExit('%s: %s is not the recorded build\n  expected %s\n  got      %s\n'
                         'A different binary is a different tool. Update BINARIES '
                         'deliberately, with a version, or ship the recorded one.'
                         % (name, binary, digest, got))
    B = os.path.join(W, 'wheelbuild', name)
    shutil.rmtree(B, ignore_errors=True)
    os.makedirs(os.path.join(B, 'bin_scripts'))
    shutil.copy2(src, os.path.join(B, 'bin_scripts', binary))
    # data_files into 'bin', not scripts=. setuptools' build_scripts reads every script to
    # rewrite its shebang and dies on an ELF file with "invalid or missing encoding
    # declaration". ADFR's own setup.py already does it this way for these same two
    # binaries, which is why its wheel has them under .data/data/bin/.
    # Either way they land in <prefix>/bin, which is where ADFR's findBinary() looks
    # ($ADS_ROOT/bin) and where a shell finds them. No console_scripts shim: a Python
    # wrapper around a binary adds an interpreter start to every call.
    notices = '# Third-party notices\n\n' + notice_section(notice)
    open(os.path.join(B, 'THIRD_PARTY_NOTICES.md'), 'w').write(notices)
    lic = ['THIRD_PARTY_NOTICES.md']
    for f in extra:
        src_lic = os.path.join(HERE, 'notices', f)
        if not os.path.isfile(src_lic):
            src_lic = os.path.join(HERE, 'ADFR', f)
        shutil.copy2(src_lic, B)
        lic.append(f)
    open(os.path.join(B, 'README.md'), 'w').write(
        '# %s%s\n\n%s\n\nsha256 `%s`\n\nRedistributed by the Sanner lab; see '
        'THIRD_PARTY_NOTICES.md for copyright, licence and upstream source.\n'
        % (PREFIX, name, summary, digest))
    open(os.path.join(B, 'pyproject.toml'), 'w').write(
        '[build-system]\nrequires = ["setuptools>=59.8.0"]\n'
        'build-backend = "setuptools.build_meta"\n\n'
        '[project]\nname = "%s%s"\nversion = "%s"\n'
        'description = "%s"\nreadme = "README.md"\nrequires-python = "%s"\n'
        'classifiers = ["Operating System :: POSIX :: Linux"]\n'
        'dependencies = [%s]\n\n'
        '[tool.setuptools]\nlicense-files = [%s]\n'
        % (PREFIX, name, version, summary, BIN_REQUIRES_PYTHON,
           ', '.join('"%s"' % x for x in deps),
           ', '.join('"%s"' % f for f in lic)))
    open(os.path.join(B, 'setup.py'), 'w').write(
        'from setuptools import setup\n'
        'setup(data_files=[("bin", ["bin_scripts/%s"])])\n' % binary)
    dist = os.path.join(B, 'dist')
    run([sys.executable, '-m', 'build', '--wheel', '--no-isolation', '--outdir', dist, B])
    whl = glob.glob(os.path.join(dist, '*.whl'))
    assert len(whl) == 1, whl
    # py3-none-any out of setuptools, because there is no Python in it to tag. It holds an
    # x86-64 Linux executable, so say so: otherwise pip installs it on a Mac and the first
    # run is the error message.
    if name not in BIN_PLAT_ANY:
        run([sys.executable, '-m', 'wheel', 'tags', '--remove',
             '--platform-tag', BIN_PLAT, whl[0]])
        whl = glob.glob(os.path.join(dist, '*%s.whl' % BIN_PLAT))
        assert len(whl) == 1, whl
    shutil.copy2(whl[0], out)


if __name__ == '__main__':
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    for n in sys.argv[2:] or [k for k in PACKAGES if k not in HOLD]:
        if n in DATASETS:
            build_dataset(n, out)
        elif n in BINARIES:
            build_binary(n, out)
        else:
            build(n, out)
    # A wheel still tagged plain linux_x86_64 is one auditwheel did not repair. pip on most
    # hosts ignores that tag, so it would sit in the release folder looking like a build and
    # install nowhere -- and a folder uploaded wholesale would carry it to the index. One
    # appeared here after a failed repair, so the check is cheap insurance, not theory.
    stray = sorted(os.path.basename(w) for w in glob.glob(os.path.join(out, '*-linux_x86_64.whl')))
    if stray:
        raise SystemExit('unrepaired wheels left in %s: %s' % (out, ', '.join(stray)))
