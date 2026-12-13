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
    # 0.0.7: scipy is the `dynamics` extra (declared in prodyDIST's pyproject.toml), not a
    # dependency. It was 140 MB of every install, and no lab package imports it: prody uses
    # it only for sparse normal modes, and computes the rest with numpy.linalg without it.
    # Same payload as 0.0.6; molkit2 0.0.10 pins it.
    'prody': ('prodyDIST', 'prody', 'prody/prody', '0.0.7', [NUMPY, 'biopython'],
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
    # 0.0.9 adds MolKit2/autodock.py: what ADFR and AGFR both need -- the flexible-residue
    # string's parser, splitFlexRes, checkLigandFile, TreeNode -- moved out of ADFR
    # unchanged, so that neither depends on the other (MolKit2 branch agfr-split). And
    # MolKit2/cluster.py: ADFR's pose clustering, which ADCP imported ADFR for. Nothing
    # else changes; adfr 0.0.26, agfr 0.0.26 and adcp 1.1.post1 require it.
    # 0.0.10 only moves the prody pin, to 0.0.7, which no longer requires scipy. The pin
    # is exact (see 0.0.8), so without this every molkit2 install would keep pulling
    # prody 0.0.6 and its 140 MB of scipy.
    'molkit2': ('MolKit2', 'MolKit2', 'MolKit2', '0.0.10',
                [NUMPY, 'biopython', 'mmtf-python',
                 'sanlab_prody==0.0.7', 'sanlab_bhtree>=0.0.2', 'sanlab_mglutil>=0.0.5'],
                ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # The Python 3 line of ADFR lives on the repository's `py3` branch, NOT on main, and
    # that is permanent rather than untidy: py3 reads and writes AutoGrid maps through
    # volcore, which requires-python >=3.10 and so cannot be installed into the 3.7 suite.
    # main stays the source of the py37 `adfr` wheels. Check out py3 before building.
    # 0.0.25.post1: utils/ADprep.py asks GetAtomicNum() instead of OBAtom.IsHydrogen and
    # its siblings, which Open Babel 3 removed; 0.0.25 failed on every receptor (py3 commit
    # 2031523). Same files otherwise, so .post1 rather than a new version.
    #
    # 0.0.26: AGFR LEFT, and ADFR is the docking engine and nothing else. AGFR is its own
    # package (`agfr` below, built from this repository's AGFR/ folder) and the two do not
    # depend on each other; what both need is in MolKit2.autodock (molkit2 0.0.9). The
    # dependencies below are what ADFR's shipped modules import, read out of the source
    # with lazy imports counted, rather than assumed. What left, and why:
    #
    #   sanlab_autosite   imported by runAGFR.py, which IS AGFR, and by nothing else
    #                     headless. The "cycle" between ADFR and AutoSite was never between
    #                     the docking engine and AutoSite.
    #   sanlab_mslib      imported by utils/fixMaps.py, which nothing imports (OMIT_FILES),
    #                     and by two GUI files no wheel carries. MSMS is closed source;
    #                     it no longer rides to every compute host inside a docking engine.
    #   sanlab_reduce     run by recFromPDB.protonate(), which is AGFR's. This is the big
    #                     one: reduce's dictionary is 39 MB.
    #   sanlab_autogrid4  run by MakeGrids.CalculateAD4Grids, which is AGFR's. A docking
    #                     computes no map.
    #   sanlab_volcore, sanlab_support, biopython
    #                     imported only by files that went to AGFR (addGradients, runAGFR,
    #                     ADprep, recFromPDB, mmcif).
    #   sanlab_bhtree     imported only by utils/fixMaps.py. molkit2 still brings it.
    #
    # Through 0.0.25 the paragraph that is now agfr's, about autogrid4 and reduce being
    # dependencies rather than payload, was this entry's.
    'adfr': ('ADFR', 'ADFR', 'ADFR', '0.0.26',
             [NUMPY, 'sanlab_adfrcc>=0.0.2', 'sanlab_molkit2>=0.0.9',
              'sanlab_mglutil>=0.0.5'],
             ['GPL-2.0.txt', 'LICENSE.md', 'NLopt-2.5.0-LICENSE.txt',
              'THIRD_PARTY_NOTICES.md']),
    # New at 0.0.26, and numbered from there so the pairing with adfr is readable: the
    # target builder, which was inside ADFR -- runAGFR, the grid computation (MakeGrids,
    # MakeGpf), the receptor and ligand preparation (recFromPDB, ADprep, mmcif, ...) -- as
    # a package of its own (import AGFR) that does NOT depend on ADFR.
    # It lives in the ADFR REPOSITORY, in AGFR/, moved there with git mv so its history
    # follows it; the adfr entry skips that folder (SKIP_PER_PACKAGE). See
    # ADFR/AGFR/packaging/BUILD.md for what moved and why it is a package.
    #
    # autogrid4 and reduce are DEPENDENCIES, not payload. `agfr` finds autogrid4 through
    # $ADS_ROOT/bin and recFromPDB.protonate finds reduce the same way; when they are not
    # there, runAGFR.py's `except Exception: print(e)` swallows a bare assert whose message
    # is the empty string, so agfr exits 0 having written nothing. Declaring them is what
    # makes `pip install sanlab_agfr` give a working agfr instead of that.
    #
    # Two different things get confused here, so to be explicit: reduce's 39 MB
    # reduce_wwPDB_het_dict.txt is DATA THE SOFTWARE USES and ships -- with sanlab_reduce,
    # which is where it belongs, and refreshed from upstream. AGFR/tests/Data is TEST data
    # and does not ship; see SKIP_PER_PACKAGE. The py37 adfr wheel carries both, which is
    # why it is 63 MB, and only one of the two is worth dropping.
    'agfr': ('ADFR/AGFR', 'AGFR', 'ADFR/AGFR', '0.0.26',
             [NUMPY, 'biopython', 'sanlab_adfrcc>=0.0.2', 'sanlab_molkit2>=0.0.9',
              'sanlab_prody>=0.0.6', 'sanlab_mglutil>=0.0.5', 'sanlab_support>=0.0.4',
              'sanlab_volcore>=0.0.1', 'sanlab_autosite>=0.0.6',
              'sanlab_autogrid4>=4.2.7', 'sanlab_reduce>=3.23'],
             ['GPL-2.0.txt', 'LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # 0.0.6 computes its grids through AGFR. CompositePoints is a CalculateAD4Grids, the
    # class AGFR computes its maps with, and that class moved from ADFR to AGFR at
    # 0.0.26, so compositePoints.py imports AGFR.MakeGrids and AGFR.MakeGpf (AutoSite
    # branch agfr-split) and this package requires sanlab_agfr -- which brings AutoGrid 4
    # and not ADFR -- instead of sanlab_adfr.
    #
    # 0.0.5 declared NEITHER: `pip install sanlab_autosite` alone gave an `autosite` that
    # died on `import ADFR`. It could not have declared it while adfr required autosite.
    #
    # agfr requires autosite in turn, for its pocket search. Two distributions requiring
    # each other is something pip resolves; what would not load is a MODULE cycle, and
    # there is none -- AGFR/__init__.py imports nothing and MakeGrids does not import
    # runAGFR. check_closures walks the graph with a seen-set, so it is unaffected.
    'autosite': ('AutoSite', 'AutoSite', 'AutoSite', '0.0.6',
                 [NUMPY, 'sanlab_agfr>=0.0.26', 'sanlab_adfrcc>=0.0.2',
                  'sanlab_molkit2>=0.0.8', 'sanlab_bhtree>=0.0.2', 'sanlab_prody>=0.0.6'],
                 ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # 0.0.4 restores Support/version.py, which 0.0.3 shipped without. See SKIP_FILES.
    'support': ('Support', 'Support', 'Support', '0.0.4', [],
                ['LICENSE.md', 'THIRD_PARTY_NOTICES.md']),
    # New. Replaces Volume, which is retired; see volcore/packaging/BUILD.md.
    # 0.0.2: requires-python lowered to >=3.7 so the 3.7 suite can use it too; 0.0.1
    # said >=3.10, which was the template's floor rather than the package's.
    'volcore': ('volcore', 'volcore', 'volcore', '0.0.2', [NUMPY], ['LICENSE.md']),
    # Built from the RELEASED 1.1 sources in adcp11_released/, not from
    # CrankiteAD_unified/pylayer/ -- see adcp11_released/README.md. The short version:
    # pylayer/ is the 2026 research layer and the binary it carries under the canonical
    # name CrankiteAD_Linux-x86_64_1.1 is NOT the released 1.1 engine (7cd2875c vs
    # 1658b021). Pairing the 2026 layer with the released engine produces segfaults and a
    # convincing false story about rotamer libraries.
    #
    # It carries its own data, so it does NOT depend on sanlab_adcp_data: the released
    # wheel's data/ is matched to this engine, and the dated 2026 rotamer libraries are
    # not. sanlab_adcp_data stays on the index for the 2026 line.
    #
    # A bridge until ADCP 2.0, which supersedes it.
    #
    # 1.1.post1 drops sanlab_adfr. ADCP imported ADFR for pose clustering alone, now
    # MolKit2.cluster (molkit2 0.0.9); its engine links only libm and libc. So it requires
    # what it imports -- MolKit2, mglutil, prody -- and installing peptide docking no
    # longer installs a second docking engine. See adcp11_released/README.md.
    #
    # 1.1.post2 moves openmm, parmed and pdbfixer OUT of this list and into the
    # `minimize` extra, declared in adcp11_released/packaging/pyproject.toml. This
    # script rewrites name, version, dependencies and requires-python and leaves
    # [project.optional-dependencies] alone, which is the route prody 0.0.7 took for
    # scipy. Those three are reached only by -nmin and -pdmin: 132.5 MB that every
    # docking loaded and none called. A live install goes 341.9 -> 209.3 MB. The
    # parmed pin travels with them into the extra; THIRD_PARTY says why it is a pin
    # and not a floor.
    #
    # Two source edits had to come first, and reverting either silently restores the
    # requirement while the metadata still says it is optional:
    #   * ADCP/__init__.py no longer does `from . import openMMmethods`.
    #   * utils.support_validator no longer imports pdbfixer for three lists of
    #     residue names. It runs on EVERY docking (runADCP.py:317), so that import
    #     was not on the minimization path at all.
    # utils.openmm_validator is what a user without the extra meets; it also stopped
    # using importlib.find_loader, which Python 3.12 removed.
    #
    # biopython stays here although ADCP imports no `Bio`: molkit2 and prody both
    # require it, so moving it would change no resolved byte. It is not in the extra.
    'adcp': ('adcp11_released', 'ADCP', 'adcp11_released/ADCP', '1.1.post2',
             [NUMPY, 'sanlab_molkit2>=0.0.9', 'sanlab_mglutil>=0.0.5', 'sanlab_prody>=0.0.6',
              'biopython'],
             ['LICENSE.md'])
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
#: Third-party projects the lab builds a WHEEL for, from the upstream sdist, because
#: upstream publishes none. Unmodified source -- the only change is that it is a wheel.
#:
#: That is why these keep their own distribution name and do NOT take the `sanlab_` prefix.
#: The prefix exists so a lab-MODIFIED package cannot masquerade as the real one (see
#: `prody`, `mslib`); here, renaming would mean patching upstream's `setup.py` name, which
#: is the only thing that would make this a modified package. Sanner, 2026-12-01: "I am
#: okay with parmed as parmed."
#:
#: Whoever depends on one of these must PIN the exact version. `--extra-index-url` adds to
#: PyPI rather than replacing it, so pip takes the highest version across both indexes: an
#: upstream 4.4.0 sdist would beat our 4.3.1 wheel and silently restore the compiler
#: requirement these exist to remove.
#:
#:   name -> (version, why it is here)
THIRD_PARTY = {
    # ADCP needs ParmEd. ParmEd publishes ONLY an sdist -- 0 of 18 releases carry a
    # bdist_wheel -- and has one C++ extension, parmed/amber/_rdparm. So `pip install
    # sanlab_adcp` on a clean machine dies with
    #     error: [Errno 2] No such file or directory: 'c++'
    # and peptide docking needs build-essential for a dependency's sake alone. Nothing
    # of the lab's own compiles at install time: sanlab_adcp is py3-none-any with zero
    # extensions and its engine arrives prebuilt in sanlab_adfrcc.
    #
    # Repaired to manylinux_2_24 (glibc 2.24, Debian 9) -- what auditwheel reports this
    # source needs, and older than ADFRcc's manylinux_2_34.
    'parmed': ('4.3.1',
               'ADCP depends on it and upstream ships no wheel for any Python version'),
}

#: Packages built by SUBTRACTION from an upstream binary rather than from source.
#: Modified, so they take the `sanlab_` prefix -- the opposite call from THIRD_PARTY,
#: where the package is unmodified and renaming it would BE the modification.
#:
#:   name -> (version, the script that builds it, why)
DERIVED = {
    'openbabel': ('3.1.1.23', 'make_openbabel.py',
                  'openbabel-wheel vendors a Cairo built with X11, so it needs '
                  'libXrender.so.1; 122 of the 123 plugins that link Cairo never call '
                  'it, and a cloud image has no libXrender, so the whole suite died'),
}

#: Shared libraries that travel INSIDE a binary wheel, keyed by its BINARIES name.
#:
#:   name -> [(soname, sha256, notice, [extra licence files]), ...]
#:
#: Why this exists at all: `autogrid4` is built with OpenMP and a stock Ubuntu cloud
#: image does not ship libgomp.so.1, so the first run was
#: `error while loading shared libraries` and the only fix on offer was sudo. The
#: executable already carries `RPATH = $ORIGIN/../lib`, so from the installed
#: `<prefix>/bin/autogrid4` that is `<prefix>/lib` -- exactly where a wheel's
#: `.data/data/lib/` lands, in a venv and under `pip install --user` alike. Nothing
#: about the executable changes; the library only has to be PUT there, which is why
#: its sha256 is still the one the README quotes.
#:
#: The provenance rule is the same one the executables get: a recorded digest, checked
#: before anything is written, because a different library is a different tool. The
#: three checks in build_binary() are the other half -- a wheel that fails any of them
#: is not written. They were worked out by the installer_test session; see
#: tools/wheels/vendor_libgomp.py on dist/installer for the one-off repair script this
#: replaces.
VENDORED_LIBS = {
    'autogrid4': [('libgomp.so.1',
                   '34324e0835be6e103844d7c416bec42834cf803d3ba8d9519df15ced19914dfe',
                   'notices/libgomp.md',
                   ['GPL-3.0.txt', 'GCC-RUNTIME-LIBRARY-EXCEPTION-3.1.txt'])],
}

BINARIES = {
    # `.post1`, not `4.2.7`: the executable is byte-identical to 4.2.7's and still hashes
    # to the digest below -- what changed is that libgomp now travels with it (see
    # VENDORED_LIBS). A post-release says exactly that: same software, repackaged. It is
    # also the version ADStudio's autogrid4.toml now requires, because plain `>=4.2.7`
    # would resolve the un-vendored wheel and bring the sudo back.
    #
    # NOT a PEP 427 build tag (`4.2.7-1`), which says the right thing and breaks the
    # index: make_index.py parsed `sanlab_autogrid4-4.2.7-1-py3-...` as the project
    # `sanlab-autogrid4-4-2-7`, which pip never asks for. That generator is fixed now,
    # but .post1 is what is published.
    'autogrid4': ('4.2.7.post1', 'autogrid4',
                  '174188adafca3f374f916bc11d7488f770fec0a0994bf6e8b69dccd7ed1b84c3',
                  'AutoGrid 4 -- computes the affinity maps ADFR, AGFR and AutoDock dock into',
                  'AutoGrid 4', ['GPL-2.0.txt'], []),
    # 32-bit i386, statically linked, from 2013. It runs on x86-64 Linux through the kernel's
    # ia32 emulation, which is normally on but is not guaranteed -- test before trusting it on
    # a new cluster. That, and twelve years of fixes, is the argument for the 64-bit rebuild
    # from v4.15 the distribution plan calls for; this wheel mirrors what the suite ships
    # today so that nothing changes, and the rebuild gets its own version AND its own
    # protonation parity gate, because it changes answers.
    # The x86-64 build that ships inside MGLTools2-1.1, mirrored byte for byte rather
    # than rebuilt, so this wheel carries the same program the lab already distributes.
    # 4.2.6 is what the executable reports and what ADStudio's autodock4.toml requires.
    #
    # No vendored libgomp, unlike autogrid4: this build has OpenMP OFF (_OPENMP: no) and
    # links only libstdc++, libm, libgcc_s and libc. That is also why it needs no
    # `sudo apt-get install libgomp1` on a cloud image.
    'autodock4': ('4.2.6', 'autodock4',
                  '6dad50cb0ae291a824dc23d98b242f6243e6e101cc2a8350940897ec08890818',
                  'AutoDock 4.2.6 -- Lamarckian genetic algorithm docking into precomputed maps',
                  'notices/autodock4.md', ['GPL-2.0.txt'], []),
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
HOLD = set()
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
                    # field) ships, the tests' Data (12 MB of PDB files) does not. GUI and
                    # PmvInterface are the Qt line, which is legacy and never ported.
                    # AGFR is the `agfr` package's source, kept in this repository since
                    # 0.0.26; it is built from there and must not ride along here.
                    'adfr': {'tests', 'GUI', 'PmvInterface', 'AGFR'},
                    # AGFR/tests/Data is the 12 MB of PDB files above, moved with AGFR.
                    'agfr': {'tests'}}
#: Single files left out of one package's tree, as paths relative to its root. The file
#: stays in the repository; the wheel does not carry it.
#:
#: utils/fixMaps.py is the one headless module in ADFR, AutoSite and ADCP that imports
#: `mslib`, and nothing imports IT: no reference anywhere but its own text. Shipping it
#: made MSMS -- closed source -- a declared dependency of a docking engine for the sake of
#: a file no code path reaches. A path named here that is not in the tree FAILS the build:
#: if the file is renamed, this must not quietly start shipping it again.
OMIT_FILES = {'adfr': ['utils/fixMaps.py']}
STRIP = shutil.which('x86_64-conda-linux-gnu-strip') or 'strip'


#: Packages a DOCKING install must never pull in, and the ones that are a docking install.
#:
#: `pip install sanlab_adfr` and `pip install sanlab_adcp` are what goes to a compute host,
#: and until adfr 0.0.26 they carried the target builder with them -- AGFR, AutoSite,
#: AutoGrid 4, reduce and its 39 MB dictionary, and MSMS, which is closed source. That is
#: the property that rots silently: one dependency added to adfr for a convenience, and
#: every compute host carries it again, with every test still green. So it is checked over
#: the graph these tables declare, on every run, and a build that would bring any of them
#: back FAILS before a wheel is written.
DOCKING = {'adfr', 'adcp'}
PREPARATION_ONLY = {'agfr', 'autosite', 'mslib', 'msms', 'autogrid4', 'reduce', 'reduce_data'}
#: And the other way: preparing a target needs no docking engine. agfr and autosite must
#: not pull in adfr or adcp -- a machine that only builds targets carries no engine, and
#: AGFR depending on ADFR is what kept the two in one package for years.
PREPARATION = {'agfr', 'autosite'}


def lab_requires(name):
    """The lab packages `name` declares as dependencies, by their keys in these tables."""
    if name in PACKAGES:
        deps = PACKAGES[name][4]
    elif name in BINARIES:
        deps = BINARIES[name][6]
    else:
        return set()
    bare = (re.split(r'[<>=!~\[; ]', d, 1)[0].strip() for d in deps)
    return {b[len(PREFIX):] for b in bare if b.startswith(PREFIX)}


def check_closures():
    def check(tops, forbidden, why):
        for top in sorted(tops):
            # top is seen from the start: agfr and autosite require each other, and
            # reaching top again must not overwrite via[top], or path() never ends.
            seen, todo, via = {top}, [top], {top: None}
            while todo:
                n = todo.pop()
                for d in lab_requires(n) - seen:
                    seen.add(d)
                    via[d] = n
                    todo.append(d)
            bad = sorted((seen - {top}) & forbidden)
            if bad:
                def path(n):
                    return n if via[n] is None else path(via[n]) + ' -> ' + n
                raise SystemExit('`pip install %s%s` would install %s, %s: %s'
                                 % (PREFIX, top, ', '.join(PREFIX + b for b in bad), why,
                                    '; '.join(path(b) for b in bad)))
    check(DOCKING, PREPARATION_ONLY, 'which a docking never runs')
    # adcp required adfr until 1.1.post1, for 70 lines of pose clustering: a peptide host
    # got a second engine, and through adfr 0.0.25 the whole target builder with it.
    check(DOCKING, DOCKING, 'and one docking engine needs no other')
    check(PREPARATION, DOCKING, 'and preparing a target runs no docking engine')


def run(cmd, cwd=None, env=None):
    print('+', ' '.join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True, env=env)


def copy_tree(src, dst, skip=(), omit=()):
    omit = {os.path.normpath(o) for o in omit}
    gone = sorted(o for o in omit if not os.path.isfile(os.path.join(src, o)))
    if gone:
        raise SystemExit('%s: OMIT_FILES names %s, which is not there; renamed? '
                         'It would ship under its new name.' % (src, ', '.join(gone)))
    for d, dirs, files in os.walk(src, followlinks=True):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and x not in skip]
        rel = os.path.relpath(d, src)
        for f in files:
            if any(fnmatch.fnmatch(f, p) for p in SKIP_FILES):
                continue
            if os.path.normpath(os.path.join(rel, f)) in omit:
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
              SKIP_PER_PACKAGE.get(name, ()), OMIT_FILES.get(name, ()))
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


# --------------------------------------------------- vendored shared libraries
def _readelf(args, path):
    res = subprocess.run(['readelf'] + args + [path], capture_output=True, text=True)
    if res.returncode != 0:
        raise SystemExit('readelf %s failed on %s:\n%s' % (' '.join(args), path, res.stderr))
    return res.stdout


def _rpath_of(binary):
    out, found = _readelf(['-d'], binary), []
    for line in out.splitlines():
        m = re.search(r'\((?:RPATH|RUNPATH)\).*\[([^\]]*)\]', line)
        if m:
            found.extend(m.group(1).split(':'))
    return found


def _needed_versions(binary, soname):
    """The symbol-version tags `binary` requires FROM `soname` (.gnu.version_r)."""
    want, current = set(), None
    for line in _readelf(['-V'], binary).splitlines():
        m = re.search(r'File:\s*(\S+)', line)
        if m:
            current = m.group(1)
            continue
        m = re.search(r'Name:\s*(\S+)', line)
        if m and current == soname:
            want.add(m.group(1))
    return want


def _defined_versions(lib):
    """The symbol-version tags `lib` DEFINES (.gnu.version_d)."""
    have, in_defs = set(), False
    for line in _readelf(['-V'], lib).splitlines():
        # readelf capitalises these headers. Matching case-sensitively on the
        # lower-case spelling is how this silently found nothing and reported a
        # perfectly good libgomp as missing every symbol it defines.
        low = line.lower()
        if 'version definition section' in low:
            in_defs = True
            continue
        if 'version needs section' in low or 'version symbols section' in low:
            in_defs = False
            continue
        if in_defs:
            for m in re.finditer(r'Name:\s*(\S+)', line):
                have.add(m.group(1))
    return have


def _max_glibc(lib):
    out = subprocess.run(['objdump', '-T', lib], capture_output=True, text=True).stdout
    best = (0, 0)
    for m in re.finditer(r'GLIBC_(\d+)\.(\d+)', out):
        best = max(best, (int(m.group(1)), int(m.group(2))))
    return best


def _tag_floor(plat):
    """The glibc a `manylinux_X_Y` tag promises to run on."""
    m = re.search(r'manylinux_(\d+)_(\d+)_', plat)
    if m:
        return (int(m.group(1)), int(m.group(2)))
    return {'manylinux2014': (2, 17), 'manylinux2010': (2, 12),
            'manylinux1': (2, 5)}.get(plat.split('_x86')[0])


def check_vendored(binary_path, lib_path, soname, plat):
    """Three things, before a byte is written. A wheel that fails any is not built.

    1. The executable's RPATH really does reach the directory being filled. Without
       this the library ships and is never found, which looks exactly like not
       shipping it -- except it is 1.6 MB heavier and harder to diagnose.
    2. Every symbol version the executable needs from this soname is DEFINED by the
       library about to be shipped. An older libgomp satisfies the link and then
       fails at run time on a missing version, which is worse than failing now.
    3. The library's own highest GLIBC requirement is within what the wheel's
       platform tag promises. This is the check that decides WHICH libgomp: Ubuntu
       22.04's needs GLIBC_2.34 and would silently turn a manylinux_2_17 wheel into a
       lie; conda-forge's needs 2.17 and keeps the tag true.
    """
    rpaths = _rpath_of(binary_path)
    if not any(r.rstrip('/').endswith('../lib') or r.rstrip('/').endswith('/lib')
               for r in rpaths):
        raise SystemExit(
            '%s: RPATH is %r, which does not reach the lib/ directory this would fill.\n'
            'Shipping %s there would add weight and change nothing.'
            % (os.path.basename(binary_path), rpaths, soname))
    want = _needed_versions(binary_path, soname)
    have = _defined_versions(lib_path)
    missing = sorted(want - have)
    if missing:
        raise SystemExit(
            '%s needs %s from %s and this copy does not define them.\n'
            'It would link and then die at run time on a missing symbol version.'
            % (os.path.basename(binary_path), ', '.join(missing), soname))
    floor = _tag_floor(plat)
    needs = _max_glibc(lib_path)
    if floor and needs > floor:
        raise SystemExit(
            '%s requires GLIBC_%d.%d but the wheel is tagged %s, which promises '
            'GLIBC_%d.%d.\nShipping it would make the tag a lie: pip would install '
            'this on a machine it cannot run on.'
            % (soname, needs[0], needs[1], plat, floor[0], floor[1]))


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

    # Shared libraries that travel with the executable. Verified by digest like the
    # executable itself, then by the three ELF checks, then copied -- in that order,
    # so nothing is written on the strength of a filename.
    libs, lib_notices, lib_licences = [], [], []
    plat = 'any' if name in BIN_PLAT_ANY else BIN_PLAT
    for soname, lib_digest, lib_notice, lib_extra in VENDORED_LIBS.get(name, []):
        lib_src = os.path.join(BINDIR, soname)
        if not os.path.isfile(lib_src):
            raise SystemExit('%s: no %s in %s -- see binaries/README.md'
                             % (name, soname, BINDIR))
        lib_got = hashlib.sha256(open(lib_src, 'rb').read()).hexdigest()
        if lib_got != lib_digest:
            raise SystemExit(
                '%s: %s is not the recorded library\n  expected %s\n  got      %s\n'
                'A different library is a different tool, and this one decides whether '
                'the wheel runs at all. Update VENDORED_LIBS deliberately.'
                % (name, soname, lib_digest, lib_got))
        check_vendored(os.path.join(B, 'bin_scripts', binary), lib_src, soname, plat)
        os.makedirs(os.path.join(B, 'lib_shared'), exist_ok=True)
        shutil.copy2(lib_src, os.path.join(B, 'lib_shared', soname))
        libs.append(soname)
        lib_notices.append(notice_section(lib_notice))
        lib_licences.extend(lib_extra)
    # data_files into 'bin', not scripts=. setuptools' build_scripts reads every script to
    # rewrite its shebang and dies on an ELF file with "invalid or missing encoding
    # declaration". ADFR's own setup.py already does it this way for these same two
    # binaries, which is why its wheel has them under .data/data/bin/.
    # Either way they land in <prefix>/bin, which is where ADFR's findBinary() looks
    # ($ADS_ROOT/bin) and where a shell finds them. No console_scripts shim: a Python
    # wrapper around a binary adds an interpreter start to every call.
    notices = '# Third-party notices\n\n' + notice_section(notice)
    for extra_notice in lib_notices:
        notices += '\n' + extra_notice
    open(os.path.join(B, 'THIRD_PARTY_NOTICES.md'), 'w').write(notices)
    lic = ['THIRD_PARTY_NOTICES.md']
    for f in list(extra) + lib_licences:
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
        # `packages = []` says what is true -- this wheel carries no Python at all,
        # only data_files -- and stops setuptools guessing. Its flat-layout
        # auto-discovery refuses outright once there are two top-level directories
        # ("Multiple top-level packages discovered: ['lib_shared', 'bin_scripts']"),
        # which is what adding a vendored library does. It had been getting away with
        # one directory by accident.
        '[tool.setuptools]\npackages = []\nlicense-files = [%s]\n'
        % (PREFIX, name, version, summary, BIN_REQUIRES_PYTHON,
           ', '.join('"%s"' % x for x in deps),
           ', '.join('"%s"' % f for f in lic)))
    # data_files into "lib" as well as "bin", so the library lands at <prefix>/lib --
    # which is where the executable's own RPATH of $ORIGIN/../lib already looks from
    # <prefix>/bin. Checked above rather than assumed.
    data_files = '("bin", ["bin_scripts/%s"])' % binary
    if libs:
        data_files += ', ("lib", [%s])' % ', '.join(
            '"lib_shared/%s"' % l for l in libs)
    open(os.path.join(B, 'setup.py'), 'w').write(
        'from setuptools import setup\n'
        'setup(data_files=[%s])\n' % data_files)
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


#: What auditwheel repairs a THIRD_PARTY build to. Not DEFAULT_PLAT: ParmEd's own C++
#: carries GLIBCXX_3.4.21, above manylinux2014's 3.4.19 ceiling, so a repair to
#: manylinux2014 fails outright with "too-recent versioned symbols". 2_24 is what
#: auditwheel reports this source actually needs, and it is still older than ADFRcc's.
THIRD_PARTY_PLAT = 'manylinux_2_24_x86_64'


def build_third_party(name, out):
    """A wheel of an UNMODIFIED upstream sdist, for a project that ships none.

    Built for the interpreter running this script, like every other compiled package
    here, so the full set is one run per Python version.

    Nothing is patched and nothing is renamed -- see THIRD_PARTY for why the name keeps
    its own spelling. `--no-binary :all:` is what forces a build from source even on a
    machine where pip would happily take a cached wheel, so what lands here is always
    built against this interpreter rather than copied from somewhere.
    """
    version, _why = THIRD_PARTY[name]
    B = os.path.join(W, 'thirdparty', name)
    shutil.rmtree(B, ignore_errors=True)
    os.makedirs(B)
    run([sys.executable, '-m', 'pip', 'wheel', '%s==%s' % (name, version),
         '--no-deps', '--no-binary', ':all:', '-w', B])
    whl = glob.glob(os.path.join(B, '*.whl'))
    assert len(whl) == 1, whl
    if whl[0].endswith('-none-any.whl'):
        # Pure Python after all: nothing to repair, and nothing that needed building.
        # Worth saying rather than silently shipping, because the entry's whole
        # justification is that the project has a compiled extension.
        raise SystemExit('%s built as py3-none-any; it needs no wheel from us. '
                         'Remove it from THIRD_PARTY.' % name)
    run([sys.executable, '-m', 'auditwheel', 'repair', '--only-plat',
         '--plat', THIRD_PARTY_PLAT, '-w', out, whl[0]])

if __name__ == '__main__':
    check_closures()
    out = os.path.abspath(sys.argv[1])
    os.makedirs(out, exist_ok=True)
    # A bare run builds PACKAGES only. BINARIES, DATASETS and THIRD_PARTY are
    # named explicitly: they change on their own schedule, not on the lab's.
    for n in sys.argv[2:] or [k for k in PACKAGES if k not in HOLD]:
        if n in DATASETS:
            build_dataset(n, out)
        elif n in BINARIES:
            build_binary(n, out)
        elif n in THIRD_PARTY:
            build_third_party(n, out)
        else:
            build(n, out)
    # A wheel still tagged plain linux_x86_64 is one auditwheel did not repair. pip on most
    # hosts ignores that tag, so it would sit in the release folder looking like a build and
    # install nowhere -- and a folder uploaded wholesale would carry it to the index. One
    # appeared here after a failed repair, so the check is cheap insurance, not theory.
    stray = sorted(os.path.basename(w) for w in glob.glob(os.path.join(out, '*-linux_x86_64.whl')))
    if stray:
        raise SystemExit('unrepaired wheels left in %s: %s' % (out, ', '.join(stray)))
