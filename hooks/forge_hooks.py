#!/usr/bin/env python3
"""Moradin hooks — the design laws that must never break, enforced by Claude Code itself.

Written rules are advice the model may silently skip; these run on every matching event,
in every project (the plugin is installed per user). Each one is a no-op outside its scope.

  session_start  journal + budget problems into context (startup, resume, clear, compact)
  pre_tool       block secrets and the project's protected paths; checklist ticks only via script;
                 deletes and worktree removals that can follow a junction; stopping processes by name
  post_tool      remember which forge projects this session changed; refresh memory indexes
  stop           in projects this session changed: no stale journal, no unproven pass

Exit 2 blocks and sends stderr to Claude. Any crash here exits 0: a broken guard must not
brick a session, and the failure is printed for the operator. Runs on whatever `python` is on
PATH (3.11 on the operator's machine), so stay 3.8-compatible.

License: MIT
"""

import fnmatch
import glob
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MORADIN_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(MORADIN_ROOT / "scripts"))

SAFE_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist")
KEY_SUFFIXES = (".pem", ".p12", ".pfx", ".key", ".keystore", ".tfvars")
SECRET_NAMES = ("id_rsa", "id_ed25519", "id_ecdsa", ".envrc", ".npmrc", ".pypirc", ".netrc",
                "credentials.json", "credentials", "service-account.json")
STATE_FILES = ("plan.md", "measure.md", "decisions.md", "backlog.md", "profile.md", "checklist.json")
SHELL_SPLIT = re.compile(r"&&|\|\||[;|\n]")          # separate simple commands
TOKEN_SPLIT = re.compile(r"[\s<>()=,`]+")
GLOB_CHARS = set("*?[")
# PowerShell expands wildcards only in its own cmdlets' paths (never for native programs like sqlite3)
PS_FILE_VERBS = {"cat", "type", "gc", "cp", "copy", "cpi", "more", "sc", "ac", "sls", "ls", "dir", "gci", "ii", "mv", "move"}
ENV_SAMPLES = (".env", ".env.local", ".env.production")


# ---------- secrets ----------

def is_env_name(name):
    return name == ".env" or (name.startswith(".env.") and not name.endswith(SAFE_ENV_SUFFIXES))


def is_secret_path(path_text):
    """For file tools, where the argument is certainly a path."""
    name = re.split(r"[\\/]", path_text.strip("'\"` "))[-1].lower()
    return (is_env_name(name) or name in SECRET_NAMES or name.startswith("utc--")
            or (name.endswith(KEY_SUFFIXES) and not name.startswith(".")))


def clean_token(token):
    t = token.strip("'\"`;")
    t = re.sub(r"^-{1,2}[\w-]+:", "", t)   # PowerShell -Path:.env
    return t.split("::")[0]                # NTFS alternate data stream .env::$DATA


QUOTED_HEREDOC = re.compile(r"<<-?[ \t]*(['\"])(\w+)\1[^\n]*\n(.*?)(?:\n|^)[ \t]*\2[ \t]*(?=\n|$)", re.S)


def _defang_quoted_heredocs(cmd):
    """Bash expands nothing inside a quoted heredoc (<<'EOF'): its glob-looking words are data
    (a regex '.*?' in a python script). Drop those words; literal names like .env stay, because
    the program reading the body could still open them."""
    def strip(m):
        body = "".join(w for w in re.split(r"(\s+)", m.group(3)) if not (GLOB_CHARS & set(w)))
        return m.group(0).replace(m.group(3), body)
    return QUOTED_HEREDOC.sub(strip, cmd)


def secret_in_command(cmd, cwd, shell="bash"):
    """The token in a shell command that reads or writes a secret, or None.
    Words are only treated as files when they could be one: `jq .key`, `entry.key` and
    `echo .env >> .gitignore` are data, not secrets."""
    if shell != "powershell":
        cmd = _defang_quoted_heredocs(cmd)
    inner =re.findall(r"\$\(([^)]*)\)", cmd) + re.findall(r"`([^`]*)`", cmd)  # $(cat .env) is its own command
    for segment in SHELL_SPLIT.split(cmd) + inner:
        words = [w for w in TOKEN_SPLIT.split(segment.strip()) if w]
        if not words:
            continue
        verb = Path(words[0].strip("'\"")).name.lower()
        rest = " ".join(words[1:2]).lower()
        if (verb, rest) in {("git", "check-ignore"), ("git", "ls-files"), ("git", "status")} or verb in ("test-path",):
            continue
        if verb == "test" and words[1:2] in (["-f"], ["-e"], ["-d"]):
            continue
        if "-m venv" in segment or verb == "virtualenv":
            continue
        if verb == "git" and "--cached" in words and "rm" in words:
            continue
        args = [w for w in words[1:] if not w.startswith("-")]
        if verb in ("cp", "copy", "copy-item") and args and args[0].strip("'\"").lower().endswith(SAFE_ENV_SUFFIXES):
            continue  # creating .env from its template; the source holds no secrets
        if verb in ("echo", "printf", "write-output"):
            candidates = re.findall(r">>?\s*(\S+)", segment)  # only where the text is written to
        elif verb in ("grep", "rg", "findstr", "select-string") and args:
            candidates = [w for w in words[1:] if w is not args[0]]  # first plain argument is the pattern
        else:
            candidates = words[1:]
        prev = ""
        for raw in candidates:
            if prev.lower() == "-value":
                prev = raw
                continue
            tok = clean_token(raw)
            name = re.split(r"[\\/]", tok)[-1].lower()
            if not name or prev in ("--cacert", "--capath"):
                prev = raw
                continue
            prev = raw
            if GLOB_CHARS & set(name):
                # A glob reads secrets only where the shell would expand it onto one:
                # bash never expands a quoted glob, and its `*` skips dotfiles (data/clean/*, count(*));
                # PowerShell expands only for its cmdlets, where `*` does match dotfiles too.
                if shell == "powershell":
                    if "-" not in verb and verb not in PS_FILE_VERBS:
                        continue
                elif raw.lstrip()[:1] in "'\"" or not name.startswith("."):
                    continue
                if any(fnmatch.fnmatch(n, name) for n in ENV_SAMPLES):
                    return tok
                continue
            if any(c in tok for c in "${}()"):
                continue
            path = Path(tok) if os.path.isabs(tok) else Path(cwd) / tok
            if is_env_name(name) and not path.is_dir():
                return tok
            if (name in SECRET_NAMES or name.startswith("utc--")) and path.is_file():
                return tok
            if name.endswith(KEY_SUFFIXES) and not name.startswith(".") and path.is_file():
                return tok
    return None


# ---------- deletes that can follow a junction ----------
# Incident 2026-12-18: a forced `git worktree remove` on a checkout holding a junction
# `data -> <main checkout>\data` emptied the real folder.
# Measured since: `git worktree remove --force` and `robocopy <empty> <dir> /MIR` follow a junction;
# rm -rf, Remove-Item -Recurse, shutil.rmtree, fs.rmSync, find -delete, rd /s, git clean do not
# (checked anyway, defence in depth). Rules on the raw command text come first:
#  - robocopy with MIR/PURGE (/ // - spellings, any wrapper) deletes its destination: blocked unless
#    /XJ or /XJD, or the destination is one clean word that doesn't exist or is a scratch folder with
#    no links; a MIR/PURGE held apart from the robocopy call (a variable) blocks; so do /JOB in a tool
#    repo or toward a worktree, and /MOV(E) from a source holding a link;
#  - in a repo that ships tools/rmtree_safe.py (it never follows a link and drops the worktree's own
#    admin entry) `worktree` directly next to `remove`/`prune` (only spaces, quotes, commas, \ [ ] + `
#    between; heredocs included) is blocked, prune only without -n/--dry-run.
# Each git call is then parsed: its subcommand is the first word after git's own options, quotes and
# backslashes stripped. In a tool repo `worktree` must be followed by list/add/lock/unlock/move/repair
# (prune -n), and a subcommand word with $ ( or ` blocks; elsewhere a `worktree` subcommand that isn't
# typed plainly blocks. So commit messages, PR titles and `git log --grep worktree` pass.
# Write/Edit of any file but a note (.md .txt .rst) in a tool repo or a temp folder may not say
# `worktree remove|prune` or robocopy MIR/PURGE without /XJ; notes may, and so may the repo's own
# tools/rmtree_safe.py.
# Elsewhere a delete is judged on disk: a link inside (or above) what gets deleted that points
# outside it. A plain scratch folder is never blocked. When the check can't finish (time, an error)
# the command is blocked: this guard fails closed.

