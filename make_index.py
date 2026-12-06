#!/usr/bin/env python3
"""Write a PEP 503 "simple" pip index for the files of one GitHub release.

    python3 make_index.py <files-dir> [--index py37] [--release adcp-pip-py37]
    python3 make_index.py <files-dir> --index py3 --release adcp-pip-py3

<files-dir> holds the release's files (to compute their sha256). The index pages link each
file to its download URL on github.com/sannerlab/downloads, so this repo holds only HTML.
To add or update a package: upload the file to the release, download the release's files
(gh release download adcp-pip-py37 -R sannerlab/downloads -D files/), rerun, commit, push.
Wheels may be pure (py3-none-any) or built for one CPython (cp312-cp312-manylinux...).
"""
import argparse, hashlib, html, re
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument("files")
p.add_argument("--index", default="py37")
p.add_argument("--release", default="adcp-pip-py37")
a = p.parse_args()
base = f"https://github.com/sannerlab/downloads/releases/download/{a.release}/"

#: Files on the release that this index does NOT offer. A release asset is the archive; the
#: index is what pip reads, so withdrawing a bad build means taking it out of the index, not
#: deleting the bytes -- the bytes are how you later work out what someone installed.
#: Keep the reason with the filename, or the next person regenerating the index puts it back.
EXCLUDE = {
    # Built without Support/version.py, which ADFR imports in three places. agfr dies on it
    # and, because runAGFR.py swallows the exception, exits 0 having written nothing.
    # Superseded by 0.0.4 the same day; published 2026-12-01, withdrawn 2026-12-01.
    "sanlab_support-0.0.3-py3-none-any.whl",
    # ADFR/utils/ADprep.py called OBAtom.IsHydrogen and its siblings, which Open Babel 3
    # removed, so every receptor failed with AttributeError (agfr, and ADapt's save).
    # Superseded by 0.0.25.post1 (ADFR py3 commit 2031523); withdrawn 2026-12-06.
    "sanlab_adfr-0.0.25-py3-none-any.whl",
    # Shipped without adapt/static/: ADapt served its page and died on the first GET
    # (FileNotFoundError: adapt/static/app.css). Superseded by 0.1.1.post1; withdrawn
    # 2026-12-06.
    "sanlab_adapt-0.1.1-py3-none-any.whl",
    # Works, but was built from a working tree holding uncommitted changes (embed=1,
    # api/buttons, chain focus, fit button), so it is not v0.1.1 (commit 0f95ec0, the
    # version the JCIM paper cites) and records no commit. Superseded by 0.1.2, built
    # from tag v0.1.2 (f532b98); withdrawn 2026-12-06.
    "sanlab_adapt-0.1.1.post1-py3-none-any.whl",
}

def project_of(filename: str) -> str:
    """The PEP 503 normalised project name a release file belongs to.

    Split on "-" by the filename spec, NOT matched with a regex. The regex this
    replaces was `(.+?)-\d[^-]*(-(?:py|cp)\d.*\.whl|...)$`, and a PEP 427
    BUILD TAG defeated it: `sanlab_autogrid4-4.2.7-1-py3-none-...whl` has a
    lazy first group that can stop at `sanlab_autogrid4-4.2.7`, leaving `1` to
    play the part of the version. The index then gained a project called
    `sanlab-autogrid4-4-2-7`, which pip never asks for, and said "2 projects,
    3 files" without a word of complaint.

    That is the dangerous shape for this script: it does not publish a broken
    package, it publishes a package nobody can find, and the only symptom is
    pip resolving the OLDER wheel as though the new one had never been built.
    So this parses by the spec and raises on anything it does not recognise --
    a loud stop beats a quiet wrong name, because the quiet one is only
    discovered by someone wondering why their fix did not take.

    A wheel is `{name}-{version}(-{build})?-{python}-{abi}-{platform}.whl`:
    five or six "-" separated fields, with the optional build tag third and
    required to start with a digit. An sdist is `{name}-{version}.tar.gz`,
    where the version is everything after the LAST "-" (a name may contain
    one; a version may not).
    """
    if filename.endswith(".whl"):
        parts = filename[: -len(".whl")].split("-")
        if len(parts) == 6:
            if not parts[2][:1].isdigit():
                raise SystemExit(
                    f"{filename}: 6 fields but the third is not a build tag")
        elif len(parts) != 5:
            raise SystemExit(
                f"{filename}: a wheel name has 5 fields, or 6 with a build "
                f"tag; this has {len(parts)}")
        dist = parts[0]
    elif filename.endswith((".tar.gz", ".zip")):
        stem = filename[: -len(".tar.gz")] if filename.endswith(".tar.gz") \
            else filename[: -len(".zip")]
        dist, sep, version = stem.rpartition("-")
        if not sep or not version[:1].isdigit():
            raise SystemExit(f"{filename}: cannot see a version in this sdist name")
    else:
        raise SystemExit(f"not a package file: {filename}")
    return re.sub(r"[-_.]+", "-", dist).lower()   # PEP 503 normalised


projects = {}
for f in sorted(Path(a.files).iterdir()):
    if f.name in EXCLUDE:
        print(f"excluded: {f.name}")
        continue
    name = project_of(f.name)
    projects.setdefault(name, []).append(
        (f.name, hashlib.sha256(f.read_bytes()).hexdigest()))

def page(title, body):
    return (f'<!DOCTYPE html>\n<html><head><meta name="pypi:repository-version" content="1.0">'
            f"<title>{html.escape(title)}</title></head>\n<body>\n{body}</body></html>\n")

out = Path(a.index)
out.mkdir(exist_ok=True)
(out / "index.html").write_text(page(f"Sanner Lab pip index ({a.index})", "".join(
    f'<a href="{n}/">{n}</a><br>\n' for n in sorted(projects))))
for n, files in projects.items():
    (out / n).mkdir(exist_ok=True)
    (out / n / "index.html").write_text(page(f"Links for {n}", "".join(
        f'<a href="{base}{fn}#sha256={h}">{html.escape(fn)}</a><br>\n' for fn, h in files)))
print(f"{a.index}: {len(projects)} projects, {sum(map(len, projects.values()))} files")
