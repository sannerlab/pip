"""What changes when reduce 3.23 becomes reduce 4.15, measured on real receptors.

    python3 reduce_parity.py out.npz --reduce <path> --dict <path> [--pdbs DIR]

Writes every number to an .npz; `adfrcc_parity_cmp.py` compares two of them.

This gate is a different shape from the others here, and the difference is the point.
The ADFRcc and ADFR harnesses ask "did I change anything?", because porting should change
nothing. **This one expects differences**: 3.23 is from May 2013 and 4.15 from April 2025,
and twelve years of fixes to hydrogen placement are the reason to move, not a problem with
moving. So it does not pass or fail. It says *what* changed and *where*, so that a human can
decide whether each difference is a fix or a regression -- and so that whoever meets a
docking score that moved can find out why.

Why it matters at all: `MolKit2.protonate` and `ADFR/recFromPDB.py` run reduce on the
receptor before AGFR computes maps. A hydrogen in a different place is a different map is a
different score. A protonation change IS a scoring change.

The two variables are separated on purpose. The binary and the hetero-group dictionary moved
together -- 3.23 ships a 39 MB dictionary, 4.15's upstream one is 66 MB -- so running each
binary with its own dictionary measures both at once and tells you nothing about either.
Pass `--dict` explicitly and run the matrix you want.

What is compared, per receptor:
  <pdb>_n_atoms      how many atoms came out
  <pdb>_n_hydrogens  how many of them are hydrogens
  <pdb>_n_only_a     atoms this run produced and the other did not (filled by the compare)
  <pdb>_coords       every atom's coordinates, ordered by a key that does not depend on
                     the order reduce wrote them: (chain, resSeq, iCode, resName, name, altLoc)
  <pdb>_n_flips      USER MOD records reporting a flipped amide or histidine

Atoms are matched by name rather than by position in the file, because reduce renumbers and
reorders freely, and a comparison that trusted file order would report every line as changed.
"""
import argparse
import os
import subprocess
import sys

import numpy


def run_reduce(binary, dictionary, pdb, timeout=600):
    """`-build -DB <dict> -` is how ADFR/recFromPDB.py:1772 invokes it: build hydrogens,
    name the dictionary explicitly, read the structure on stdin."""
    with open(pdb, 'rb') as f:
        data = f.read()
    p = subprocess.run([binary, '-build', '-DB', dictionary, '-'], input=data,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    return p.stdout.decode('utf-8', 'replace'), p.stderr.decode('utf-8', 'replace')


def parse(out):
    """Return {key: (x, y, z)} plus the flip count. The key is everything that identifies
    an atom independently of where reduce chose to write it."""
    atoms, flips = {}, 0
    for line in out.splitlines():
        if line.startswith('USER  MOD') and ('FLIP' in line):
            flips += 1
        elif line.startswith(('ATOM  ', 'HETATM')):
            key = (line[21], line[22:26].strip(), line[26], line[17:20].strip(),
                   line[12:16].strip(), line[16])
            try:
                atoms[key] = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            except ValueError:
                continue
    return atoms, flips


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    ap.add_argument('--reduce', required=True)
    ap.add_argument('--dict', required=True)
    ap.add_argument('--pdbs', default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'ADFR', 'tests', 'Data'))
    a = ap.parse_args()

    pdbs = sorted(f for f in os.listdir(a.pdbs) if f.endswith('.pdb'))
    if not pdbs:
        sys.exit('no .pdb files in %s' % a.pdbs)
    res, keys = {}, {}
    for f in pdbs:
        name = os.path.splitext(f)[0]
        print('%s ...' % name, end=' ', flush=True)
        try:
            out, err = run_reduce(a.reduce, a.dict, os.path.join(a.pdbs, f))
        except subprocess.TimeoutExpired:
            print('TIMEOUT')
            continue
        atoms, flips = parse(out)
        if not atoms:
            print('no atoms out -- %s' % err.strip().splitlines()[-1:] or 'no message')
            continue
        order = sorted(atoms)
        keys[name] = order
        res[name + '_n_atoms'] = numpy.array([len(atoms)])
        res[name + '_n_hydrogens'] = numpy.array(
            [sum(1 for k in order if k[4].startswith('H') or k[4][:1].isdigit() and 'H' in k[4])])
        res[name + '_n_flips'] = numpy.array([flips])
        res[name + '_coords'] = numpy.array([atoms[k] for k in order])
        print('%d atoms, %d flips' % (len(atoms), flips))
    # The atom keys themselves, so a compare can say WHICH atoms one run has and the other
    # does not -- a count alone cannot, and that is the interesting part of this comparison.
    res['_keys'] = numpy.array(
        [name + '\t' + '|'.join(','.join(k) for k in order) for name, order in keys.items()],
        dtype=object)
    numpy.savez(a.out, **res)
    print('%d measurements -> %s' % (len(res) - 1, a.out))


if __name__ == '__main__':
    main()
