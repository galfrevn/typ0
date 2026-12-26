#!/usr/bin/env python3
"""Build a command subset without changing the checkout or its default executable."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import re
import shutil
import subprocess

root = Path(__file__).resolve().parents[1]
parser = ArgumentParser(description=__doc__)
parser.add_argument("commands", nargs="+", choices=["ask", "acp", "fleet"])
commands = set(parser.parse_args().commands)
with TemporaryDirectory() as tmp:
    work = Path(tmp)
    for folder in ["src", "csrc", "tools/pack"]:
        shutil.copytree(root / folder, work / folder)
    for file in ["package.blood", "tools/build.sh", "tools/order.blood", "tools/shrink.blood", "tools/shrink2.c"]:
        shutil.copy2(root / file, work / file)
    main = work / "src/main.blood"
    source = main.read_text()
    name = re.search(r'^pub const NAME: str = "([^"]+)"', source, re.M)[1]
    # Keep the full set of std signatures through the ABI check. LLVM folds this branch at link time.
    sys = work / "src/sys.blood"
    service = "pub extern service C {"
    assert sys.read_text().count(service) == 1
    sys.write_text(sys.read_text().replace(service, service + '\n    fn subset() -> i32 = "sys_subset";'))
    with (work / "csrc/std.c").open("a") as std:
        std.write("\nint sys_subset(void) { return 1; }\n")
    start = source.index("\n", source.index("priv fn run("))
    body = source[start:source.index("\n}", start)]
    dispatch = []
    usage = []
    if "ask" in commands:
        dispatch.append(next(line.strip() for line in body.splitlines() if "app.ask.run(" in line))
        usage.append("ask [--json|--json-stream] [--no-save] [--max-steps N] [--max-cost USD] [--max-time TIME] [prompt]")
    for key in ["acp", "fleet"]:
        if key in commands:
            arm = next(line.strip() for line in body.splitlines() if f"app.{key}.run(" in line)
            case, call = arm.split(" => ")
            dispatch.append(f"if args.action is {case} {{ return {call} }}")
            usage.append("acp" if key == "acp" else "each|race --help")
    help_text = r"\n  ".join(usage)
    block = """
    if app.sys.C.subset() == 1 {
        %s
        return match args.action {
            .Version => { say("$NAME $VERSION\\n"); 0 }
            .Help => { say("$NAME $VERSION\\n  %s\\n  -m MODEL  --mode auto|ask|full\\n"); 0 }
            .Bad(why) => { std.sys.Stdio.eprintln("$NAME: $why"); 2 }
            _ => { std.sys.Stdio.eprintln("Command unavailable in this build. See --help."); 2 }
        }
    }""" % ("\n        ".join(dispatch), help_text)
    main.write_text(source[:start] + block + source[start:])
    # The subset has no first screen. Pack all code without the TUI's startup trace.
    script = work / "tools/build.sh"
    env = dict(os.environ, SUBSET="1")
    env.pop("RECORD", None)
    subprocess.run([script], cwd=work, check=True, env=env)
    binary, = [path for path in (work / "build").glob(name + "*") if not path.name.endswith("-raw")]
    if binary.stat().st_size >= 300000:
        raise SystemExit("Exceeded the 300 KB budget")
    output = root / "build" / (binary.name + "-" + "-".join(sorted(commands)))
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as stage:
        copy = Path(stage) / output.name
        shutil.copy2(binary, copy)
        copy.replace(output)
    print(output)
