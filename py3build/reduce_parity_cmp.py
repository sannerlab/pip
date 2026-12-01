"""Compare two runs of reduce_parity.py and say what moved.

    python3 reduce_parity_cmp.py old.npz new.npz [--tol 0.1]

Unlike adfrcc_parity_cmp.py this does not exit non-zero on a difference. Differences are
expected here -- see reduce_parity.py -- so the output is a report, not a verdict.

Per receptor it prints: atoms only in one run, atoms whose position moved by more than the
tolerance, the largest move, and the flip counts. The tolerance defaults to 0.1 A, which is
well under a hydrogen bond and well over floating-point noise.
"""
import sys
import numpy

argv = sys.argv[1:]
tol = 0.1
if '--tol' in argv:
    i = argv.index('--tol'); tol = float(argv[i + 1]); del argv[i:i + 2]
a, b = (numpy.load(x, allow_pickle=True) for x in argv[:2])

def keymap(z):
    out = {}
    for row in z['_keys']:
        name, rest = str(row).split('\t', 1)
        out[name] = [tuple(k.split(',')) for k in rest.split('|')]
    return out

ka, kb = keymap(a), keymap(b)
print('%-7s %7s %7s  %8s %8s  %9s %9s  %7s' %
      ('pdb', 'atomsA', 'atomsB', 'onlyA', 'onlyB', 'moved', 'max move', 'flips'))
tot_moved = tot_only = 0
for name in sorted(set(ka) & set(kb)):
    sa, sb = set(ka[name]), set(kb[name])
    only_a, only_b = sa - sb, sb - sa
    pa = dict(zip(ka[name], a[name + '_coords']))
    pb = dict(zip(kb[name], b[name + '_coords']))
    shared = sorted(sa & sb)
    d = numpy.linalg.norm(numpy.array([pa[k] for k in shared]) -
                          numpy.array([pb[k] for k in shared]), axis=1) if shared else numpy.zeros(1)
    moved = int((d > tol).sum())
    tot_moved += moved
    tot_only += len(only_a) + len(only_b)
    print('%-7s %7d %7d  %8d %8d  %9d %9.3f  %3d->%-3d' %
          (name, len(sa), len(sb), len(only_a), len(only_b), moved, d.max(),
           int(a[name + '_n_flips'][0]), int(b[name + '_n_flips'][0])))
    for k in sorted(only_a)[:3]:
        print('           only in A: %s' % (' '.join(x or '.' for x in k)))
    for k in sorted(only_b)[:3]:
        print('           only in B: %s' % (' '.join(x or '.' for x in k)))
print('\n%d atoms present in one run only, %d shared atoms moved more than %.2f A'
      % (tot_only, tot_moved, tol))
