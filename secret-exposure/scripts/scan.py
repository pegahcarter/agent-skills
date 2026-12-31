#!/usr/bin/env python3
"""List the secrets a local agent could read, without printing any of them.

Usage:
    scan.py repo [PATH]         one project (default: the current folder)
    scan.py machine [ROOT ...]  your home folder and shared folders such as /etc and /tmp
    --all                       also list variables whose names don't look sensitive

Output holds paths, line numbers, variable names and kinds of match, never a value.
Login stores (~/.ssh, ~/.aws and others) and anything a Claude Code Read deny rule covers are
reported by path and never opened. Named pipes, such as a .env mounted by 1Password, are not
opened either. Reads files only; changes nothing. Standard library only.
"""
import argparse
import fnmatch
import json
import os
import re
import stat
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

MAX_BYTES = 100_000_000
TOO_BIG = object()
SHARED_ROOTS = ["/etc", "/opt", "/srv", "/mnt", "/media", "/tmp", "/var"]
STORES = [
    ".ssh", ".aws", ".azure", ".config/gcloud", ".kube", ".docker/config.json", ".gnupg",
    ".config/gh/hosts.yml", ".git-credentials", ".config/git/credentials", ".netrc", ".npmrc",
    ".pypirc", ".pgpass", ".vault-token", ".cargo/credentials.toml", ".terraform.d/credentials.tfrc.json",
    ".config/op", ".password-store", ".local/share/keyrings", ".foundry/keystores",
    ".ethereum/keystore", ".config/solana/id.json", ".claude.json", ".claude/.credentials.json",
    ".codex/auth.json", ".gemini/oauth_creds.json", ".mozilla", ".config/google-chrome",
    ".config/chromium", ".config/BraveSoftware", "Library/Keychains",
]
SKIP_DIRS = {".git", "node_modules", "site-packages", "__pycache__", ".venv", "venv", ".cache",
             ".rustup", ".next", ".pnpm-store", "_cacache", "Cache", "Code Cache", "CachedData"}
SKIP_HOME = [".local/share/mise", ".local/share/pnpm", ".local/share/uv", ".local/share/Trash",
             ".cargo/registry", ".vscode/extensions", ".vscode-insiders/extensions",
             ".cursor/extensions", "go/pkg", "snap"]
SKIP_SYSTEM = {"/var/lib", "/var/cache", "/var/log/journal"}
BUILD_DIRS = {"dist", "build", "out", "target", "vendor", "coverage"}

SECRET_FILE = re.compile(
    r"^(\.env(\..+)?|.+\.env|\.envrc|.+\.(pem|p12|pfx|jks|keystore|ppk|kdbx)|id_(rsa|dsa|ecdsa|ed25519)"
    r"|\.netrc|\.pypirc|\.pgpass|\.git-credentials|\.htpasswd|auth\.json|hosts\.yml"
    r"|(.*[-_.])?(credentials?|secrets?)(\.(json|ya?ml|toml|txt|csv))?|service[-_]?account.*\.json"
    r"|.*(private[-_]?keys?|mnemonic|seed[-_]?phrase).*)$", re.I)
# Source code, templates and public certificates share these names without holding a secret.
NOT_SECRET_FILE = re.compile(
    r"(\.(example|sample|template|dist|md|html|css|svg|png|py|js|mjs|ts|tsx|go|rs|sol|rb|java|sh|map)$"
    r"|(^|[-_.])(ca|cert|chain|bundle|cacert|public|pub)([-_.]|$))", re.I)
ENV_FILE = re.compile(r"^(\.env(\..+)?|.+\.env|\.envrc)$", re.I)
SHELL_FILES = {".bashrc", ".bash_profile", ".bash_aliases", ".profile", ".zshrc", ".zprofile",
               ".zshenv", ".bash_history", ".zsh_history", "environment"}
MCP_FILES = {".mcp.json", "mcp.json", "claude_desktop_config.json"}

SENSITIVE_PARTS = {"KEY", "KEYS", "APIKEY", "SECRET", "SECRETS", "TOKEN", "TOKENS", "PASS", "PASSWD",
                   "PASSWORD", "PASSPHRASE", "MNEMONIC", "SEED", "PRIVATE", "CREDENTIAL",
                   "CREDENTIALS", "AUTH", "PAT", "RPC", "DSN", "WEBHOOK", "PK"}
