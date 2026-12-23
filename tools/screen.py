"""Drive a TUI in a pseudo-terminal and dump what the user sees.

usage: screen.py OUTDIR COLSxROWS "wait:1;shot:start;type:hello;key:enter;wait:3;shot:reply" -- CMD ARGS...
Writes OUTDIR/<name>.txt (plain screen + scrollback), <name>.sgr.txt (styles per run) and raw.bin. Needs `pip install pyte`.
"""
import fcntl, os, pty, select, signal, struct, sys, termios, time
import pyte

out, size, script = sys.argv[1:4]
cmd = sys.argv[5:]
cols, rows = map(int, size.split("x"))
os.makedirs(out, exist_ok=True)
KEYS = {"enter": "\r", "esc": "\x1b", "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D", "tab": "\t",
        "shift-tab": "\x1b[Z", "backspace": "\x7f", "ctrl-c": "\x03", "ctrl-d": "\x04", "ctrl-o": "\x0f", "ctrl-u": "\x15", "ctrl-r": "\x12", "ctrl-g": "\x07", "newline": "\x0a"}
screen = pyte.HistoryScreen(cols, rows, history=5000, ratio=0.5)
stream = pyte.ByteStream(screen)
pid, fd = pty.fork()
if pid == 0:
    time.sleep(0.05)
    os.execvp(cmd[0], cmd)
fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
raw = open(f"{out}/raw.bin", "wb")

def reply(data):
    # answer the queries terminals answer, so the app under test does not wait
    if b"\x1b[6n" in data:
        os.write(fd, f"\x1b[{screen.cursor.y + 1};{screen.cursor.x + 1}R".encode())
    if b"\x1b[c" in data or b"\x1b[0c" in data:
        os.write(fd, b"\x1b[?62;22c")
    if b"\x1b]11;?" in data:
        os.write(fd, b"\x1b]11;rgb:0c0c/0c0c/0c0c\x1b\\")
    if b"\x1b]10;?" in data:
        os.write(fd, b"\x1b]10;rgb:eded/eded/eded\x1b\\")

def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        if select.select([fd], [], [], 0.02)[0]:
            try:
                data = os.read(fd, 65536)
            except OSError:
                return False
            if not data:
                return False
            raw.write(data)
            try:
                stream.feed(data)
            except Exception as error:
                print("pyte:", error)
            reply(data)
    return True

def style(c):
    names = [n for n in ("bold", "italics", "underscore", "strikethrough", "reverse") if getattr(c, n)]
    return ",".join([f"fg={c.fg}"] * (c.fg != "default") + [f"bg={c.bg}"] * (c.bg != "default") + names)

def shot(name):
    lines = list(screen.history.top) + [screen.buffer[y] for y in range(rows)]
    plain, styled = [], []
    for y, line in enumerate(lines):
        if y == len(screen.history.top):
            plain.append("~" * 20 + " screen top " + "~" * 20)
        cells = [line[x] for x in range(cols)]
        plain.append("".join(c.data for c in cells).rstrip())
        runs = []
        for c in cells:
            s = style(c)
            if runs and runs[-1][0] == s:
                runs[-1][1] += c.data
            else:
                runs.append([s, c.data])
        while runs and not runs[-1][0] and not runs[-1][1].strip():
            runs.pop()
        styled.append(f"{y:3} " + " ".join(f"[{s}]{t!r}" for s, t in runs))
    plain.append(f"cursor row={screen.cursor.y} col={screen.cursor.x} hidden={screen.cursor.hidden}")
    open(f"{out}/{name}.txt", "w").write("\n".join(plain) + "\n")
    open(f"{out}/{name}.sgr.txt", "w").write("\n".join(styled) + "\n")

for step in script.split(";"):
    verb, _, arg = step.partition(":")
    if verb == "wait":
        pump(float(arg))
    elif verb == "type":
        os.write(fd, arg.encode()); pump(0.2)
    elif verb == "key":
        os.write(fd, KEYS[arg].encode()); pump(0.2)
    elif verb == "shot":
        shot(arg)
try:
    os.kill(pid, signal.SIGKILL)
except ProcessLookupError:
    pass
os.waitpid(pid, 0)
