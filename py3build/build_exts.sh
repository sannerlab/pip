#!/bin/bash
# Build the compiled extensions of bhtree, prody (fork), mslib (on MSMS 1.4.5) and UTpackages for one
# Python, into a clean tree per interpreter:   build_exts.sh ENV_DIR   ->  work/cpXY/...
# Run it in a folder holding clones of bhtreeDIST, prodyDIST, mslib (the MSMS library), mslibDIST,
# UTpackagesDIST and ADFRcc-py3, or set PY3BUILD_ROOT to that folder. All on `main`, which IS
# the Python 3.10+ line, except mslib (master) and ADFRcc-py3 (branch py3, not yet merged:
# it is built and parity-checked on 3.11 only, and its manylinux question is open).
# ENV_DIR is a conda env (conda-forge) with python=3.X, "numpy>=2", swig, gxx_linux-64=12,
# gcc_linux-64=12, sysroot_linux-64=2.17, libgl-devel, libglu, nlopt, patchelf, python-build
# (+ pip auditwheel), and a separate GCC 10 toolchain env for ADFRcc alone:
#   micromamba create -p env-gcc10 -c conda-forge gxx_linux-64=10 gcc_linux-64=10 sysroot_linux-64=2.17
set -euo pipefail
E=$(cd "$1" && pwd)
H=$(cd "${PY3BUILD_ROOT:-$PWD}" && pwd)
export PATH=$E/bin:$PATH PYTHONNOUSERSITE=1
TAG=$(python -c 'import sys; print("cp%d%d" % sys.version_info[:2])')
W=$H/work/$TAG
CC_=x86_64-conda-linux-gnu-gcc CXX_=x86_64-conda-linux-gnu-g++
mkdir -p "$W"
stage() { rm -rf "$W/$2" && mkdir -p "$W/$2" && (cd "$H/$1" && tar -c --exclude=.git .) | tar -x -C "$W/$2"; }
cbuild() { (cd "$1" && CC=$CC_ CXX=$CXX_ LDSHARED="$CC_ -shared" python setup.py build_ext --inplace > build.log 2>&1) || { tail -20 "$1/build.log"; exit 1; }; }
# libstdc++ and libgcc linked statically: the conda GCC 12 runtime is newer than manylinux2014 allows
cxxbuild() { (cd "$1" && CC=$CXX_ CXX=$CXX_ LDSHARED="$CXX_ -shared -static-libstdc++ -static-libgcc" LDCXXSHARED="$CXX_ -shared -static-libstdc++ -static-libgcc" python setup.py build_ext --inplace > build.log 2>&1) || { tail -20 "$1/build.log"; exit 1; }; }

echo "== $TAG: bhtree";   stage bhtreeDIST bhtree; cbuild "$W/bhtree"
echo "== $TAG: prody";    stage prodyDIST prody;   cbuild "$W/prody"
echo "== $TAG: MSMS 1.4.5 library"
if [ ! -f "$H/work/msmslib/x86_64Linux2/libmsms1.4.5.a" ]; then
    rm -rf "$H/work/msmslib" && mkdir -p "$H/work/msmslib" && (cd "$H/mslib" && tar -c --exclude=.git .) | tar -x -C "$H/work/msmslib"
    make -C "$H/work/msmslib/x86_64Linux2" CC=$CC_ AR=x86_64-conda-linux-gnu-ar libmsms1.4.5.a > "$H/work/msmslib/make.log" 2>&1
fi
echo "== $TAG: mslib";    stage mslibDIST mslib
(cd "$W/mslib" && MSMS_SRC=$H/work/msmslib/src/lib MSMS_LIBDIR=$H/work/msmslib/x86_64Linux2 \
    CC=$CC_ LDSHARED="$CC_ -shared" python setup.py build_ext --inplace > build.log 2>&1) || { tail -20 "$W/mslib/build.log"; exit 1; }
# ADFRcc links nlopt (conda-forge `nlopt` in the build env) and uses iostreams, so it is
# built WITHOUT -static-libstdc++: with it, the extension segfaults inside
# std::ostream::_M_insert<long> the first time ADFR::stringKey() formats a math-table key,
# because the statically linked libstdc++'s locale facets are not the ones the process is
# using. Everything that scores crashes; everything that only reads arrays passes, which is
# why it looks like a working build until you score something.
# ...and with GCC 10, not the GCC 12 the others use. GCC 11+ emits a call to
# std::__throw_bad_array_new_length() as the overflow check for `new T[n]`; that one symbol is
# versioned GLIBCXX_3.4.29 and drags the whole wheel up to manylinux_2_34 (Rocky 9, Ubuntu
# 22.04+). GCC 10 does not emit it, and the ceiling falls to GLIBCXX_3.4.21 -- the C++11 string
# ABI, which is not removable -- making the wheel manylinux_2_24. The scores are identical
# between the two compilers and to the 3.7 build: adfrcc_parity.py, 105 keys, 0 differ.
ADFRCC_CXX=${ADFRCC_CXX:-$H/env-gcc10/bin/x86_64-conda-linux-gnu-g++}
echo "== $TAG: ADFRcc";   stage ADFRcc-py3 adfrcc
(cd "$W/adfrcc" && CC=$ADFRCC_CXX CXX=$ADFRCC_CXX LDSHARED="$ADFRCC_CXX -shared" \
    LDCXXSHARED="$ADFRCC_CXX -shared" CONDA_PREFIX=$E python setup.py build_ext --inplace \
    > build.log 2>&1) || { tail -20 "$W/adfrcc/build.log"; exit 1; }

echo "== $TAG: UTpackages"; stage UTpackagesDIST ut
for s in UTblur UTisocontour UTmesh UTsdf UTmolderivatives UTvolrend; do cxxbuild "$W/ut/${s}DIST"; done
rm -rf "$W/utpkg" && mkdir -p "$W/utpkg" && cp -r "$W/ut/UTpackages" "$W/utpkg/"
for d in blur isocontour mesh molderivatives sdf volrend; do cp -r "$W/ut/UT${d}DIST/UT${d}" "$W/utpkg/UTpackages/"; done
find "$W" -name "*$(python -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')" -path "*/bhtree/bhtree/*" -o -name "*.so" -path "*/prody/prody/*" -o -name "*.so" -path "*/mslib/mslib/*" -o -name "*.so" -path "*/utpkg/*" | sed "s|$W/||" | sort
