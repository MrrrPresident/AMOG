#!/usr/bin/env python3
"""Run AMOG as a web page:  python web.py  (--set-password, --install and --uninstall are explained in
amog/web/service.py)"""

if __name__ == "__main__":
    from amog.web.service import main

    main()