SENSITIVE_URL = re.compile(r"(DATABASE|DB|REDIS|MONGO|MONGODB|POSTGRES|MYSQL|AMQP)_(URL|URI)$")

N = r"([A-Za-z_][A-Za-z0-9_]{0,63})"
ENV_READS = [re.compile(p) for p in (
    rf"(?:process|Bun|import\.meta)\.env(?:\.|\[\s*[\"']){N}",
    rf"environ(?:\.get|\.pop|\.setdefault)?\s*[\[(]\s*[\"']{N}",
    rf"(?i:getenv|lookupenv|env\.get)\(\s*[\"']{N}",
    rf"env::var(?:_os)?\(\s*\"{N}",
    rf"ENV(?:\[|\.fetch\(\s*)\s*[\"']{N}",
    rf"vm\.env\w*\(\s*\"{N}",
)]
DESTRUCTURED = re.compile(r"\{([^{}]{1,500})\}\s*=\s*process\.env\b")
# Lowercase shell names are local variables; exported ones are uppercase by convention.
SHELL_READ = re.compile(r"\$\{?([A-Z][A-Z0-9_]{1,63})\b")
FILE_READ = re.compile(
    r"(?<![\w.\])])(\.env(?:\.(?!example|sample|template)[a-z]{1,20})?|~/\.(?:ssh|aws|kube|gnupg|netrc|npmrc)"
    r"|id_(?:rsa|ed25519|ecdsa)|\.git-credentials|(?:client_)?secrets?\.json|credentials\.json"
    r"|service[-_]account\.json)(?![\w.-])")
DOTENV = re.compile(r"(?<![\w-])(load_dotenv|dotenv(?:/config|\.config)|--env-file)\b")
CODE = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".java", ".kt",
        ".php", ".sol", ".sh", ".bash", ".zsh", ".toml", ".yml", ".yaml"}
CODE_NAMES = {"Makefile", "Dockerfile", "justfile", "package.json"} | MCP_FILES
SHELL_LIKE = {".sh", ".bash", ".zsh", ".toml", ".yml", ".yaml"}

