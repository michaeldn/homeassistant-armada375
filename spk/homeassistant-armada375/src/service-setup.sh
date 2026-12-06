PYTHON_DIR="/var/packages/python314/target/bin"
PATH="${SYNOPKG_PKGDEST}/env/bin:${PYTHON_DIR}:${PATH}"
SVC_WRITE_PID=y
SVC_BACKGROUND=y
SVC_CWD="${SYNOPKG_PKGVAR}"
HOME="${SYNOPKG_PKGVAR}"
SERVICE_COMMAND="${SYNOPKG_PKGDEST}/env/bin/python ${SYNOPKG_PKGDEST}/share/run-services.py"

service_postinst ()
{
    local python="${PYTHON_DIR}/python3.14"
    local bundle="${SYNOPKG_PKGDEST}/share/bundle"
    local envdir="${SYNOPKG_PKGDEST}/env"
    test -x "$python" || return 1
    "$python" -c 'import os,sys; assert sys.version_info[:3]==(3,14,10); assert os.uname().machine=="armv7l"; assert os.confstr("CS_GNU_LIBC_VERSION")=="glibc 2.26"' || return 1
    "$python" -m venv "$envdir" || return 1
    # Only the CI-resolved and audited wheels. Never build or use random index wheels.
    "$envdir/bin/python" -m pip install --no-index --only-binary=:all: \
       --find-links "$bundle/wheelhouse" --requirement "$bundle/install-lock.txt" || return 1
    "$envdir/bin/python" -m pip check || return 1
    "${SYNOPKG_PKGDEST}/share/matter-runtime/bin/node" --version || return 1
    "$envdir/bin/python" "${SYNOPKG_PKGDEST}/share/run-services.py" --check || return 1
    # Configuration and Matter fabric data live under the persistent package var.
    # Never import, delete, or overwrite an existing manual installation automatically.
}
