"""
Running AMOG in your browser, from any device: python web.py

  python web.py --set-password   choose the password (needed once, before the first start)
  python web.py --install        start it by itself when you sign in to Windows (--uninstall stops that)

It only listens on this PC (127.0.0.1). To reach it from elsewhere, use a private network such as Tailscale:
see "Using AMOG from anywhere" in the README. Don't expose it to the public internet.
"""

import getpass
import subprocess
import sys
import threading
from pathlib import Path

from amog import config, llm
from amog.web import auth, chatroom, handler

TASK_NAME = "AMOG web"


def run_server():
    if not auth.AUTH_FILE.exists():
        raise SystemExit("Choose a password first:  python web.py --set-password")
    server, chat, _ = handler.serve()
    threading.Thread(target=llm.warm_up, daemon=True).start()
    if sys.stdout:
        print(f"AMOG is ready at http://{handler.HOST}:{handler.PORT}  (Ctrl+C to stop)", flush=True)
    sys.stdout = chatroom.ChatOutput(chat.events)
    server.serve_forever()


def install():
    if not auth.AUTH_FILE.exists():
        raise SystemExit("Choose a password first:  python web.py --set-password")
    runner = Path(sys.executable).with_name("pythonw.exe")
    script = (
        f"$a = New-ScheduledTaskAction -Execute '{runner}' -Argument '\"{config.BASE / 'web.py'}\"' -WorkingDirectory "
        f"'{config.BASE}';"
        "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME;"
        "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances "
        "IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero);"
        f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $a -Trigger $t -Settings $s -Force | Out-Null;"
        f"Start-ScheduledTask -TaskName '{TASK_NAME}'"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    print(f"Started. '{TASK_NAME}' now starts when you sign in to Windows. Stop it with: python web.py --uninstall")


def uninstall():
    script = (
        f"Stop-ScheduledTask -TaskName '{TASK_NAME}'; Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    print("Stopped.")


def set_password():
    first = getpass.getpass(f"New password (at least {auth.MIN_PASSWORD} characters): ")
    if first != getpass.getpass("Again: "):
        raise SystemExit("Those didn't match, so nothing changed.")
    try:
        auth.save_password(first)
    except ValueError as e:
        raise SystemExit(f"Nothing changed: {e}.") from e
    print("Saved. Only a salted hash is stored. Restart AMOG if it's running, to log out other devices.")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "--set-password":
        set_password()
    elif command == "--install":
        install()
    elif command == "--uninstall":
        uninstall()
    elif command:
        print(__doc__)
    else:
        run_server()
