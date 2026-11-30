"""Which suite files prepare_ligand actually executes, line by line.

    python trace_prepare_ligand.py <site-packages> <prepare_ligand4.py> -l in.pdb -o out.pdbqt

Run it with the suite's own interpreter (no PYTHONPATH, the env's bin first on PATH, as
engines/toolenv.py does). Writes hits.json: {source file: lines executed}.

An import walk says prepare_ligand reaches 39 lab files. This says which of them run, and how
much of each -- the number that decides whether extracting this tool is a week or a quarter.
Run it over several ligands and take the union: aspirin exercises less than imatinib, and a
molecule with no rotatable bonds never builds a torsion tree at all.
"""
import os, sys, runpy, collections
SP = sys.argv[1]; script = sys.argv[2]; args = sys.argv[3:]
hit = collections.defaultdict(set)
def tracer(frame, event, arg):
    if event == 'line':
        f = frame.f_code.co_filename
        if f.startswith(SP):
            hit[f].add(frame.f_lineno)
    return tracer
sys.argv = [script] + args
sys.settrace(tracer)
try:
    runpy.run_path(script, run_name='__main__')
except SystemExit:
    pass
finally:
    sys.settrace(None)
import json
json.dump({k: len(v) for k, v in hit.items()}, open('hits.json', 'w'))
