"""Compile runtime C files with the build's own host flags into a temp dir (nothing in build-linux/work is touched).

    python cc_check.py [--syntax] [--include-dir DIR] FILE.c ...

The files are compiled from their own directory first on the include path (so a worktree's runtime/ headers win),
then build-linux/work (generated headers).  Prints clang's output; exit status 1 if any file fails.  With --nm it also
lists the undefined symbols of each object that no other host object in build-linux/work/obj_host/ssbu_native defines
(a cheap link check for new calls).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import tempfile

RECOMP = os.environ.get("SSBU_RECOMP_DIR", "/home/daniel/Projects/SSBU/ssbu-recomp")


def host_flags(work: str) -> tuple[str, list[str]]:
    os.environ["RECOMP_TARGET"] = "linux"
    os.environ.setdefault("RECOMP_CLANG", "/usr/bin/clang")
    spec = importlib.util.spec_from_file_location("ssbu_work_build_ro", os.path.join(work, "build.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.CLANG, list(mod.HOST_FLAGS)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+")
    ap.add_argument("--syntax", action="store_true")
    ap.add_argument("--werror-implicit", action="store_true", help="fail on implicit declarations / undefined internals")
    args = ap.parse_args(argv)
    work = os.path.join(RECOMP, "build-linux", "work")
    clang, flags = host_flags(work)
    flags = [f for f in flags if f != "-w"]
    out = tempfile.mkdtemp(prefix="cc_check_")
    bad = 0
    for f in args.files:
        f = os.path.abspath(f)
        extra = ["-I", os.path.dirname(f)]
        warn = ["-Wno-everything", "-Wimplicit-function-declaration", "-Wundefined-internal", "-Wreturn-type",
                "-Wuninitialized", "-Wunused-function"]
        if args.werror_implicit:
            warn += ["-Werror=implicit-function-declaration", "-Werror=undefined-internal"]
        cmd = [clang] + (["-fsyntax-only"] if args.syntax else ["-c", "-o", os.path.join(out, os.path.basename(f) + ".o")]) \
            + extra + flags + warn + [f]
        r = subprocess.run(cmd, capture_output=True, text=True, cwd=work)
        print(f"== {f}: rc {r.returncode}")
        if r.stdout or r.stderr:
            print((r.stdout + r.stderr)[-6000:])
        bad |= r.returncode != 0
    print(f"objects in {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
