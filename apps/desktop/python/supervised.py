"""`recon` as a child of the desktop shell: it ends when the pipe to its parent closes."""

import sys

from recon.supervised import watch_parent

if __name__ == "__main__":
    from recon.cli import main
    from recon.service.stopping import ORPHAN_GRACE_S

    watch_parent(grace_s=ORPHAN_GRACE_S)
    raise SystemExit(main(sys.argv[1:]))
