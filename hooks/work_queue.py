#!/usr/bin/env python3
"""PreToolUse hook: deny builds and full test suites that run outside their units.

Deny a build (`cmake --build`, `ninja`, `just build`) outside `bnwork-build.slice`: units in that slice get CPU
before tests. Deny a full cata_test suite that is not a systemd-run unit under `bn-suite.lock`, or that runs in
the build slice: one suite runs at a time, and builds do not wait behind it. Deny a build while a test binary of
the same build dir runs, because the result of that run would describe an older binary than the one on disk.
Checks the command, `-c` strings, and each script that a command runs.
"""
import json
import os
import re
import sys
from pathlib import Path

from private_profile import SCRIPT_SUFFIXES
from shell_words import commands

BUILD_SLICE = re.compile(r"--slice[= ]bnwork-build\.slice\b")
SUITE_UNIT = re.compile(r"\bflock\b[^\n]*bn-suite\.lock[^\n]*\bsystemd-run\b")
# Words that can stand before the program a command runs: `flock FILE timeout 60 env -u X bash run.sh`.
LAUNCHERS = {"flock", "systemd-run", "timeout", "nohup", "stdbuf", "setsid", "taskset", "nice", "ionice", "env",
             "bash", "sh", "zsh", "fish", "source", ".", "python3", "deno", "run"}
DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
# `$((1000+i))` and `$(date +%s)` hold parentheses that would split the command in two.
SUBSTITUTION = re.compile(r"\$\(\(?[^()]*\)?\)")
SHARD_RUNNER = "run-linux-test-shards"
NINJA = {"ninja", "ninja-build"}
NINJA_INFO = {"-t", "-n", "--version", "--help", "-h"}
TEST_INFO = {"--help", "-h", "-?", "--version", "-l", "-t"}
JUSTFILES = ("justfile", "Justfile", ".justfile")
TEST_BINARY = re.compile(r"\S*/cata_test[-\w]*")
# Catch2 options that take a value, so the value is not read as a test spec.
VALUE_OPTIONS = {"-o", "--out", "-r", "--reporter", "-n", "--name", "-x", "--abortx", "-w", "--warn", "-d",
                 "--durations", "-v", "--verbosity", "--order", "--rng-seed", "--use-colour", "--min-duration",
                 "--wait-for-keypress", "--shard-count", "--shard-index"}
UNIT = ("systemd-run --user --quiet --wait --collect --slice={slice} --unit=<label> -p RuntimeMaxSec=<limit> "
        "-p MemoryMax=<limit> -p MemorySwapMax=0 -p StandardOutput=append:<log> -p StandardError=append:<log> <script>")


def argvs(text):
    """Argument list of each command in a shell text, with the commands of `sh -c '...'` strings."""
    for argv in commands(SUBSTITUTION.sub("0", text)):
        yield argv
        for flag, arg in zip(argv, argv[1:]):
            if flag in ("-c", "-lc"):
                yield from argvs(arg)


def launched(argv, is_program):
    """Index of the program word when `is_program` accepts it. Skip launchers, their options and option values."""
    # shell_words drops a leading `env` or `command`: `-u` is what remains of `env -u X`, `-v` of `command -v`.
    if argv[0].startswith("-") and argv[0] not in ("-u", "-i"):
        return None
    value = False
    for i, token in enumerate(argv):
        if is_program(token):
            return i
        launcher = os.path.basename(token) in LAUNCHERS
        if not (launcher or value or token.startswith("-") or "=" in token or DURATION.fullmatch(token)):
            return None
        value = token.startswith("-") and "=" not in token or token == "flock"
    return None


def script(argv):
    """Text of the script file that the command runs, else None."""
    def is_script(token):
        path = Path(token)
        return path.suffix in SCRIPT_SUFFIXES and path.is_file() and path.stat().st_size < 1_000_000

    found = launched(argv, is_script)
    return None if found is None else Path(argv[found]).read_text(errors="replace")