# (kind, literals that must appear in the file, pattern). Checking the literals first keeps a scan of
# a whole home folder fast.
VALUE_KINDS = [(kind, literals, re.compile(pattern)) for kind, literals, pattern in (
    ("private key block", [b"PRIVATE KEY-----"],
     rb"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----(?:\\n|\s)*[A-Za-z0-9+/=]{16}"),
    ("GitHub token", [b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_"],
     rb"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{60})"),
    ("AWS access key", [b"AKIA", b"ASIA"], rb"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("AI provider key", [b"sk-"], rb"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{32}"),
    ("Google key", [b"AIza"], rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("Slack token", [b"xox"], rb"\bxox[abprs]-[0-9A-Za-z-]{20}"),
    ("npm token", [b"npm_"], rb"\bnpm_[A-Za-z0-9]{36}\b"),
    ("npm registry login", [b":_authToken", b":_password"], rb":_(?:authToken|password)\s{0,8}=\s{0,8}[^\s${}<>]{8}"),
    ("RPC URL with a key", [b"/v2/", b"/v3/"], rb"https?://[^\s\"'<>]{1,200}/v[23]/[A-Za-z0-9_-]{24}"),
    ("URL with a password", [b"://"], rb"://[^/\s:\"'@<>${}]{1,64}:[^/\s@\"'<>${}*]{6,128}"
                                      rb"@(?!localhost|127\.|0\.0\.0\.0|db\b|postgres\b|example)[a-z0-9.-]+"),
    ("EVM private key", [b"rivate", b"RIVATE", b"eployer", b"EPLOYER"],
     rb"(?:[Pp]rivate[_-]?[Kk]eys?|PRIVATE_?KEYS?|[Dd]eployer[_-]?[Kk]ey|DEPLOYER_KEY)[\"']?\s{0,8}[:=]\s{0,8}"
     rb"[\"']?(?P<evm>(?:0x)?[0-9a-fA-F]{64})\b"),
)]
# The ten accounts anvil and Hardhat derive from their public test phrase.
TEST_KEYS = ("ac0974bec39a", "59c6995e998f", "5de4111afa1a", "7c852118294e", "47e179ec1974",
             "8b3a350cf5c3", "92db14e403b8", "4bbbf85ce337", "dbda1821b805", "2a871d0798f9")


def clean(path):
    """A path that is safe to print: control characters could forge output lines."""
    return "".join(c if c.isprintable() else "?" for c in str(path))


def load(path):
    """A text file's bytes, None for a binary file, or TOO_BIG. Only the first case reads the whole file."""
    with open(path, "rb") as file:
        head = file.read(4096)
        if b"\0" in head:
            return None
        return TOO_BIG if os.fstat(file.fileno()).st_size > MAX_BYTES else head + file.read()


def sensitive(name):
    name = name.upper()
    if "PUBLIC" in name.split("_") and "PRIVATE" not in name or name.endswith("_SOCK"):
        return False
    return bool(SENSITIVE_PARTS & set(name.split("_")) or SENSITIVE_URL.search(name))


def is_test_key(value):
    keys = [k.strip().lower().removeprefix("0x") for k in value.split(",") if k.strip()]
    return bool(keys) and all(re.fullmatch("[0-9a-f]{64}", k) and k.startswith(TEST_KEYS) for k in keys)


def describe(value):
    """What a value is, in fixed words that carry none of it."""
    value = value.strip().strip("\"'").strip()
    if not value:
        return "empty"
    if value.startswith("op://"):
        return "1Password reference"
    if value.startswith("$"):
        return "refers to another variable"
    return "public test key" if is_test_key(value) else "has a value"


def assignments(text):
    """(line, NAME, description) for each NAME=value line.

    Lines inside a quoted or PEM block are skipped: base64 there can look like NAME=.
    """
    quote = None
    pem = False
    for number, line in enumerate(text.splitlines(), 1):
        if quote:
            quote = None if quote in line else quote
            continue
        if pem or "-----BEGIN" in line and "=" not in line:
            pem = "-----END" not in line
            continue
        match = re.match(r"^(?:: \d+:\d+;)?\s*(?:export\s+)?([A-Z][A-Z0-9_]{1,63})=(.*)$", line)
        if not match:
            continue
        name, value = match.groups()
        opener = value.strip()[:1]
        if opener in ("'", '"') and value.strip().count(opener) == 1:
            quote = opener
        elif "-----BEGIN" in value and "-----END" not in value:
            pem = True
        yield number, name, describe(value)


class Rules:
    """What must not be opened: login stores, and paths covered by Claude Code Read deny rules."""

    def __init__(self, home, project=None, managed=Path("/etc/claude-code/managed-settings.json")):
        self.stores = {str(home / s) for s in STORES}
        self.globs = []
        sources = [(managed, Path("/")), (home / ".claude/settings.json", home / ".claude"),
                   (home / ".claude/settings.local.json", home / ".claude")]
        if project:
            sources += [(project / ".claude" / n, project) for n in ("settings.json", "settings.local.json")]
        for path, base in sources:
            if not path.is_file():
                continue
            try:
                rules = (json.loads(path.read_text()).get("permissions") or {}).get("deny") or []
            except (OSError, ValueError, AttributeError) as error:
                sys.exit(f"scan.py: cannot read the deny rules in {clean(path)} ({type(error).__name__}), "
                         "so nothing was scanned")
            for rule in rules:
                if match := re.fullmatch(r"Read(?:\((.*)\))?", str(rule)):
                    self.globs.append(self._glob(match.group(1) or "//**", home, base))

    @staticmethod
    def _glob(pattern, home, base):
        if pattern.startswith("//"):
            return pattern[1:]
        if pattern.startswith("~/"):
            return str(home / pattern[2:])
        if pattern.startswith("/"):
            return str(base) + pattern
        return "*/" + pattern.removeprefix("./").removeprefix("**/")

    def reason(self, path):
        path = str(path)
        if path in self.stores:
            return "login store"
        for glob in self.globs:
            if fnmatch.fnmatchcase(path, glob) or path == glob.removesuffix("/**"):
                return "covered by a Read deny rule"
        return None


class Scan:
    """Findings from one or more folders. reads maps a repository (or None) to name to places."""

    def __init__(self, rules, home, project=None):
        self.rules, self.project = rules, project
        self.skip = SKIP_SYSTEM | {str(home / s) for s in SKIP_HOME}
        self.closed, self.files, self.pasted = [], [], []
        self.reads = defaultdict(lambda: defaultdict(list))
        self.variables = defaultdict(list)
        self.too_big = []
        self.unreadable = self.checked = 0

    def walk(self, root):
        if reason := self.rules.reason(root):
            self.closed.append((root, reason))
            return
        owners = {}
        for folder, dirs, names in os.walk(root, onerror=self._failed):
            here = Path(folder)
            repo = self.project or (here if ".git" in dirs or ".git" in names else owners.get(here.parent))
            owners[here] = repo
            if ".git" in dirs:
                # A remote URL saved with a token in it is a login too.
                self._file(here / ".git/config", repo)
            dirs[:] = [d for d in sorted(dirs) if self._enter(here / d, names)]
            for name in sorted(names):
                self._file(here / name, repo)

    def _enter(self, path, siblings):
        if reason := self.rules.reason(path):
            self.closed.append((path, reason))
            return False
        return not (path.name in SKIP_DIRS or path.name in BUILD_DIRS or str(path) in self.skip
                    or path.name == "lib" and "foundry.toml" in siblings)

    def _failed(self, _error):
        self.unreadable += 1

    def _file(self, path, repo):
        if reason := self.rules.reason(path):
            self.closed.append((path, reason))
            return
        try:
            info = path.lstat()
        except OSError:
            self.unreadable += 1
            return
        named = bool(SECRET_FILE.match(path.name)) and not NOT_SECRET_FILE.search(path.name)
        if stat.S_ISFIFO(info.st_mode) and named:
            self.files.append((path, "named pipe, such as a 1Password mount; not opened"))
        if not stat.S_ISREG(info.st_mode):
            return
        if not os.access(path, os.R_OK):
            self.unreadable += 1
            return
        if named:
            self.files.append((path, "other accounts may read it" if info.st_mode & 0o044
                               else "only your account can read it"))
        try:
            data = load(path)
        except OSError:
            self.unreadable += 1
            return
        if data is TOO_BIG:
            self.too_big.append(path)
            return
        self.checked += 1
        if data is None:
            return
        self._values(path, data)
        shell = path.name in SHELL_FILES or path.parent.name == "environment.d"
        if shell or ENV_FILE.match(path.name) and named:
            for line, name, what in assignments(data.decode("utf-8", "replace")):
                if not shell or sensitive(name):
                    self.variables[path].append((line, name, what))
        if path.name in MCP_FILES:
            self._mcp(path, data)
        if path.suffix in CODE or path.name in CODE_NAMES:
            self._code(path, data.decode("utf-8", "replace"), self.reads[repo])

    def _values(self, path, data):
        for kind, literals, pattern in VALUE_KINDS:
            if not any(literal in data for literal in literals):
                continue
            lines = []
            for match in pattern.finditer(data):
                evm = match.groupdict().get("evm")
                if evm and is_test_key(evm.decode()):
                    continue
                lines.append(data.count(b"\n", 0, match.start()) + 1)
            if lines:
                self.pasted.append((path, lines, kind))

    def _mcp(self, path, data):
        try:
            for server in (json.loads(data).get("mcpServers") or {}).values():
                for name, value in (server.get("env") or {}).items():
                    if re.fullmatch(N, name) and sensitive(name):
                        self.variables[path].append((0, name, describe(str(value))))
        except (ValueError, AttributeError):
            self.unreadable += 1

    @staticmethod
    def _code(path, text, reads):
        patterns = ENV_READS + ([SHELL_READ] if path.suffix in SHELL_LIKE or not path.suffix else [])
        for number, line in enumerate(text.splitlines(), 1):
            if len(line) > 2000:
                continue
            for name in {m.group(1) for p in patterns for m in p.finditer(line)}:
                reads[name].append((path, number))
            for found in {m.group(1) for p in (FILE_READ, DOTENV) for m in p.finditer(line)}:
                reads["file " + found].append((path, number))
        for match in DESTRUCTURED.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            for part in match.group(1).split(","):
                if name := re.match(rf"\s*{N}", part):
                    reads[name.group(1)].append((path, number))


def git_states(root, paths):
    """Whether git holds, ignores or could still pick up each path."""
    # A repository's own config can name a program for git to run as its file monitor.
    git = ["git", "-c", "core.fsmonitor=false", "-C", str(root)]
    try:
        tracked = subprocess.run([*git, "ls-files", "-z"], capture_output=True, check=True).stdout.split(b"\0")
        ignored = subprocess.run([*git, "check-ignore", "-z", "--stdin"], capture_output=True,
                                 input=b"\0".join(os.fsencode(p) for p in paths)).stdout.split(b"\0")
    except (OSError, subprocess.CalledProcessError):
        return {}
    tracked = {os.path.join(os.fsencode(root), t) for t in tracked if t}
    return {p: "committed to git" if os.fsencode(p) in tracked else
            "ignored by git" if os.fsencode(p) in ignored else "not ignored, could be committed" for p in paths}


def read_rows(scan, show, every, environ):
    """One row per name for a project; one row per repository for a machine."""
    def listed(name):
        return every or name.startswith("file ") or sensitive(name)

    if not scan.project:
        return [f"- {show(repo) if repo else 'outside any git repository'}: " + ", ".join(names)
                for repo, reads in sorted(scan.reads.items(), key=lambda item: str(item[0]))
                if (names := sorted(filter(listed, reads)))]
    reads = scan.reads[scan.project]
    rows = [f"- {name}: " + ", ".join(f"{show(p)}:{n}" for p, n in where[:3])
            + (f" and {len(where) - 3} more" if len(where) > 3 else "")
            + (" [set in this session's environment]" if name in environ else "")
            for name, where in sorted(reads.items()) if listed(name)]
    if hidden := sum(not listed(name) for name in reads):
        rows.append(f"- {hidden} other names that don't look sensitive (--all lists them)")
    return rows


def report(scan, show, states=None, every=False, environ=os.environ):
    states = states or {}
    lines = []

    def section(title, rows):
        if rows:
            lines.extend([f"## {title}", *rows, ""])

    section("Variables and secret files the code reads", read_rows(scan, show, every, environ))
    rows = []
    variables = dict(scan.variables)
    for path, note in scan.files:
        rows.append(f"- {show(path)} ({note}{', ' + states[path] if path in states else ''})")
        rows += [f"  - {name}: {what}" for _, name, what in variables.pop(path, [])]
    section("Files that look like they hold secrets", rows)
    section("Secrets assigned in shell, history and MCP files", [
        f"- {show(path)}{f':{line}' if line else ''} {name}: {what}"
        for path, found in variables.items() for line, name, what in found])
    section("Text that looks like a real key", [
        f"- {show(path)}:{found[0]} {kind}" + (f" ({len(found)} matches)" if len(found) > 1 else "")
        for path, found, kind in scan.pasted])
    section("Present but not opened", [f"- {show(path)} ({reason})" for path, reason in scan.closed])
    section(f"Text files over {MAX_BYTES // 1_000_000} MB, not checked", [f"- {show(path)}" for path in scan.too_big])
    lines.append(f"Checked {scan.checked} files. Not checked: {scan.unreadable} unreadable files or folders, and "
                 "dependency, cache and build folders. A secret in a file with an ordinary name and in no "
                 "known format is not detected.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", choices=["repo", "machine"])
    parser.add_argument("paths", nargs="*", metavar="PATH")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    if args.mode == "repo" and len(args.paths) > 1:
        parser.error("repo takes one path")
    home = Path.home()
    roots = [Path(p).resolve() for p in args.paths]
    for root in roots:
        if not root.is_dir():
            parser.error(f"not a folder: {clean(root)}")
    project = None
    if args.mode == "repo":
        roots = roots or [Path.cwd()]
        project = roots[0]
    elif not roots:
        roots = [home, *filter(Path.is_dir, map(Path, SHARED_ROOTS))]

    scan = Scan(Rules(home, project), home, project)
    for root in roots:
        scan.walk(root)

    def show(path):
        if project:
            return clean(os.path.relpath(path, project))
        return clean(Path("~") / path.relative_to(home) if path.is_relative_to(home) else path)

    states = git_states(project, [p for p, _ in scan.files]) if project and scan.files else {}
    print(report(scan, show, states, args.all))


if __name__ == "__main__":
    main()