SAFE_REMOVER = "tools/rmtree_safe.py"
ROBOCOPY = re.compile(r"(?i)(?<![\w.-])robocopy(?:\.exe)?(?![\w-])")
ROBO_FLAG = r"(?:^|(?<=[\s'\"(=]))(?:/{1,2}|-)(?:%s)(?=$|[\s'\";|&)}])"
ROBO_MIRROR = re.compile(r"(?i)" + ROBO_FLAG % "mir|purge")
ROBO_NO_JUNCTIONS = re.compile(r"(?i)" + ROBO_FLAG % "xjd?")
ROBO_SWITCH = re.compile(r"^(?:/{1,2}|-)[A-Za-z]+[\d]*(?::.*)?$")  # /MIR //E -XJ /R:2 /LOG:C:\x.log
WORKTREE_WORD = re.compile(r"(?i)(?<![\w-])worktree(?![\w-])")
LITERAL_SUBS = re.compile(r"(?i)['\",\s]+(list|add|lock|unlock|move|repair|remove|prune)(?=$|[\s'\",\])};|&])|\s*$")
SAFE_WORKTREE_SUBS = {"list", "add", "lock", "unlock", "move", "repair"}
PS_LIST_VERBS = {"get-childitem", "gci", "ls", "dir", "get-item", "gi"}
PS_DOT_DELETE = re.compile(r"(?i)\(\s*(?:get-item|gi|get-childitem|gci)\s+(?:-(?:literal)?path\s+)?(['\"]?)([^'\"()\s]+)\1\s*\)"
                           r"\s*\.delete\(\s*\$true")
DELETE_HINT = re.compile(r"(?i)\b(rm|rmdir|rd|del|erase|remove-item|ri|worktree|robocopy|rimraf|find|git)\b"
                         r"|rmtree|rmsync|rmdirsync|remove_dir_all|::delete\(|\)\s*\.delete\(|system\(|subprocess|popen|execsync|spawnsync")
DELETE_WORDS = re.compile(r"(?i)\b(rm|rmdir|rd|del|erase|remove-item|ri|worktree|robocopy|rimraf)\b"
                          r"|rmtree|rmsync|rmdirsync|remove_dir_all|::delete\(|-delete\b")
ENCODED = re.compile(r"(?i)\b(?:powershell|pwsh)(?:\.exe)?\b[^\n]*?\s-e(?:nc\w*|c)?\s|\biex\b|invoke-expression"
                     r"|\beval\b|\bbase64\s+(?:-d|-D|--decode)\b|frombase64string")
WORKTREE_TEXT = re.compile(r"(?i)worktree['\",\s]*(remove|prune)\b")
WORKTREE_ADJACENT = re.compile(r"(?i)(?<![\w-])worktree[\s'\",\\\[\]+`]*(remove|prune)\b")
DRY_RUN_WORD = r"-[a-z]*n[a-z]*|--dry-run"  # -n, -nv, -vn: combined short flags count
DRY_RUN = re.compile(r"(^|[\s'\",])(" + DRY_RUN_WORD + r")(?![\w-])")
GIT_VALUE_OPTS = {"-c", "-C", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env", "--exec-path"}
UNCHECKABLE = re.compile(r"[$(`]")
CLEAN_WORD = re.compile(r"[^,'\"\[\]$()`{}]+")
ROBO_MOVE = re.compile(r"(?i)" + ROBO_FLAG % "move?")
ROBO_JOB = re.compile(r"(?i)(?:^|(?<=[\s'\"(=]))(?:/{1,2}|-)job(?=$|[:\s'\"])")
NOTE_EXTS = {".md", ".txt", ".rst"}  # notes may say anything; every other file can be run (package.json, .yml, hooks)
START_PROCESS = {"start-process", "saps", "start"}
CODE_HINT = re.compile(r"(?i)::delete\(|rmtree|rmsync|rmdirsync|rimraf|remove_dir_all|fs(?:\.promises)?\.rm\b|system\(|subprocess|popen|execsync|spawnsync")
CODE_DELETE = r"(?:rmtree|rmSync|rmdirSync|rimraf|rimrafSync|remove_dir_all|fs\.rm|promises\.rm|fsp\.rm)"
CODE_ARG = r"\s*(?:(?:pathlib\.)?Path\(\s*|os\.path\.(?:join|abspath|realpath)\(\s*)?[rRbuUf]?\\?(['\"])(.*?)\\?\1"
CODE_SHELL = re.compile(r"(?:os\.system|os\.popen|subprocess\.\w+|execSync|spawnSync|child_process\.\w+)\(\s*"
                        r"(\[[^\]]*\]|[rRbuUf]?\\?(['\"])(.*?)\\?\2)", re.S)
SURROGATE = re.compile("[\ud800-\udfff]")
REMOVE_VERBS = {"rm", "remove-item", "ri", "rmdir", "rd", "del", "erase"}  # PowerShell: all aliases of Remove-Item
RECURSE_FLAG = re.compile(r"-[rRfivdI]*[rR][rRfivdI]*|--recursive|(?i:-r(e(c(u(r(se?)?)?)?)?)?(:\$true)?)")
CMD_SWITCHES = re.compile(r"(?:/[a-zA-Z])+")  # cmd joins switches: rd /s/q
PS_VALUE_PARAMS = {"-filter", "-include", "-exclude", "-credential", "-stream", "-erroraction", "-ea",
                   "-warningaction", "-wa", "-errorvariable", "-ev", "-outvariable", "-ov"}
WRAPPERS = {"sudo", "command", "builtin", "exec", "time", "nohup", "&", ".", "!", "(", "{", "then", "do", "else",
            "elif", "if", "while", "until", "npx", "call", "%", "foreach-object", "where-object",
            "invoke-command", "icm", "start-job", "sajb", "-scriptblock"}
PS_BLOCK_KEYWORDS = {"if", "elseif", "while", "foreach", "for", "switch", "until"}
CD_VERBS = {"cd", "chdir", "pushd", "set-location", "sl", "push-location"}
TEXT_VERBS = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "findstr", "select-string", "sls", "write-host",
              "write-output", "write-error", "cat", "type", "get-content", "gc", "less", "more", "head", "tail"}
GIT_TEXT_SUBS = {"commit", "log", "grep", "show", "tag", "notes"}
CODE_RUNNERS = {"py", "node", "deno", "bun"}
DATA_DIRS = ("data", "ledgers")
LINK_SCAN_LIMIT, CHECK_SECONDS = 20000, 6.0  # the plugin's hook timeout is 10 s
GLOB_CAP, GLOB_CAP_FILES = 200, 2000
_deadline = [0.0]


class CheckTimeout(Exception):
    pass


def check_seconds():
    """CHECK_SECONDS, or less from MORADIN_DELETE_CHECK_SECONDS (tests); a non-number is ignored."""
    try:
        return min(CHECK_SECONDS, float(os.environ.get("MORADIN_DELETE_CHECK_SECONDS") or CHECK_SECONDS))
    except ValueError:
        return CHECK_SECONDS


def check_time():
    if time.monotonic() > _deadline[0]:
        raise CheckTimeout()