def just_root(cwd):
    """Dir of the nearest justfile whose recipes run `cmake --build`, else None."""
    for path in [Path(cwd), *Path(cwd).parents]:
        if texts := [(path / name).read_text(errors="replace") for name in JUSTFILES if (path / name).is_file()]:
            return path if "cmake --build" in texts[0] else None
    return None


def build_dirs(argv, cwd):
    """Build dirs that a build command writes to, as far as the command names them. None for other commands."""
    def named(*names):
        return launched(argv, lambda token: os.path.basename(token) in names)

    if (i := named("cmake")) is not None and "--build" in argv[i:]:
        written = argv[argv.index("--build") + 1:][:1]
    elif named(*NINJA) is not None and not NINJA_INFO & set(argv):
        written = [argv[argv.index("-C") + 1]] if "-C" in argv[:-1] else ["."]
    elif (i := named("just")) is not None and argv[i + 1:i + 2] == ["build"] and (root := just_root(cwd)):
        written = map(str, root.glob("out/build/*"))
    else:
        return None
    return [os.path.normpath(os.path.join(cwd, path)) for path in written if "$" not in path]


def full_suite(argv):
    """True when the command runs a cata_test binary with no test spec, or with exclusions (`~[tag]`) only."""
    binary = launched(argv, TEST_BINARY.fullmatch)
    if any(SHARD_RUNNER in token for token in argv):
        # The shard runner takes the binary as an argument and runs the whole suite in parallel shards.
        binaries = [i for i, token in enumerate(argv) if TEST_BINARY.fullmatch(token)]
        binary = binaries[0] if binaries and "--dry-run" not in argv else None
    if binary is None or any(arg in TEST_INFO or arg.startswith("--list") for arg in argv[binary + 1:]):
        return False
    args = iter(argv[binary + 1:])
    for arg in args:
        if arg in VALUE_OPTIONS:
            next(args, None)
        elif not arg.startswith("-") and any(not term.startswith("~") for term in re.split(r"[,\s]+", arg) if term):
            return False
    return True


def running_test(build_dir):
    """PID of a process started from a binary in `<build_dir>/tests/`, also after a relink deleted that binary."""
    prefix = os.path.join(build_dir, "tests", "")
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and os.readlink(proc / "exe").startswith(prefix):
                return int(proc.name)
        except OSError:
            continue
    return None


def violation(command):
    command = command.replace("\\\n", " ")
    texts = [command, *(text.replace("\\\n", " ") for text in map(script, argvs(command)) if text)]
    in_build_slice = any(map(BUILD_SLICE.search, texts))
    for text in texts:
        cwd = os.getcwd()
        for argv in argvs(text):
            if argv[0] == "cd" and argv[1:] and "$" not in argv[1]:
                cwd = os.path.join(cwd, os.path.expanduser(argv[1]))
            line = " ".join(argv)[:200]
            built = build_dirs(argv, cwd)
            if built is not None and not in_build_slice:
                return ("Run a build as a unit in the build slice: `flock $XDG_RUNTIME_DIR/bn-build.lock "
                        f"{UNIT.format(slice='bnwork-build.slice')}` (offending line: {line}).")
            if pid := next(filter(None, map(running_test, built or [])), None):
                return (f"PID {pid} runs a test binary of this build dir. After a build its result describes an "
                        f"older binary. Wait for that run, or stop it if you started it (offending line: {line}).")
            if full_suite(argv) and (in_build_slice or not any(map(SUITE_UNIT.search, texts))):
                return ("Run a full cata_test suite as its own unit, outside the build slice: "
                        f"`flock $XDG_RUNTIME_DIR/bn-suite.lock {UNIT.format(slice='bnwork.slice')}`. "
                        f"A run with a test spec needs no lock (offending line: {line}).")
    return None


def main():
    data = json.load(sys.stdin)
    if data.get("tool_name") != "Bash":
        return
    if os.path.isdir(data.get("cwd", "")):
        os.chdir(data["cwd"])
    reason = violation(data.get("tool_input", {}).get("command", ""))
    if reason is None:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


if __name__ == "__main__":
    main()
