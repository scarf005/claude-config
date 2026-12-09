#!/usr/bin/env python3
"""PreToolUse hook: deny builds and full test suites that run outside their units.

Deny a build (`cmake --build`, `ninja`, `just build`) outside `bnwork-build.slice`: units in that slice get CPU
before tests. Deny a full cata_test suite that is not a systemd-run unit under `bn-suite.lock`, or that runs in
the build slice: one suite runs at a time, and builds do not wait behind it. Deny a build while a test binary of
the same build dir runs, because the result of that run would describe an older binary than the one on disk.
Checks the command, `-c` strings, and each script that a command runs.

Deny a build under `bn-build.lock` when the lock wait is 10 min or more and the repo has a CI workflow that runs the
tests. To estimate the wait, take the median time of past build units for each queued job and for the job that holds
the lock, less the time that job has run. Read build times from the user journal by the unit labels this hook saw.
"""
import json
import os
import re
import statistics
import subprocess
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
BUILD_LOCK = re.compile(r"\bflock\b[^\n]*bn-build\.lock")
LABEL = re.compile(r"--unit[= ]([\w.@:-]+)")
LOCAL_BUILD = "BN_LOCAL_BUILD=1"
MAX_WAIT = 600
CI_WORKFLOW = ".github/workflows/matrix.yml"
LABELS = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "claude/bn-build-units"
# systemd logs this message id with "<unit>: Consumed ... over <time> wall clock time" when a unit stops.
UNIT_RESOURCES = "MESSAGE_ID=ae8f7b866b0347b9af31fe1c80b127c0"
WALL = re.compile(r"over (.+?) wall clock time")
TIME_UNITS = {"ms": 0.001, "s": 1, "min": 60, "h": 3600, "d": 86400}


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


def git(cwd, *args):
    """Stripped stdout of a git command in `cwd`, else None."""
    try:
        out = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None


def lock_jobs():
    """Jobs under bn-build.lock: seconds the holder has run (None when free), their unit labels, queued count."""
    jobs = {"held": None, "labels": [], "queued": 0}
    uptime = float(Path("/proc/uptime").read_text().split()[0])
    for proc in Path("/proc").iterdir():
        try:
            if not proc.name.isdigit() or (proc / "comm").read_text().strip() != "flock":
                continue
            argv = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
            if not any("bn-build.lock" in arg for arg in argv):
                continue
            jobs["labels"] += LABEL.findall(" ".join(argv))
            # flock starts its command only after it holds the lock, so a flock with a child holds it.
            if children := (proc / "task" / proc.name / "children").read_text().split():
                stat = Path("/proc", children[0], "stat").read_text().rpartition(")")[2].split()
                jobs["held"] = uptime - int(stat[19]) / os.sysconf("SC_CLK_TCK")
            else:
                jobs["queued"] += 1
        except (OSError, IndexError, ValueError):
            continue
    return jobs


def remember(labels):
    """The last 50 build unit labels with `labels` added, kept in a state file."""
    known = LABELS.read_text().split() if LABELS.is_file() else []
    known = list(dict.fromkeys(known + labels))[-50:]
    LABELS.parent.mkdir(parents=True, exist_ok=True)
    LABELS.write_text("".join(f"{label}\n" for label in known))
    return known


def seconds(text):
    """Seconds in a systemd time span such as `6min 13.911s`."""
    return sum(float(n) * TIME_UNITS[unit] for n, unit in re.findall(r"([\d.]+)(ms|min|s|h|d)\b", text))


def build_seconds(labels):
    """Wall clock seconds of the stopped units with these labels, from the user journal."""
    units = [f"USER_UNIT={label.removesuffix('.service')}.service" for label in labels]
    try:
        out = subprocess.run(["journalctl", "--user", "--no-pager", "-o", "cat", "--since", "-30d", UNIT_RESOURCES,
                              *units], capture_output=True, text=True, timeout=3).stdout if units else ""
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [seconds(span) for span in WALL.findall(out)]


def ci_redirect(cwd, labels):
    """Reason to test in CI when the build lock stays busy for MAX_WAIT or more, else None."""
    root = git(cwd, "rev-parse", "--show-toplevel")
    if not root or not Path(root, CI_WORKFLOW).is_file():
        return None
    jobs = lock_jobs()
    samples = build_seconds(remember(labels + jobs["labels"]))
    if not samples:
        return None
    typical = statistics.median(samples)
    wait = (0 if jobs["held"] is None else max(typical - jobs["held"], 0)) + typical * jobs["queued"]
    if wait < MAX_WAIT:
        return None
    repo = re.sub(r"^.*github\.com[:/]|\.git$", "", git(cwd, "remote", "get-url", "origin") or "<owner/repo>")
    branch = git(cwd, "branch", "--show-current") or "<branch>"
    held = "free" if jobs["held"] is None else f"held for {jobs['held'] / 60:.0f} min"
    return (f"The wait for bn-build.lock is about {wait / 60:.0f} min: the lock is {held}, {jobs['queued']} jobs "
            f"wait, and a build takes {typical / 60:.1f} min (median of {len(samples)}). Test in CI: commit, run "
            f"`git push origin HEAD` and `gh workflow run {Path(CI_WORKFLOW).name} -R {repo} --ref {branch}`, then run "
            f"`gh run watch <id> --exit-status` in the background. To build here anyway, for example for captures, "
            f"put `{LOCAL_BUILD}` before the command.")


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
            if built is not None and LOCAL_BUILD not in command and any(map(BUILD_LOCK.search, texts)):
                if reason := ci_redirect(cwd, LABEL.findall(command)):
                    return reason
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