def split_commands(cmd, shell):
    """Simple commands of a line: split on ; && || | & and newlines, never inside quotes."""
    out, cur, quote, i = [], [], None, 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            cur.append(c)
            if c == "\\" and quote == '"' and shell == "bash" and i + 1 < len(cmd):
                cur.append(cmd[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
            cur.append(c)
        elif c in ";|\n" or (c == "&" and cmd[i + 1:i + 2] != ">" and not "".join(cur).endswith(">")):
            out.append("".join(cur))
            cur = []
            if cmd[i + 1:i + 2] == c:
                i += 1  # && ||
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [s.strip() for s in out if s.strip()]


def shell_words(segment, shell="bash"):
    import shlex
    if shell == "bash":
        segment = segment.replace("\\ ", "\x01")  # Git Bash: my\ dir is one word
    try:
        words = shlex.split(segment, posix=False)  # keeps backslashes: C:\x stays C:\x
    except ValueError:
        words = segment.split()
    words = [w[1:-1] if len(w) >= 2 and w[0] == w[-1] and w[0] in "'\"" else w for w in words]
    return [w.replace("\x01", " ") for w in words]


def strip_prefix(words, shell):
    """Drop what only wraps a command: ( { then do, VAR=x, env, timeout, nice, xargs, `$x =`,
    PowerShell `if (...) {`. Returns (words, came through xargs)."""
    words, via_xargs = list(words), False
    while words:
        w, low = words[0], words[0].lower()
        if low in PS_BLOCK_KEYWORDS and len(words) > 1 and words[1].startswith("("):
            depth, i = 0, 1
            while i < len(words):
                depth += words[i].count("(") - words[i].count(")")
                i += 1
                if depth <= 0:
                    break
            words = words[i:]
        elif low in WRAPPERS or low in (")", "}", "{"):
            words = words[1:]
        elif w[:1] in "({" and len(w) > 1 and not w.startswith("${"):
            words[0] = w.lstrip("({")
        elif re.fullmatch(r"[A-Za-z_]\w*=.*", w) and shell == "bash":
            words = words[1:]
        elif re.fullmatch(r"\$[\w:]+", w) and len(words) > 1 and words[1] in ("=", "+=", "-="):
            words = words[2:]
        elif re.fullmatch(r"\$[\w:]+=.+", w):
            words[0] = w.split("=", 1)[1]
        elif low == "env":
            words = words[1:]
            while words and (words[0].startswith("-") or re.fullmatch(r"[A-Za-z_]\w*=.*", words[0])):
                words = words[2:] if words[0] in ("-u", "--unset", "-C", "--chdir") else words[1:]
        elif low == "timeout":
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[2:] if words[0] in ("-s", "--signal", "-k", "--kill-after") else words[1:]
            if words and re.fullmatch(r"\d+(\.\d+)?[smhd]?", words[0]):
                words = words[1:]
        elif low == "nice":
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[2:] if words[0] == "-n" else words[1:]
        elif low == "xargs":
            via_xargs, words = True, words[1:]
            while words and words[0].startswith("-"):
                words = words[2:] if words[0] in ("-I", "-n", "-P", "-L", "-l", "-s", "-d", "-E", "-a") else words[1:]
        else:
            break
    while words and words[-1] in (")", "}", ";"):
        words = words[:-1]
    if words and words[-1].count(")") > words[-1].count("("):
        words[-1] = words[-1].rstrip(")")
    if words and words[-1].endswith("}") and not "{" in words[-1]:
        words[-1] = words[-1].rstrip("}")
    return [w for w in words if w], via_xargs


def resolve_path(tok, cwd):
    """Absolute path a shell word names, or None when it can't be known (a variable)."""
    home = os.path.expanduser("~")
    t = re.sub(r"(?i)^(~|\$HOME|\$\{HOME\}|\$env:USERPROFILE|%USERPROFILE%)(?=$|[\\/])", lambda m: home, tok.strip())
    # \\?\C:\x, \\.\C:\x, \\localhost\C$\x: the same disk under another name
    hosts = r"localhost|127\.0\.0\.1|" + re.escape(platform_node())
    t = re.sub(r"(?i)^(?:\\\\|//)(?:[?.][\\/](?=[a-z]:)|(?:" + hosts + r")[\\/]([a-z])\$(?=$|[\\/]))",
               lambda m: (m.group(1) + ":") if m.group(1) else "", t)
    if not t or re.search(r"[$%`]", t):
        return None
    m = re.match(r"^/([a-zA-Z])(/|$)", t)
    if m and os.name == "nt":
        t = m.group(1).upper() + ":/" + t[3:]  # Git Bash /c/Users -> C:/Users
    if not os.path.isabs(t):
        if not cwd:
            return None
        t = os.path.join(cwd, t)
    return os.path.normpath(t)


def platform_node():
    import platform
    return platform.node() or "localhost"


def is_link(path):
    """A symlink, junction or other reparse point; never followed."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)


def points_inside(link, real_root):
    try:
        real = os.path.normcase(os.path.realpath(link))
    except (OSError, ValueError):
        return False
    return real == real_root or real.startswith(real_root.rstrip(os.sep) + os.sep)


def scan_tree(root):
    """(first link pointing outside root, linked-worktree .git files, complete) under root,
    breadth first, never entering a link. Links into root itself (pnpm's node_modules) are fine."""
    real_root = os.path.normcase(os.path.realpath(root))
    queue, seen, gitfiles = [root], 0, []
    while queue:
        check_time()
        here = queue.pop(0)
        try:
            with os.scandir(here) as it:
                entries = list(it)
        except OSError:
            return None, gitfiles, False  # unreadable: a link could hide there
        for e in entries:
            seen += 1
            if seen > LINK_SCAN_LIMIT:
                return None, gitfiles, False
            if seen % 500 == 0:
                check_time()
            try:
                st = e.stat(follow_symlinks=False)
            except OSError:
                return None, gitfiles, False
            if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
                if not points_inside(e.path, real_root):
                    return e.path, gitfiles, True
            elif stat.S_ISDIR(st.st_mode):
                if e.name.lower() != ".git":
                    queue.append(e.path)
            elif e.name.lower() == ".git":
                gitfiles.append(e.path)
    return None, gitfiles, True


def checkout_roots(path):
    """[checkout root, main checkout root] of the git checkout holding path (either may be missing)."""
    p = Path(path)
    for d in [p, *p.parents][:15]:
        g = d / ".git"
        if g.is_dir():
            return [d]
        if g.is_file():
            try:
                m = re.search(r"gitdir:\s*(.+)", g.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                m = None
            roots = [d]
            if m:
                gitdir = Path(m.group(1).strip())
                gitdir = gitdir if gitdir.is_absolute() else d / gitdir
                if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name.lower() == ".git":
                    roots.append(gitdir.parent.parent.parent)  # <main>/.git/worktrees/<name>
            return roots
    return []


def find_remover(*paths):
    """The repo's tools/rmtree_safe.py for any of these paths (their checkout, its main checkout,
    or `X` for a folder under `X-wt`), or None."""
    for path in paths:
        if not path:
            continue
        check_time()
        p = Path(path)
        cands = checkout_roots(path)
        cands += [d.parent / d.name[:-3] for d in [p, *p.parents] if d.name.lower().endswith("-wt") and len(d.name) > 3]
        for c in cands:
            tool = c / SAFE_REMOVER
            if tool.is_file():
                return tool
    return None


def in_worktree_area(path):
    p = Path(path)
    return any(d.name.lower().endswith("-wt") or (d / ".git").is_file() for d in [p, *p.parents])


def removal_advice(path, tool=None):
    tool = tool or find_remover(path)
    if tool:
        return (f"Use the safe remover, which never follows a link: python \"{tool}\" \"{path}\" --dry-run, "
                "then the same without --dry-run.")
    return (f"List its links (cmd /c dir /AL /S \"{path}\"), remove each with cmd /c rmdir \"<link>\" "
            "(no /s: that drops the link, never its target), list again, then delete.")


def delete_risk(target, recursive=True, bulk=False):
    """Why deleting target can delete files that live elsewhere (or project data), or None."""
    if not os.path.lexists(target):
        return None
    if is_link(target):
        if not recursive:
            return None  # rm <link> drops the link only
        return (f"{target} is a junction or link. Remove only the link with: cmd /c rmdir \"{target}\" "
                "(no /s); a recursive delete can empty the folder it points to.")
    p = Path(target)
    for d in p.parents:
        if is_link(d):
            return (f"{target} is reached through the junction {d}: deleting it deletes the real files. "
                    f"Remove the link first with: cmd /c rmdir \"{d}\" (no /s).")
    if recursive or bulk:
        for d in [p, *p.parents]:
            if d.name.lower() in DATA_DIRS and (d.parent / ".git").exists():
                return (f"{target} is inside the project's {d.name}/ folder ({d}). Bulk deletes there are the "
                        "operator's call: ask them, naming the exact folder.")
    if not recursive or not p.is_dir():
        return None
    link, gitfiles, complete = scan_tree(target)
    if link:
        return f"{target} holds the link {link}, which points outside it; a recursive delete can follow it. {removal_advice(target)}"
    worktrees = [target] * (p / ".git").is_file() + [os.path.dirname(g) for g in gitfiles]
    for wt in worktrees:
        tool = find_remover(wt)
        if tool:
            return f"{target} is or holds a git worktree of a repo that removes worktrees only with its tool. {removal_advice(target, tool)}"
    if not complete and in_worktree_area(target):
        return (f"{target} is in a worktree or *-wt folder too big or unreadable to check for links. "
                f"{removal_advice(target)}")
    return None


def worktree_text_risk(seg, verb, args, cwd, shell):
    """Block message when this command says `worktree remove|prune` (any wrapping: env, xargs,
    subprocess lists, Start-Process) where that can follow a junction, else None."""
    if not WORKTREE_TEXT.search(seg):
        return None
    if verb in TEXT_VERBS and not re.search(r"\$\(|`", seg):
        return None  # echo/grep of the words
    if verb == "git":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
        if i < len(args) and args[i].lower() in GIT_TEXT_SUBS:
            return None  # git commit -m "...worktree remove..."
    tokens = list(dict.fromkeys(shell_words(seg, shell) + re.split(r"[\s'\",\[\]()]+", seg)))[:60]
    paths = [p for p in (resolve_path(t, cwd) for t in tokens if t and not t.startswith("-")) if p]
    # git -C <repo> runs in <repo>, whatever the cwd; the paths in the command still count
    repos = [resolve_path(r, cwd) for r in re.findall(r"(?:^|[\s'\",])-C['\",\s]+([^\s'\",]+)", seg)] or [cwd]
    tool = find_remover(*repos, *[p for p in paths if os.path.lexists(p)])
    for m in WORKTREE_TEXT.finditer(seg):
        tail = re.split(r"[;&|\n]", seg[m.end():], 1)[0]
        if m.group(1).lower() == "prune":
            if tool and not DRY_RUN.search(tail):
                return ("this repo removes worktrees only with its safe remover, which drops each worktree's own admin "
                        f"entry; a repo-wide prune is the operator's call. See what is stale: python \"{tool}\" "
                        "--check-worktrees, or git worktree prune --dry-run.")
            continue
        targets = [p for p in (resolve_path(t, cwd) for t in shell_words(tail, shell) + re.split(r"[\s'\",\[\]()]+", tail)
                               if t and not t.startswith("-")) if p]
        shown = next((t for t in targets if os.path.isdir(t)), None) or "<absolute worktree path>"
        if tool:
            return f"git worktree remove follows junctions inside the worktree (incident 2026-12-18). {removal_advice(shown, tool)}"
        for t in dict.fromkeys(targets):
            if os.path.isdir(t) and not is_link(t):
                link, _, complete = scan_tree(t)
                if link or not complete:
                    why = f"it holds the link {link}" if link else "it is too big or unreadable to check for links"
                    return f"git worktree remove follows junctions and {why}. {removal_advice(t)}"
    return None


def inner_command(verb, seg):
    """(command text, shell) run by cmd /c, powershell -Command or bash -c, else None."""
    sh = (r"\s-[a-zA-Z]*c\s+(.*)", "bash")
    pats = {"cmd": (r"(?i)\s/+[ck]\s+(.*)", "cmd"), "powershell": (r"(?i)\s-(?:c|command)\s+(.*)", "powershell"),
            "pwsh": (r"(?i)\s-(?:c|command)\s+(.*)", "powershell"), "bash": sh, "sh": sh, "zsh": sh, "dash": sh}
    if verb not in pats:
        return None
    m = re.search(pats[verb][0], seg, re.S)
    if not m:
        return None
    text = m.group(1).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        text = text[1:-1]
    return text, pats[verb][1]


def delete_targets(verb, args, shell):
    """(paths a command deletes, as typed; recursive?)."""
    if verb in ("rimraf", "del-cli", "trash"):
        return [a for a in args if not a.startswith("-")], True
    if verb not in REMOVE_VERBS:
        return [], False
    flat = []
    for a in args:
        flat += re.findall(r"/[a-zA-Z]", a) if CMD_SWITCHES.fullmatch(a) else [a]
    recursive = any(a.lower() == "/s" for a in flat) or any(RECURSE_FLAG.fullmatch(a) for a in flat)
    targets, skip, after_dashes = [], False, False
    for a in flat:
        if skip:
            skip = False
            continue
        if after_dashes or not (a.startswith("-") or re.fullmatch(r"/[a-zA-Z]", a)):
            if not re.search(r"[<>]", a):
                targets += a.split(",") if shell == "powershell" else [a]
            continue
        if a == "--":
            after_dashes = True
        elif a.lower() in PS_VALUE_PARAMS:
            skip = True
        elif ":" in a and not RECURSE_FLAG.fullmatch(a):
            targets.append(a.split(":", 1)[1])  # -Path:C:\x
    return [t.strip("'\"") for t in targets if t.strip("'\"")], recursive


def code_deletes(text):
    """(paths, shell commands) deleted or run by code in the command: shutil.rmtree (any alias),
    fs.rmSync, rimraf, os.system, subprocess."""
    names = [CODE_DELETE] + [re.escape(a) for a in re.findall(r"\b(?:rmtree|rmSync|rimraf)\s+as\s+(\w+)", text)]
    paths, called = [], False
    for n in names:
        for m in re.finditer(r"(?<![\w])" + n + r"\s*\(", text):
            called = True
            a = re.match(CODE_ARG, text[m.end():], re.S)
            if a:
                paths.append(a.group(2))
    for m in re.finditer(r"(?i)::delete\(\s*(['\"])(.*?)\1\s*,\s*\$true", text):  # [IO.Directory]::Delete(p, $true)
        paths.append(m.group(2))
    if called and not paths:  # rmtree(p): judge every string in the code
        paths = [m.group(2) for m in re.finditer(r"[rRbuUf]?(['\"])([^'\"\n]{1,260})\1", text)]
    shells = []
    for m in CODE_SHELL.finditer(text):
        if m.group(1).startswith("["):
            shells.append(" ".join(x[1] for x in re.findall(r"(['\"])(.*?)\1", m.group(1))))
        else:
            shells.append(m.group(4))
    return paths, shells


def decoded_texts(cmd):
    """Text of base64 tokens in the command (PowerShell -EncodedCommand is UTF-16LE)."""
    import base64
    out = []
    for tok in re.findall(r"[A-Za-z0-9+/]{12,}={0,2}", cmd)[:20]:
        try:
            raw = base64.b64decode(tok + "=" * (-len(tok) % 4))
        except ValueError:
            continue
        out += [raw.decode("utf-16-le", "ignore"), raw.decode("utf-8", "ignore")]
    return out


def judge(targets, recursive, cwd):
    multi = len(targets) > 1
    for raw in targets:
        path = resolve_path(raw, cwd)
        if not path:
            continue
        wild = bool(GLOB_CHARS & set(path))
        if wild:
            cap = GLOB_CAP if recursive else GLOB_CAP_FILES
            paths = []
            for p in glob.iglob(path):
                paths.append(p)
                if len(paths) > cap:
                    return (f"{raw} matches more than {cap} paths, too many to check for links in time. "
                            "Delete by exact folder, or in smaller batches.")
                if len(paths) % 100 == 0:
                    check_time()
        else:
            paths = [path]
        for p in paths:
            check_time()
            why = delete_risk(p, recursive, bulk=wild or multi)
            if why:
                kind = "recursive delete" if recursive else "delete"
                return f"{kind} that can follow a junction or hit project data. {why}"
    return None


def comment_free(tail):
    """Text before an unquoted # that starts a word (a bash or PowerShell comment)."""
    quote = None
    for i, c in enumerate(tail):
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or tail[i - 1].isspace()):
            return tail[:i]
    return tail


def robocopy_calls(text):
    """(start, end, own text) of each robocopy call: up to the end of its simple command, comment dropped."""
    out = []
    for m in ROBOCOPY.finditer(text):
        tail = comment_free(re.split(r"[;|&\n}]", text[m.end():], 1)[0])
        out.append((m.start(), m.end() + len(tail), tail))
    return out


def loose_mirror(text, calls):
    """A MIR/PURGE switch outside every robocopy call's own text: held in a variable or an alias."""
    return any(not any(s <= mm.start() < e for s, e, _ in calls) for mm in ROBO_MIRROR.finditer(text))


def robocopy_text_risk(text):
    """Script text with robocopy MIR/PURGE (any spelling) and no /XJ|/XJD on that call."""
    calls = robocopy_calls(text)
    return bool(calls) and (loose_mirror(text, calls) or any(
        ROBO_MIRROR.search(t) and not ROBO_NO_JUNCTIONS.search(t) for _, _, t in calls))


def robocopy_risk(cmd, cwd):
    """Blanket rule: robocopy with MIR/PURGE (any of / // - spellings, any wrapper) deletes what its
    source lacks in the destination and follows junctions there. Block unless /XJ or /XJD, or the
    destination is one clean word that doesn't exist or is a scratch folder with no links. /MOV(E)
    deletes its source the same way; /JOB reads switches this check can't see."""
    calls = robocopy_calls(cmd)
    if not calls:
        return None
    fix = "Add /XJ (skip junctions), or name a plain scratch folder as one plain word."
    if loose_mirror(cmd, calls):
        return ("robocopy /MIR or /PURGE (any spelling) deletes whatever the source lacks in its destination and follows "
                f"junctions there, and here the switch is held apart from the robocopy call (a variable, an alias). {fix}")
    cd = re.search(r"(?i)(^|[\s;&|({])(cd|chdir|pushd|set-location|sl|push-location)\s", cmd)

    def where(raw):
        if not raw or not CLEAN_WORD.fullmatch(raw):
            return None  # $dst, "a","b", ['x'], (x): not one plain word
        p = resolve_path(raw, cwd)
        return None if p and cd and not os.path.isabs(raw) else p  # relative to a folder the command changes into

    def folder_risk(p, role):
        if not p:
            return f"its {role} isn't one plain word that can be checked"
        if not os.path.lexists(p):
            return None
        why = delete_risk(p, True, bulk=True)
        if not why and os.path.isdir(p) and not is_link(p):
            _, _, complete = scan_tree(p)
            why = None if complete else f"{p} is too big or unreadable to check for links"
        return why

    for _, _, tail in calls:
        mirror, move, job = ROBO_MIRROR.search(tail), ROBO_MOVE.search(tail), ROBO_JOB.search(tail)
        if not (mirror or move or job) or ROBO_NO_JUNCTIONS.search(tail):
            continue
        plain = [w for w in shell_words(tail, "bash") if w and not ROBO_SWITCH.match(w.strip("'\"()"))]
        src = where(plain[0]) if plain else None
        dest = where(plain[1]) if len(plain) >= 2 else None
        if job and (ctx_tool()[0] or not dest or in_worktree_area(dest)):
            return ("robocopy /JOB reads more switches (perhaps /MIR or /PURGE) from a job file this check can't see, "
                    f"in a repo that removes worktrees only with its tool or toward a worktree. Type the switches out, with /XJ.")
        why = folder_risk(dest, "destination") if mirror else None
        if why:
            return ("robocopy /MIR or /PURGE (any spelling) deletes whatever the source lacks in its destination and "
                    f"follows junctions there: {why}. {fix}")
        why = folder_risk(src, "source") if move else None
        if why:
            return f"robocopy /MOV or /MOVE deletes its source after copying and can follow junctions there: {why}. {fix}"
    return None


def tool_repo_remover(cmd, cwd, shell):
    """(safe remover, a worktree the command names) for any repo the command can act on: every -C (stacked -C resolved as git
    does), the cwd unless every line naming a worktree has its own -C, any existing path in it."""
    repos, need_cwd = [], False
    for seg in split_commands(cmd, shell):
        here = cwd
        cs = re.findall(r"(?:^|[\s'\",])-C['\",\s]+([^\s'\",;|&)]+)", seg)
        for c in cs:
            here = resolve_path(c, here) or here
            repos.append(here)
        if WORKTREE_WORD.search(re.sub(r"['\"\\`]", "", seg)) and not cs:
            need_cwd = True
    if need_cwd or not repos:
        repos.append(cwd)
    tokens = list(dict.fromkeys(t for t in re.split(r"[\s'\",\[\]()=;|&]+", cmd) if t and not t.startswith("-")))[:80]
    paths = [p for p in (resolve_path(t, cwd) for t in tokens) if p and os.path.lexists(p)]
    shown = next((p for p in paths if os.path.isfile(os.path.join(p, ".git"))), "<worktree folder>")
    return find_remover(*repos, *paths), shown


_ctx = {}  # the command being checked; its tool repo is looked up once, when a rule needs it


def ctx_tool():
    if "tool" not in _ctx:
        _ctx["tool"] = tool_repo_remover(_ctx["cmd"], _ctx["cwd"], _ctx["shell"])
    return _ctx["tool"]


def tool_repo_message(tool, shown, said):
    return (f"this repo removes worktrees only with its safe remover ({tool}), and the command says {said}. Remove a worktree "
            f"with: python \"{tool}\" \"{shown}\" --dry-run, then without --dry-run; see stale ones with python \"{tool}\" "
            "--check-worktrees. If this was only text (a commit message, grep, a note), reword it so `worktree` isn't "
            "right next to remove/prune, or write it to a file outside the repo.")


def worktree_blanket_risk(cmd, cwd, shell):
    """In a repo with the safe remover: `worktree` right next to remove/prune anywhere in the raw text
    (heredoc bodies and quoted text too: a script written here can run later); prune -n passes."""
    for m in WORKTREE_ADJACENT.finditer(cmd):
        line = re.split(r"[\n;|&]", cmd[m.end():], 1)[0]
        if m.group(1).lower() == "prune" and DRY_RUN.search(line):
            continue
        tool, shown = ctx_tool()
        return tool_repo_message(tool, shown, f"`worktree {m.group(1).lower()}`") if tool else None
    return None


def git_calls(seg, shell):
    """Argument lists of the git calls in one simple command: git as its command (after wrappers),
    or the program Start-Process runs. Words are read as the shell would (quotes joined, escapes dropped)."""
    import shlex
    try:
        words = shlex.split(seg, posix=True)
    except ValueError:
        words = seg.split()
    words, _ = strip_prefix(words, shell)
    if not words:
        return []
    base = lambda w: re.sub(r"\.exe$", "", re.split(r"[\\/]", re.sub(r"['\"]", "", w))[-1].lower())
    verb = base(words[0])
    if verb == "git":
        args = words[1:]
        return [[p for a in args for p in a.split(",") if p] if shell == "powershell" else args]
    if verb in START_PROCESS:
        at = next((i for i, w in enumerate(words) if base(w) == "git"), None)
        if at is None:
            return []
        rest = words[at + 1:]
        lows = [w.lower() for w in rest]
        for flag in ("-argumentlist", "-args", "-a"):
            if flag in lows:
                rest = rest[lows.index(flag) + 1:]
                break
        return [[p for a in rest for p in re.split(r"[,\s]+", a) if p]]
    return []


def git_call_risk(seg, shell):
    """Each git call's subcommand: the first word after git's own options, quotes and backslashes
    stripped. In a tool repo `worktree` must be followed by list/add/lock/unlock/move/repair (or prune -n),
    and a subcommand word holding $ ( or ` blocks. Elsewhere `git worktree` with a subcommand not typed
    plainly blocks (git worktree remove itself is judged on disk later)."""
    strip_q = lambda w: re.sub(r"['\"\\]", "", w)
    for args in git_calls(seg, shell):
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in GIT_VALUE_OPTS else 1
        if i >= len(args):
            continue
        raw_sub, sub = args[i], strip_q(args[i]).lower()
        if sub != "worktree" and not UNCHECKABLE.search(raw_sub):
            continue
        tool, shown = ctx_tool()
        if tool:
            nxt_raw = args[i + 1] if i + 1 < len(args) else ""
            nxt = strip_q(nxt_raw).lower()
            if UNCHECKABLE.search(raw_sub) or UNCHECKABLE.search(nxt_raw):
                return tool_repo_message(tool, shown, "a git subcommand that isn't typed plainly (a variable, $(...), "
                                         "a backtick or parentheses), which can't be checked")
            if nxt in SAFE_WORKTREE_SUBS or nxt in ("", "-h", "--help"):
                continue
            if nxt == "prune" and any(re.fullmatch(DRY_RUN_WORD, strip_q(a)) for a in args[i + 2:]):
                continue
            return tool_repo_message(tool, shown, f"`git worktree {nxt}`")
        if sub == "worktree":
            g = WORKTREE_WORD.search(seg)
            if g and not LITERAL_SUBS.match(seg[g.end():]):
                return ("`git worktree` with a subcommand that isn't typed plainly (quotes, escapes or a variable) "
                        "can't be checked for junctions. Type it plainly: git worktree list|add|remove|prune ...")
    return None


def content_worktree_risk(inp, path):
    """Write/Edit of a file in a repo with the safe remover or a temp folder whose text says
    `worktree remove|prune` (adjacent) or robocopy MIR/PURGE without /XJ. Notes (.md .txt .rst) and the
    repo's own tools/rmtree_safe.py pass; anything else can be run (package.json scripts, .yml, git hooks)."""
    full = os.path.normcase(os.path.abspath(path))
    if os.path.splitext(full)[1] in NOTE_EXTS:
        return None
    roots = checkout_roots(os.path.dirname(full))
    if roots and full == os.path.normcase(os.path.abspath(roots[0] / SAFE_REMOVER)):
        return None  # the repo's own tool, which names these commands in its messages
    texts = [inp.get("content"), inp.get("new_string"), inp.get("new_source")]
    texts += [e.get("new_string") for e in inp.get("edits") or [] if isinstance(e, dict)]
    text = "\n".join(t for t in texts if isinstance(t, str))
    said = None
    for m in WORKTREE_ADJACENT.finditer(text):
        if m.group(1).lower() == "remove" or not DRY_RUN.search(text[m.end():].split("\n", 1)[0]):
            said = f"`worktree {m.group(1).lower()}`"
            break
    if not said and robocopy_text_risk(text):
        said = "robocopy /MIR or /PURGE without /XJ"
    if not said:
        return None
    temp = os.path.normcase(os.path.realpath(tempfile.gettempdir()))
    _deadline[0] = time.monotonic() + CHECK_SECONDS
    tool = find_remover(os.path.dirname(full))
    if tool or full.startswith(temp + os.sep) or "scratchpad" in Path(full).parts:
        where = f"a repo that removes worktrees only with {tool}" if tool else "a temp or scratch folder"
        return (f"{path} is in {where}, and it says {said}: a script written here can run later and follow a "
                "junction (incident 2026-12-18). Use the repo's safe remover (or /XJ) in scripts; if this is only text, "
                "put it in a .md note, write it outside the repo, or reword it.")
    return None


def find_deletes(args):
    """(start folders, follows links?, deletes?, literal paths given to -exec rm, are those recursive?)."""
    i, follow = 0, False
    while i < len(args) and args[i] in ("-H", "-L", "-P", "-O0", "-O1", "-O2", "-O3"):
        follow = follow or args[i] == "-L"
        i += 1
    starts = []
    while i < len(args) and not args[i].startswith(("-", "(", "!", "\\(")):
        starts.append(args[i])
        i += 1
    low = [a.lower() for a in args]
    follow = follow or "-follow" in low
    deletes, rm_paths, rm_rec = "-delete" in low, [], False
    for j in range(len(low)):
        if low[j] in ("-exec", "-execdir", "-ok", "-okdir") and j + 1 < len(low):
            verb = re.sub(r"\.exe$", "", re.split(r"[\\/]", low[j + 1])[-1])
            if verb not in REMOVE_VERBS:
                continue
            deletes = True
            seq = []
            for a in args[j + 2:]:
                if a in (";", "\;", "+"):
                    break
                seq.append(a)
            t, r = delete_targets(verb, seq, "bash")
            rm_paths += [x for x in t if "{}" not in x]
            rm_rec = rm_rec or r
    return starts or ["."], follow, deletes, rm_paths, rm_rec


def find_risk(args, cwd):
    starts, follow, deletes, rm_paths, rm_rec = find_deletes(args)
    if not deletes:
        return None
    if follow:  # -L/-follow: find walks into links
        return judge(starts, True, cwd)
    for raw in starts:  # find never enters a link below its start folders; the start itself can be one
        p = resolve_path(raw, cwd)
        if p and is_link(p):
            return f"find deletes inside {p}, which is a junction or link: the files deleted are the real ones."
        why = p and delete_risk(p, False, bulk=True)
        if why:
            return f"delete that can follow a junction or hit project data. {why}"
    return judge(rm_paths, rm_rec, cwd)


HEREDOC = re.compile(r"^([^\n]*?)<<-?[ \t]*(['\"]?)(\w+)\2[^\n]*\n(.*?)(?:\n|^)[ \t]*\3[ \t]*(?=\n|$)", re.S | re.M)
HEREDOC_RUNNERS = re.compile(r"(?i)(^|[\s/\\|&;(])(bash|sh|zsh|dash|python\w*|py|node|deno|bun|perl|ruby|powershell|pwsh|cmd|"
                             r"source|xargs|eval|iex|exec|env|sudo|\.)(\.exe)?(\s|$)")


def drop_text_heredocs(cmd):
    """A heredoc read as text (git commit -F -, cat > notes.md) can't delete anything: drop its body.
    Bodies fed to a shell or an interpreter stay."""
    return HEREDOC.sub(lambda m: m.group(0) if HEREDOC_RUNNERS.search(m.group(0).split("\n", 1)[0]) else m.group(1), cmd)


def risky_delete(cmd, cwd, shell="bash", depth=0):
    """Block message for a command that deletes a worktree or files in a way that can follow a
    junction, else None. Paths held in variables can't be judged and pass. Raises CheckTimeout when
    the check runs past its deadline, and other errors on input it can't read: both block."""
    if depth == 0:
        _deadline[0] = time.monotonic() + check_seconds()
        if "\x00" in cmd or SURROGATE.search(cmd):
            raise ValueError("NUL or unpaired surrogate in the command")
        _ctx.clear()
        _ctx.update(cmd=cmd, cwd=cwd, shell=shell)
        msg = robocopy_risk(cmd, cwd) or worktree_blanket_risk(cmd, cwd, shell)  # raw text, heredocs included
        if msg:
            return msg
    if shell == "bash":
        cmd = drop_text_heredocs(cmd)
    if not (DELETE_HINT.search(cmd) or ENCODED.search(cmd)):
        return None
    if "\x00" in cmd or SURROGATE.search(cmd):
        raise ValueError("NUL or unpaired surrogate in the command")
    if ENCODED.search(cmd) and any(DELETE_WORDS.search(t) for t in [cmd] + decoded_texts(cmd)):
        return ("an encoded or evaluated command (-EncodedCommand, base64 -d, iex, eval) that deletes or removes "
                "a worktree can't be checked for junctions. Run the delete as a plain command.")
    segs = split_commands(cmd, shell)
    if depth == 0 and len(segs) == 1:
        words = shell_words(segs[0], shell)
        verb = re.split(r"[\\/]", words[0])[-1].lower() if words else ""
        if (verb.startswith("python") or verb == "py") and len(words) > 1 \
                and words[1].replace("\\", "/").endswith(SAFE_REMOVER.split("/")[-1]):
            return None  # just the safe remover itself
    start_cwd, code_cwd, prev, prev_seg = cwd, None, [], ""
    for seg in segs:
        check_time()
        words, via_xargs = strip_prefix(shell_words(seg, shell), shell)
        if not words:
            prev, prev_seg = [], ""
            continue
        verb = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1].lower())
        args = words[1:]
        if verb in CD_VERBS:
            dest = [a for a in args if not a.startswith("-") and a.lower() != "/d"]
            cwd = resolve_path(dest[0], cwd) if dest else cwd
            continue
        msg = git_call_risk(seg, shell)
        if msg:
            return msg
        msg = worktree_text_risk(seg, verb, args, cwd, shell)
        if msg:
            return msg
        if code_cwd is None and (verb.startswith("python") or verb in CODE_RUNNERS):
            code_cwd = cwd
        inner = inner_command(verb, seg) if depth < 3 else None
        if inner:
            msg = risky_delete(inner[0], cwd, inner[1], depth + 1)
            if msg:
                return msg
            prev, prev_seg = words, seg
            continue
        if verb == "find":
            msg = find_risk(args, cwd)
            if msg:
                return msg
            prev, prev_seg = words, seg
            continue
        targets, recursive = delete_targets(verb, args, shell)
        if via_xargs and not targets and (recursive or verb in REMOVE_VERBS):
            targets = [w for w in prev[1:] if not w.startswith("-")]  # find X | xargs rm -rf
        if shell == "powershell" and recursive and not targets and verb in REMOVE_VERBS and prev:
            if prev[0].lower() in PS_LIST_VERBS:  # Get-ChildItem X | Remove-Item -Recurse
                skip = False
                for w in prev[1:]:
                    if skip or w.startswith("-"):
                        skip = not skip and w.lower() in PS_VALUE_PARAMS
                        continue
                    targets.append(w)
            elif prev_seg.lstrip()[:1] in ("'", '"'):  # "X" | Remove-Item -Recurse
                targets = [w for w in prev if not w.startswith("-")]
        msg = judge(targets, recursive, cwd)
        if msg:
            return msg
        prev, prev_seg = words, seg
    if shell == "powershell":
        msg = judge([m.group(2) for m in PS_DOT_DELETE.finditer(cmd)], True, start_cwd)  # (Get-Item X).Delete($true)
        if msg:
            return msg
    if CODE_HINT.search(cmd):
        here = code_cwd or start_cwd
        paths, shells = code_deletes(cmd)
        msg = judge(paths, True, here)
        if msg:
            return msg
        for inner in shells[:10] if depth < 3 else []:
            msg = risky_delete(inner, here, "bash", depth + 1)
            if msg:
                return msg
    return None


# ---------- stopping processes by name ----------
# Incident 2026-12-19: an agent ran `taskkill /F /IM python.exe` to stop its own stuck test and
# killed every Python process on the PC (other sessions' tests, cloud clients). Stopping by PID
# is allowed; anything that picks processes by name (or lists them and kills what it found) is not.

KILL_BY_NAME_MSG = ("stops processes by name, which kills other sessions' work too. Stop only your own process "
                    "by its PID (taskkill /PID n /T, Stop-Process -Id n).")
_W = r"(?<![\w.$-])%s(?:\.exe)?(?![\w.-])"
TASKKILL = re.compile(r"(?i)" + _W % "taskkill")
TK_SWITCH = r"(?:^|(?<=[\s'\",\[(]))(?:/{1,2}|-)%s(?=$|[\s'\",:\])])"
TK_IMAGE = re.compile(r"(?i)" + TK_SWITCH % "im")
TK_FILTER = re.compile(r"(?i)" + TK_SWITCH % "fi" + r"[\s'\",]*([^/'\"\]]*)")
PKILL = re.compile(r"(?i)(?:^|(?<=[\s'\"(\[`=]))(?:pkill|killall)(?:\.exe)?(?![\w.-])")  # also in code: ['pkill', ...]
TK_PID_FILTER = re.compile(r"(?i)\s*pid\s+eq\s+\d+\s*$")
STOP_PROC = re.compile(r"(?i)" + _W % "(?:stop-process|spps|kill)")
PS_NAME_PARAM = re.compile(r"(?i)(?:^|(?<=[\s'\",(]))-(?:na|nam|name|processname)(?=$|[\s:'\",)])")
PS_N_PARAM = re.compile(r"(?i)(?:^|(?<=[\s'\",(]))-n(?=$|[\s:'\",)])")  # PowerShell: -n is -Name; bash kill -n is a signal
WMIC_KILL = re.compile(r"(?i)" + _W % "wmic" + r".*?\bprocess\b(.*?)\b(delete|terminate)\b", re.S)
BY_PID_WHERE = re.compile(r"(?i)^[\s'\"(]*where[\s'\"(]*(?:processid|handle)\s*=\s*['\"]?\d+['\"]?[\s'\")]*(?:call\s*)?$")
KILL_VERBS = {"stop-process", "spps", "kill", "taskkill", "xkill", "remove-ciminstance", "rcie", "remove-wmiobject", "rwmi"}
KILL_METHOD = re.compile(r"(?i)\.(?:kill|terminate)\s*\(|(?:methodname|call)[\s'\"]+terminate\b")
LOOKUP = re.compile(r"(?i)(?:^|(?<=[($`=|{\[]))\s*(?:get-process|gps|ps|pgrep|pidof|tasklist|get-ciminstance|gcim|get-wmiobject|gwmi)"
                    r"(?:\.exe)?(?![\w-])|process_iter|win32_process")
LOOKUP_BY_ID = re.compile(r"(?i)^[^|;)]*?(?:\s-(?:id|pid)\b|\s-p\s*\d|\bprocessid\s*=\s*['\"]?\d)")
PID = re.compile(r"^\d+$")


def _explicit_pid_kill(words, shell):
    """A kill that names only literal PIDs: taskkill /PID 12 /T /F, Stop-Process -Id 12 -Force, kill -9 12."""
    verb = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1].lower()) if words else ""
    args = [a.lower() for a in words[1:]]
    if verb == "taskkill":
        ok, i = False, 0
        while i < len(args):
            a = args[i].lstrip("/-")
            if a == "pid" and i + 1 < len(args) and PID.match(args[i + 1]):
                ok, i = True, i + 2
            elif a in ("f", "t"):
                i += 1
            elif a in ("s", "u", "p"):  # remote system, user, password
                i += 2
            else:
                return False
        return ok
    if verb in ("stop-process", "spps") or (verb == "kill" and shell == "powershell"):
        ids = False
        for i, a in enumerate(args):
            if re.fullmatch(r"-id?", a):
                continue
            if all(PID.match(x) for x in a.split(",") if x):
                ids = True
            elif a not in ("-force", "-f", "-passthru", "-confirm:$false", "-whatif"):
                return False
        return ids
    if verb == "kill":
        rest = [a for a in args if not re.fullmatch(r"-(\d+|[a-z]+)", a) and not a.isalpha()]  # -9, -s KILL
        return bool(rest) and all(re.fullmatch(r"%?\d+", a) for a in rest)
    return False


