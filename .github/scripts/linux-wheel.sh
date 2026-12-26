#!/bin/sh
# Runs in a manylinux_2_28 container: builds the sdist, a wheel from it and tries the wheel on the oldest glibc it claims.
# The source is in /src, Blood in /blood, and the results go to /out.
set -eu
# Clang and LLD are in the base repositories. EPEL is left out: its mirrors failing would fail the build.
dnf install -y -q --disablerepo="epel*" clang lld
export BLOOD=/blood/blood
/opt/python/cp310-cp310/bin/python -m venv /tmp/build-venv
/tmp/build-venv/bin/pip install -q build==1.6.1 zopfli==0.4.3
cp -a /src /tmp/source
(cd /tmp/source && /tmp/build-venv/bin/python -m build -o /tmp/dist .)
auditwheel repair -z 9 -w /out /tmp/dist/*.whl
/tmp/build-venv/bin/python /src/.github/scripts/squeeze.py /out/*.whl
cp /tmp/dist/*.tar.gz /out/
for python in cp310-cp310 cp314-cp314; do
    /opt/python/$python/bin/python -m venv /tmp/$python
    /tmp/$python/bin/pip install -q /out/*.whl
    /tmp/$python/bin/python /src/tests/guard.py /out/*.whl
done
