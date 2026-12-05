#!/usr/bin/env python3
"""Run AMOG's desktop window:  python gui.py"""

if __name__ == "__main__":
    from amog import launcher

    # It has its own window, so this terminal has nothing left to do.
    launcher.relaunch("AMOG Window", launcher.HIDDEN, wait=False)

    from amog.desktop.window import main

    main()