def _text_only(seg, words):
    """echo/grep of the words, or git commit -m "...": text, not a command that stops anything."""
    if not words:
        return True
    verb = re.split(r"[\\/]", words[0])[-1].lower()
    if verb in TEXT_VERBS and not re.search(r"\$\(|`", seg):
        return True
    if verb == "git":
        args, i = words[1:], 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if args[i] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace") else 1
        return i < len(args) and args[i].lower() in GIT_TEXT_SUBS | {"merge"}  # git merge -m "..."
    return False


def kill_by_name(cmd, shell="bash", depth=0):
    """KILL_BY_NAME_MSG when the command stops processes picked by name, else None."""
    if shell == "bash":
        cmd = drop_text_heredocs(cmd)
    if not re.search(r"(?i)kill|stop-process|spps|terminate|wmic|rcie|rwmi|remove-(?:cim|wmi)", cmd):
        return None
    name_lookup, open_kill = False, False
    for seg in split_commands(cmd, shell):
        words, _ = strip_prefix(shell_words(seg, shell), shell)
        if _text_only(seg, words):
            continue
        verb = re.sub(r"\.exe$", "", re.split(r"[\\/]", words[0])[-1].lower())
        inner = inner_command(verb, seg) if depth < 3 else None
        if inner and kill_by_name(inner[0], inner[1], depth + 1):
            return KILL_BY_NAME_MSG
        ps_kill = shell == "powershell" or verb in ("powershell", "pwsh")
        if verb in ("pkill", "killall") or PKILL.search(seg):
            return KILL_BY_NAME_MSG
        for m in TASKKILL.finditer(seg):
            tail = seg[m.end():]
            if TK_IMAGE.search(tail) or any(not TK_PID_FILTER.match(f) for f in TK_FILTER.findall(tail)):
                return KILL_BY_NAME_MSG
        for m in STOP_PROC.finditer(seg):
            tail = re.split(r"[|;]", seg[m.end():], 1)[0]
            if PS_NAME_PARAM.search(tail) or (ps_kill and PS_N_PARAM.search(tail)):
                return KILL_BY_NAME_MSG
        for m in WMIC_KILL.finditer(seg):
            if not BY_PID_WHERE.match(m.group(1)):
                return KILL_BY_NAME_MSG
        for m in LOOKUP.finditer(seg):
            if not LOOKUP_BY_ID.match(seg[m.end():]):
                name_lookup = True
        if (verb in KILL_VERBS and not _explicit_pid_kill(words, shell)) or KILL_METHOD.search(seg):
            open_kill = True
    if name_lookup and open_kill:  # Get-Process python | Stop-Process, kill $(pgrep python), (gps python).Kill()
        return KILL_BY_NAME_MSG
    return None


