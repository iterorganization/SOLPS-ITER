"""The service module builds its application at the first use, never at
the import.  A start by hand imports the module and then runs its
command, so one application per process means one missing-index
message, not two."""

import subprocess
import sys

CODE = (
    "import askthedocs.service\n"
    "print('IMPORTED', flush=True)\n"
    "first = askthedocs.service.app\n"
    "print('APP', type(first).__name__, first is askthedocs.service.app, "
    "flush=True)\n"
)


def test_the_application_is_built_at_the_first_use_and_once():
    # This test's home holds no index and its folder holds no store, so
    # the application is built with the store marked missing and the
    # warning reaches stderr through the last-resort handler.  Both
    # streams are merged, so the order of the lines is the order of the
    # events.
    done = subprocess.run([sys.executable, "-c", CODE],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, timeout=120)
    out = done.stdout
    assert done.returncode == 0, out
    before, marker, after = out.partition("IMPORTED")
    assert marker, out
    assert "no chunk store" not in before, out
    assert out.count("no chunk store found") == 1, out
    assert "APP FastAPI True" in after, out
