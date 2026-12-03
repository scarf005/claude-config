#!/usr/bin/env python3
"""List new functions in a unified diff that take 3 or more parameters.

Usage: options_struct_scan.py <diff>...  (or a diff on stdin)
Prints `diff:file:line: name(N params)` for each C++/TS/JS/Rust signature; exit 1 when any is found.
A reviewer runs it on every PR diff: each hit needs an options struct (or object).
Skip a function whose signature is also on a removed line: that function already exists.
"""
import re
import sys

SOURCE = re.compile(r"\.(?:c|cc|cpp|cxx|h|hh|hpp|ts|tsx|js|mjs|rs)$")
# A type or keyword, then a name, then `(`: a signature, never a call (calls have no type before the name).
SIGNATURE = re.compile(r"^\s*(?:(?:static|inline|constexpr|virtual|explicit|export|async|pub|const|friend)\s+)*"
                       r"(?:auto|void|bool|int|float|double|fn|function|\w[\w:<>,*&\s]*?[\w>*&])\s+([~\w:]+)\s*\(")
LAMBDA = re.compile(r"\[[^\]]*\]\s*\(")
NOT_SIGNATURE = re.compile(r"^\s*(?:return|else|case|new|delete|throw|co_return|if|for|while|switch)\b")


def params(text):
    depth, count, seen = 0, 0, False
    for ch in text:
        if ch in "(<[{":
            depth += 1
        elif ch in ")>]}":
            if depth == 0:
                return count + 1 if seen else 0
            depth -= 1
        elif ch == "," and depth == 0:
            count += 1
        elif not ch.isspace() and ch != "/" and ch != "*":
            seen = True
    return None


def scan(name, lines):
    path, line_no, hits = None, 0, []
    added, removed = [], set()
    for raw in lines:
        if raw.startswith("+++ "):
            path = raw[6:].strip() if raw.startswith("+++ b/") else None
        elif raw.startswith("@@"):
            line_no = int(re.search(r"\+(\d+)", raw).group(1)) - 1
        elif path and raw.startswith("-"):
            if SOURCE.search(path) and (old := SIGNATURE.match(raw[1:])):
                removed.add((path, old.group(1)))
        elif path:
            line_no += 1
            if raw.startswith("+") and SOURCE.search(path):
                added.append((path, line_no, raw[1:]))
    for i, (path, no, text) in enumerate(added):
        call_like = NOT_SIGNATURE.match(text) or "=" in text.split("(")[0]
        match = (None if call_like else SIGNATURE.match(text)) or LAMBDA.search(text)
        if not match or (match.re is SIGNATURE and (path, match.group(1)) in removed):
            continue
        joined = text[match.end():] + " " + " ".join(t for p, _, t in added[i + 1:i + 8] if p == path)
        count = params(joined)
        if count and count >= 3:
            label = match.group(1) if match.re is SIGNATURE else "lambda"
            hits.append(f"{name}:{path}:{no}: {label}({count} params)")
    return hits


def main():
    sources = [(p, open(p, encoding="utf-8", errors="replace").read().splitlines()) for p in sys.argv[1:]]
    sources = sources or [("stdin", sys.stdin.read().splitlines())]
    hits = [hit for name, lines in sources for hit in scan(name, lines)]
    print("\n".join(hits)) if hits else None
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
