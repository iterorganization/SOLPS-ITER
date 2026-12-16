"""One sentence for a run file this reader does not know.

Six readers refuse a shape they do not know.  The ``fort.44`` reader
and the ``fort.46`` reader refuse an unknown format version.  The
``b2fgmtry``, the ``b2fplasma`` and the ``b2fstate`` reader refuse a
missing record.  The NetCDF reader refuses a missing variable.  Each
message first says what the reader expected and what the file holds.
Then each message says the same thing: where the remedy may be.
"""

NEWER_READER = ("This file was written by a version of SOLPS-ITER this "
                "reader does not know. A newer version of solps-reader "
                "may read it.")
