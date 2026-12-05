#!/usr/bin/env python3
"""Run AMOG as a web page:  python web.py  (--set-password, --install and --uninstall: see amog/web/service.py)"""

import sys

if __name__ == "__main__":
    from amog import launcher

    if len(sys.argv) == 1:  # only the server itself shows as AMOG in Task Manager, not the setup commands
        launcher.relaunch("AMOG")

    from amog.web.service import main

    main()
