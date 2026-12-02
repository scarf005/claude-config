"""Split a Bash command line into the argument lists of the simple commands that it runs.

Skip quoted text, comments, redirections, and heredoc bodies that no shell runs. Drop leading keywords and
wrappers (`if`, `do`, `(`, `time`, `env A=1`), so each list starts with the program name.
"""
import os
import re
import shlex

HEREDOC = re.compile(r"<<-?\s*\\?['\"]?(\w+)['\"]?(.*?\n).*?^\s*\1\s*$", re.S | re.M)
FD = re.compile(r"(?<![\w-])\d+(?=[<>])")
SHELL = re.compile(r"(?:^|[\s|;&(/])(?:ba|z|fi|da|s)?sh\b|\bxargs\b")
ASSIGNMENT = re.compile(r"^\w+=")
OPERATORS = set(";&|<>()\n")
PREFIXES = {"{", "!", "if", "then", "else", "elif", "do", "while", "until", "time", "env", "exec", "nohup",
            "command", "builtin"}


def strip_prefixes(argv):
    while argv and (argv[0] in PREFIXES or ASSIGNMENT.match(argv[0])):
        argv = argv[1:]
    return argv


def drop_heredoc(m):
    start = m.string.rfind("\n", 0, m.start()) + 1
    return m.group(0) if SHELL.search(m.string[start:m.start()] + m.group(2)) else m.group(2)


def commands(line):
    line = FD.sub("", HEREDOC.sub(drop_heredoc, line))
    lexer = shlex.shlex(line, posix=True, punctuation_chars="".join(OPERATORS))
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:
        tokens = re.findall(r"[;&|<>()\n]+|[^ \t\r;&|<>()\n]+", line)
    argv, redirect, comment = [], False, False
    for token in tokens:
        if token and set(token) <= OPERATORS and not set(token) & set("<>"):
            if comment and "\n" not in token:
                continue
            if argv := strip_prefixes(argv):
                yield argv
            argv, redirect, comment = [], False, False
        elif comment:
            continue
        elif token.startswith("#"):
            comment = True
        elif token and set(token) <= OPERATORS:
            redirect = True
        elif redirect:
            redirect = False
        else:
            argv.append(token)
    if argv := strip_prefixes(argv):
        yield argv


def gh_args(line):
    """Yield the arguments after `gh` in each command, also behind wrappers such as `sudo` or `timeout 60`."""
    for argv in commands(line):
        for i, token in enumerate(argv):
            if os.path.basename(token) == "gh":
                yield argv[i + 1:]
                break
