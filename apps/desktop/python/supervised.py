"""`recon` as a child of the desktop shell: it ends when the pipe to its parent closes."""

import sys

from recon.supervised import watch_parent

if __name__ == "__main__":
    from recon.cli import main

    watch_parent()
    raise SystemExit(main(sys.argv[1:]))
