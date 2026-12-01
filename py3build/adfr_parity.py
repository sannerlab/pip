"""ADFR and AGFR run end to end, for comparison between the 3.7 line and a port.

    python3 adfr_parity.py out.npz --bin <env>/bin [--data DIR] [--only case,case]

Writes every number either program produced to an .npz; `adfrcc_parity_cmp.py` compares two
of them and reports the largest difference per key. One interpreter drives both measurements
-- the harness only ever shells out -- so it needs nothing installed in the environment under
test beyond that environment's own `agfr` and `adfr`.

Why bit-parity is the right gate here, when it was the wrong one for the PDBQT writer:
porting pure Python to a new interpreter is a change that should alter nothing, so any
difference is a port defect. (Replacing an implementation is the other case, and asks
"is the new thing correct" instead -- see ADMiral's docs/ligand-prep.md.)

And bit-parity is *available*, which was not obvious for a genetic algorithm. Measured on
2026-11-30 against the 3.7 suite, adfr 0.0.24: with `-S 42` the output PDBQT is byte-identical
across runs, and stays identical under PYTHONHASHSEED=12345 and under `-c 0` (128 cores)
against `-c 1`. So nothing in the search consumes randomness in an order that depends on set
iteration or on thread scheduling, and a difference between two environments means the port.

The cases, and what each one would catch:

  trg        `agfr` building a target. This is the AutoSite pocket detection and the grid
             box heuristics in Python, ending in ADFRcc's C++ map calculation. The maps
             themselves are already covered by adfrcc_parity.py; what is new here is
             translationPoints.npy -- the points AutoSite found, which decide where every
             docking starts. A port that shifted those would still dock, just not here.
  dock_*     `adfr` searching. The genes are the GA's state at the end, so they are the
             most sensitive thing in the file: two interpreters that disagree anywhere in
             the search disagree in the genes before they disagree in the score.

`-c 1` is deliberate even though the multi-core answer was identical: with one core the
cases are a sequence of decisions rather than a race, so a difference is reproducible and
can be bisected. `-e 50000` keeps each docking near 15 s; the gate is "the same search",
not "a good pose", and a short search exercises the same code.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

import numpy

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA = os.path.join(HERE, 'adfr_parity_data', 'trg')

#: name -> (ligand file, extra adfr arguments). The ligands ship inside ADFRcc's test data
#: and are copied into the data directory by --setup, so both environments read one copy.
CASES = {
    'dock_7tor_bfgs': ('1ppc_lig_7tor.pdbqt', ['-S', '42']),
    'dock_7tor_sw':   ('1ppc_lig_7tor.pdbqt', ['-S', '42', '-L', 'SolisWets']),
    'dock_7tor_s7':   ('1ppc_lig_7tor.pdbqt', ['-S', '7']),
    'dock_3tor_bfgs': ('1ppc_lig_3tor.pdbqt', ['-S', '42']),
    'dock_0tor_bfgs': ('1ppc_lig_0tor.pdbqt', ['-S', '42']),
}
#: Applied to every docking, before the case's own arguments -- argparse keeps the last
#: occurrence, so a case can override -n and -e by repeating them.
COMMON = ['-n', '2', '-e', '50000', '-c', '1', '-O']

#: Cases left out of a default run because the 3.7 reference cannot complete them either.
#: `-L SolisWets` dies with `AttributeError: 'GA' object has no attribute 'bfgs'` as soon as
#: the GA reaches explore(): GA.py:608 calls minimizeBFGS unconditionally, and self.bfgs is
#: built only when localSearchMode=='BFGS' (GA.py:493-500). Reproduced on 3.7, adfr 0.0.24,
#: 2026-11-30. It is a bug in ADFR, not a port defect, and a port must not be gated on it --
#: there is no reference answer to compare against, only two tracebacks. Nor is it fixed
#: here: fixing it would change behaviour this harness exists to hold still. Whoever fixes
#: it runs `--only dock_7tor_sw` in both environments to gate the fix.
#: The consequence to know: the SolisWets local search is NOT covered by this gate, in
#: ADFR or in ADFRcc (adfrcc_parity.py covers BFGSQuat, not SolisWets). ADFR's default is
#: BFGS, which is covered, so the uncovered path is one nobody can currently reach.
KNOWN_BROKEN = {'dock_7tor_sw'}


def env_for(bindir):
    """The suite's launchers are /bin/sh wrappers that exec a bare `python`, so the
    environment's own bin must come first on PATH or they exit 127; and PYTHONPATH must
    not reach them at all. Same rule as ADMiral's engines/toolenv.py, for the same reason.
    """
    e = dict(os.environ)
    e['PATH'] = os.path.abspath(bindir) + os.pathsep + e.get('PATH', '')
    for k in ('PYTHONPATH', 'PYTHONHOME', 'PYTHONSTARTUP'):
        e.pop(k, None)
    return e


def run(argv, cwd, env, produces=None):
    """Run a suite tool and insist it produced what it was asked for.

    `produces` is not belt and braces. runAGFR.py wraps the whole run in
    `except Exception as e: print(e)` and carries on to the next receptor, so a failure
    deep inside -- a missing package, a bare assert whose message is the empty string --
    reaches the shell as exit 0 with nothing written. Checking only the exit status turned
    a missing `Support` into "0 measurements" twice before this check existed.
    """
    p = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, universal_newlines=True)
    missing = [f for f in (produces or []) if not os.path.exists(os.path.join(cwd, f))]
    if p.returncode != 0 or missing:
        sys.stderr.write(p.stdout[-4000:])
        raise SystemExit('%s exited %d%s' % (
            argv[0], p.returncode,
            '' if not missing else ' and did not write ' + ', '.join(missing)))
    return p.stdout


def read_map(text):
    """An AutoGrid map is six header lines then one value per line."""
    lines = text.splitlines()
    return numpy.array([float(x) for x in lines[6:] if x.strip()])


def case_trg(res, data, bindir, keep):
    """Build the target, and record what agfr decided rather than what it printed."""
    env = env_for(bindir)
    work = tempfile.mkdtemp(prefix='adfrparity_trg_')
    for f in ('1ppc_rec.pdbqt', '1ppc_lig_7tor.pdbqt'):
        shutil.copy2(os.path.join(data, f), work)
    run(['agfr', '-r', '1ppc_rec.pdbqt', '-l', '1ppc_lig_7tor.pdbqt', '-o', 'p'], work, env,
        produces=['p.trg'])
    with zipfile.ZipFile(os.path.join(work, 'p.trg')) as z:
        names = sorted(z.namelist())
        for n in names:
            if n.endswith('.map'):
                res['trg_map_' + os.path.basename(n).split('.')[-2]] = \
                    read_map(z.read(n).decode())
            elif n.endswith('translationPoints.npy'):
                import io
                res['trg_translation_points'] = numpy.load(io.BytesIO(z.read(n)))
        # The box: six numbers that place every map. A map that agrees value for value
        # while sitting somewhere else is not the same target.
        fld = [l for l in z.read([x for x in names if x.endswith('.maps.fld')][0])
               .decode().splitlines() if l.startswith(('dim', '#SPACING', '#NELEMENTS',
                                                       '#CENTER'))]
        nums = [float(x) for l in fld for x in re.findall(r'-?\d+\.?\d*(?:[eE]-?\d+)?', l)]
        res['trg_box'] = numpy.array(nums)
    res['trg_n_maps'] = numpy.array([sum(1 for n in names if n.endswith('.map'))])
    if keep:
        print('  kept %s' % work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return work


_F = r'(-?\d+\.?\d*)'


def parse_poses(text):
    """Pull the GA's answer out of the output PDBQT: the score decomposition, the genes
    and the coordinates, per MODEL. The genes are the state the search ended in, which is
    why they are here -- they diverge before the score does.
    """
    scores, genes, coords, n = [], [], [], 0
    for line in text.splitlines():
        if line.startswith('MODEL'):
            n += 1
        elif line.startswith('USER: SCORE'):
            scores.append([float(x) for x in re.findall(_F, line)])
        elif line.startswith('USER: genes'):
            genes.extend(float(x) for x in line.split('|==|')[1].split())
        elif line.startswith(('ATOM', 'HETATM')):
            coords.append([float(line[30:38]), float(line[38:46]), float(line[46:54])])
    return (numpy.array(scores), numpy.array(genes), numpy.array(coords),
            numpy.array([n]))


def parse_clusters(text):
    """The clustering block: how the runs were grouped, and at what energy."""
    out = []
    for block in text.split('cluster ')[1:]:
        runs = re.search(r'runs (.+)', block)
        ener = re.search(r'energies (.+)', block)
        rms = re.search(r'rmsdbest (.+)', block)
        for m in (runs, ener, rms):
            if m:
                out.extend(float(x) for x in m.group(1).split())
    return numpy.array(out)


def case_dock(res, name, ligand, extra, data, bindir, keep):
    env = env_for(bindir)
    work = tempfile.mkdtemp(prefix='adfrparity_%s_' % name)
    stem = os.path.splitext(ligand)[0] + '_p'
    run(['adfr', '-l', os.path.join(data, ligand), '-t', os.path.join(data, '1ppc.trg'),
         '-J', 'p'] + COMMON + extra, work, env,
        produces=[stem + '_out.pdbqt', stem + '_summary.dlg'])
    with open(os.path.join(work, stem + '_out.pdbqt')) as f:
        s, g, c, n = parse_poses(f.read())
    res[name + '_scores'] = s
    res[name + '_genes'] = g
    res[name + '_coords'] = c
    res[name + '_nposes'] = n
    with open(os.path.join(work, stem + '_summary.dlg')) as f:
        res[name + '_clusters'] = parse_clusters(f.read())
    if keep:
        print('  kept %s' % work)
    else:
        shutil.rmtree(work, ignore_errors=True)


def setup(data, bindir):
    """Copy the 1ppc fixtures out of the ADFRcc package and build the shared target once.

    The target is built by the 3.7 line and then read by both, deliberately: `trg` is a
    separate case that checks agfr, and a docking case that built its own target would
    confound a difference in the search with a difference in the maps it searched.
    """
    env = env_for(bindir)
    src = subprocess.run(['python', '-c', 'import ADFRcc,os;print(os.path.dirname(ADFRcc.__file__))'],
                         env=env, stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
    src = os.path.join(src, 'Tests', 'Data', '1ppc')
    os.makedirs(data, exist_ok=True)
    for f in ('1ppc_rec.pdbqt', '1ppc_lig_7tor.pdbqt', '1ppc_lig_3tor.pdbqt',
              '1ppc_lig_0tor.pdbqt'):
        shutil.copy2(os.path.join(src, f), data)
    run(['agfr', '-r', '1ppc_rec.pdbqt', '-l', '1ppc_lig_7tor.pdbqt', '-o', '1ppc'], data, env,
        produces=['1ppc.trg'])
    print('fixtures and 1ppc.trg in %s' % data)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out', nargs='?', help='the .npz to write')
    ap.add_argument('--bin', required=True, help="the environment's bin directory")
    ap.add_argument('--data', default=DEFAULT_DATA)
    ap.add_argument('--only', help='comma-separated case names')
    ap.add_argument('--setup', action='store_true', help='build the fixtures, then stop')
    ap.add_argument('--keep', action='store_true', help='leave the working directories')
    a = ap.parse_args()

    if a.setup:
        return setup(a.data, a.bin)
    if not a.out:
        ap.error('an output .npz is required')
    if not os.path.isfile(os.path.join(a.data, '1ppc.trg')):
        ap.error('no fixtures in %s; run with --setup first' % a.data)

    want = (a.only.split(',') if a.only
            else ['trg'] + [c for c in CASES if c not in KNOWN_BROKEN])
    res = {}
    for name in want:
        print('%s ...' % name)
        if name == 'trg':
            case_trg(res, a.data, a.bin, a.keep)
        else:
            lig, extra = CASES[name]
            case_dock(res, name, lig, extra, a.data, a.bin, a.keep)
    numpy.savez(a.out, **res)
    print('%d measurements -> %s' % (len(res), a.out))


if __name__ == '__main__':
    main()