# ---------- projects and protected paths ----------

def forge_root(path):
    """The project a path belongs to: the nearest ancestor holding .forge/, or None.
    Moradin is used both from inside a project and from the Moradin folder working on a
    sibling, so the project is found from the file being touched, not from where the session started."""
    try:
        p = Path(path).resolve()
    except (OSError, ValueError):
        return None
    for d in [p, *p.parents][:12]:
        if (d / ".forge").is_dir():
            return d
    return None


def read_text_any(f):
    """Text from a file PowerShell may have written as UTF-16 or UTF-8 with BOM."""
    raw = f.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig", errors="replace")


def protected_patterns(project):
    if not project:
        return []
    f = Path(project) / ".forge" / "protected.txt"
    if not f.exists():
        return []
    out = []
    for line in read_text_any(f).splitlines():
        line = line.strip()
        if line and not line.startswith("#") and line.strip("*/") != "":
            out.append(line.replace("\\", "/"))
    return out


def hits_protected(text, patterns):
    """A pattern matches a whole path segment or host, never a fragment of a word
    (pattern `prod` must not block `build:production`)."""
    for tok in TOKEN_SPLIT.split(text.replace("\\", "/")):
        tok = tok.strip("'\"`;")
        if not tok:
            continue
        for p in patterns:
            if GLOB_CHARS & set(p):
                if fnmatch.fnmatch(tok, p) or fnmatch.fnmatch(tok, "*/" + p):
                    return p
            elif re.search(r"(^|[/:@=])" + re.escape(p) + r"($|[/:?#])", tok):
                return p
    return None


