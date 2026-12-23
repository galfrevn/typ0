import os
import subprocess
import sys
import tempfile

ROOT = os.getcwd()
handle = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, dir=ROOT)
try:
    handle.write("alpha\nbeta\n\ngamma\n\n")
    handle.close()
    path = handle.name

    def run(*args):
        return subprocess.run(
            ["node", "notes.js", path, *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    normal = run()
    if normal.returncode != 0 or normal.stdout != "alpha\nbeta\n\ngamma\n":
        sys.exit(f"normal output was {normal.stdout!r} (exit {normal.returncode})")
    reverse = run("--reverse")
    if reverse.returncode != 0 or reverse.stdout != "gamma\n\nbeta\nalpha\n":
        sys.exit(f"reverse output was {reverse.stdout!r} (exit {reverse.returncode})")
finally:
    try:
        os.unlink(path)
    except OSError:
        pass
print("ok")
