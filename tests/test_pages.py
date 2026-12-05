"""Self-check of the pages' scripts, which Python can't see into:  python -m tests.test_pages

It needs Node.js to parse them, and says so if it isn't there. A clash of two names in one of these once broke a whole page.
"""

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from amog import pages

node = shutil.which("node")
if not node:
    print("ok (scripts not checked: Node.js isn't installed)")
    raise SystemExit
for name in ("login.html", "chat.html", "guest.html", "chart.html", "dashboard.html"):
    scripts = re.findall(r"(?s)<script>(.*?)</script>", pages.load(name))
    assert scripts, name
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "page.js"
        path.write_text("\n".join(scripts), encoding="utf-8")
        check = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    assert check.returncode == 0, f"{name}: {check.stderr}"
print("ok")