def block(msg):
    msg = msg.encode("utf-8", "backslashreplace").decode("utf-8")  # a lone surrogate must not fail open
    print(f"Blocked by Moradin: {msg}", file=sys.stderr)
    sys.exit(2)


# ---------- per-session state ----------

def session_key(data):
    sid = data.get("session_id") or hashlib.sha1((data.get("transcript_path") or "none").encode()).hexdigest()[:16]
    return re.sub(r"[^A-Za-z0-9_-]", "", sid) or "none"


def state_file(data):
    base = Path(os.environ.get("CLAUDE_PLUGIN_DATA") or tempfile.gettempdir()) / "moradin_sessions"
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{session_key(data)}.json"


def load_state(data):
    try:
        return json.loads(state_file(data).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save_state(data, state):
    f = state_file(data)
    tmp = f.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, f)  # atomic: a concurrent hook never reads half a file


def remember_project(data, project):
    state = load_state(data) or {"start": time.time(), "projects": []}
    if str(project) not in state["projects"]:
        state["projects"].append(str(project))
        save_state(data, state)


STALE_UNCOMMITTED_DAYS = 7


def stale_uncommitted(project):
    """(changed paths, age in days of the oldest) when uncommitted work has sat for a week, else None.

    One project sat 6 months and another 2.5 months with finished work uncommitted; nobody noticed.
    """
    try:
        r = subprocess.run(["git", "-C", str(project), "status", "--porcelain", "-z"],
                           capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0 or not r.stdout:
        return None
    entries = r.stdout.decode("utf-8", "replace").split("\0")
    paths, skip = [], False
    for e in entries:
        if skip:  # the source half of a rename entry
            skip = False
            continue
        if len(e) > 3:
            paths.append(e[3:])
            skip = e[0] in "RC"
    ages = []
    for p in paths:
        try:
            ages.append(time.time() - (project / p).stat().st_mtime)
        except OSError:
            pass  # deleted files have no age; they still count as changes
    oldest = int(max(ages) // 86400) if ages else 0
    return (len(paths), oldest) if oldest >= STALE_UNCOMMITTED_DAYS else None


def reads_live_folder(installed):
    """True when the moradin marketplace is this folder: Claude Code then reads hooks and skills
    from here at session start, so edits since the cached snapshot are not stale (2026-12-07:
    `claude plugin update` said "read from its folder: nothing to update" while this warned)."""
    known = Path(os.environ.get("MORADIN_KNOWN_MARKETPLACES") or installed.parent / "known_marketplaces.json")
    try:
        src = json.loads(known.read_text(encoding="utf-8"))["moradin"]["source"]
        return src.get("source") == "directory" and Path(src["path"]).resolve() == MORADIN_ROOT.resolve()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def stale_plugin():
    """A warning when Claude Code runs an older Moradin than this folder, else None.

    Claude Code installs plugins as a snapshot. On 2026-12-05 sessions ran the 0.3.0 snapshot
    for a day after 0.4.0 shipped: no hooks, and /moradin:build was "Unknown command".
    """
    installed = Path(os.environ.get("MORADIN_INSTALLED_PLUGINS")
                     or Path.home() / ".claude" / "plugins" / "installed_plugins.json")
    try:
        entries = json.loads(installed.read_text(encoding="utf-8"))["plugins"]["moradin@moradin"]
        live = json.loads((MORADIN_ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    fix = "Run: claude plugin marketplace update moradin; claude plugin update moradin@moradin; then restart Claude Code."
    entry = entries[0] if entries else {}
    if entry.get("version") != live.get("version"):
        return f"Moradin plugin is stale: installed {entry.get('version')}, this folder is {live.get('version')}. {fix}"
    sha = entry.get("gitCommitSha")
    if not sha or reads_live_folder(installed):
        return None
    try:
        r = subprocess.run(["git", "-C", str(MORADIN_ROOT), "diff", "--name-only", sha, "HEAD", "--",
                            "hooks", ".claude-plugin", "skills"], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    changed = r.stdout.decode("utf-8", "replace").split() if r.returncode == 0 else []
    if changed:
        return f"Moradin plugin is stale: {len(changed)} hook/skill/manifest file(s) changed since the installed snapshot. {fix}"
    return None


# ---------- events ----------

def session_start(data, project):
    if data.get("source") in ("startup", "clear") or load_state(data) is None:
        save_state(data, {"start": time.time(), "projects": []})
    out = []
    journal = project / ".forge" / "journal.md"
    if journal.exists():
        text = "\n".join(l for l in read_text_any(journal).splitlines()
                         if l.strip() and not l.lstrip().startswith("<!--"))
        out.append(f"Forge journal for {project.name} (where we are; read the rest of .forge/ only when the stage needs it):")
        out.append(text[:1500] + (" …[journal over budget; trim it to 3 lines]" if len(text) > 1500 else ""))
    import budget
    problems = budget.check(project)
    if problems:
        out.append("Context budget (keep instruction files and pipeline state small):")
        out += [f"- {level}: {msg}" for level, msg in problems[:6]]
    stale = stale_uncommitted(project)
    if stale:
        n, days = stale
        out.append(f"Uncommitted work: {n} changed path(s) in {project.name}, the oldest untouched for {days} days. "
                   "Tell the operator, then commit what shipped or drop what didn't; git can't restore what was never committed.")
    plugin = stale_plugin()
    if plugin:
        out.append(plugin + " Tell the operator before recommending any /moradin command.")
    if out:
        print("\n".join(out))


def pre_tool(data, project):
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    if tool in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit", "Grep"):
        path = inp.get("file_path") or inp.get("notebook_path") or inp.get("path") or ""
        if not path:
            return
        if is_secret_path(path):
            block(f"{path} holds secrets (design law 8). The agent never reads or writes keys. "
                  "Ask the operator to do this step, or work from a .env.example.")
        hit = hits_protected(path, protected_patterns(forge_root(path) or project))
        if hit:
            block(f"{path} matches protected pattern '{hit}' in .forge/protected.txt (production). Ask the operator.")
        if tool not in ("Read", "Grep"):
            why = content_worktree_risk(inp, path)
            if why:
                block(why + " (lesson: remove_junctions_before_removing_a_worktree)")
        norm = path.replace("\\", "/").lower()
        if tool != "Read" and norm.endswith(".forge/protected.txt"):
            block("the protected list is the operator's to change: tell them which line to add or remove.")
        if tool != "Read" and tool != "Grep" and norm.endswith(".forge/checklist.json") and Path(path).exists():
            block("checklist.json is ticked only by running the slice's check: "
                  f"python \"{MORADIN_ROOT / 'scripts' / 'forge_check.py'}\" tick <project> <slice-id>. "
                  "Changing a slice is an amendment: with the operator's OK, use forge_check.py supersede <project> <old-id> <new-slice.json>.")
    elif tool in ("Bash", "PowerShell"):
        cmd = inp.get("command", "")
        cwd = data.get("cwd") or str(project)
        tok = secret_in_command(cmd, cwd, "powershell" if tool == "PowerShell" else "bash")
        if tok:
            block(f"the command touches '{tok}', which holds secrets (design law 8). "
                  "Ask the operator to run it, or check existence with git check-ignore / Test-Path.")
        hit = hits_protected(cmd, protected_patterns(forge_root(cwd) or project))
        if hit:
            block(f"the command touches protected pattern '{hit}' from .forge/protected.txt (production). Ask the operator.")
        try:
            why = risky_delete(cmd, cwd, "powershell" if tool == "PowerShell" else "bash")
        except CheckTimeout:
            why = (f"the check for deletes that can follow a junction did not finish in {CHECK_SECONDS:g} s "
                   "(too many paths). Delete by exact folder, or in smaller batches.")
        except Exception as e:  # this guard fails closed
            why = (f"the command could not be checked for deletes that can follow a junction ({type(e).__name__}). "
                   "Retype it as plain text with plain paths.")
        if why:
            block(why + " (lesson: remove_junctions_before_removing_a_worktree)")
        why = kill_by_name(cmd, "powershell" if tool == "PowerShell" else "bash")
        if why:
            block(why)


def post_tool(data, project):
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    if tool in ("Bash", "PowerShell"):
        cmd, cwd = inp.get("command", ""), data.get("cwd") or str(project)
        if ".forge" in cmd or "forge_check" in cmd:
            for tok in [cwd] + [clean_token(t) for t in TOKEN_SPLIT.split(cmd)]:
                if tok and not tok.startswith("-"):
                    root = forge_root(tok if os.path.isabs(tok) else os.path.join(cwd, tok))
                    if root:
                        remember_project(data, root)
        return
    path = inp.get("file_path", "")
    if not path:
        return
    root = forge_root(path)
    if root and ".forge" in Path(path).parts:
        remember_project(data, root)
    try:
        rel = Path(path).resolve().relative_to(MORADIN_ROOT / "memory")
    except ValueError:
        return
    if rel.suffix == ".md" and not rel.name.startswith("_"):
        subprocess.run([sys.executable, str(MORADIN_ROOT / "scripts" / "refresh_indexes.py")],
                       capture_output=True, timeout=60)


def stop(data, project):
    if data.get("stop_hook_active"):
        return  # already pushed back once this turn; never loop
    state = load_state(data) or {}
    reasons = []
    # Only projects this session itself changed: a git pull, the operator's editor or another
    # session touching .forge/ must never make an unrelated turn unstoppable.
    for proj in sorted({Path(p) for p in state.get("projects", [])}):
        forge = proj / ".forge"
        if not forge.is_dir():
            continue
        if (proj / ".git").is_file():
            # A linked git worktree (a job branch): its .forge/ is a branch copy written by checkout,
            # not the live pipeline state; the main checkout holds the journal that must stay current.
            continue
        if (forge / "checklist.json").exists():
            import forge_check
            reasons += [f"{proj.name}: {r}" for r in forge_check.problems(proj)]
        journal = forge / "journal.md"
        if "start" in state and journal.exists():
            changed = [n for n in STATE_FILES
                       if (forge / n).exists() and (forge / n).stat().st_mtime > max(state["start"], journal.stat().st_mtime)]
            if changed:
                reasons.append(f"{proj.name}: pipeline state changed this session ({', '.join(changed)}) but "
                               ".forge/journal.md did not. Rewrite it before stopping: 3 lines, where we are, "
                               "what just happened, the next exact command.")
    if reasons:
        block(" | ".join(reasons))


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp1252
        except (AttributeError, ValueError):
            pass
    event = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".")
    try:
        {"session_start": session_start, "pre_tool": pre_tool,
         "post_tool": post_tool, "stop": stop}[event](data, project)
    except SystemExit:
        raise
    except Exception as e:  # a broken guard must not brick the session
        print(f"moradin hook {event} failed open: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    main()
