import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import scan  # noqa: E402

# Made-up values, joined at run time so secret scanners don't flag this file.
HEX = "4f3c" * 16
GITHUB = "gh" + "p_" + "Zq7" * 12
AWS = "AK" + "IA" + "QWERTYUIOPASDFGH"
AI = "s" + "k-ant-" + "Xy9_" * 10
PEM_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
PEM_TAIL = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789="  # reads like NAME= on its own
PEM = f"-----BEGIN {'PRIVATE'} KEY-----\n{PEM_BODY}\n{PEM_TAIL}\n-----END {'PRIVATE'} KEY-----"
PASSWORD = "hunter2-" + "correct-horse"
RPC_KEY = "Ab3" * 9
VALUES = [HEX, GITHUB, AWS, AI, PEM_BODY, PEM_TAIL, PEM_TAIL.rstrip("="), PASSWORD, RPC_KEY]
TEST_KEY = "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80"


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.repo = self.home / "code/app"
        self.repo.mkdir(parents=True)
        for patch in (mock.patch.object(Path, "home", return_value=self.home),
                      mock.patch.object(scan, "SHARED_ROOTS", [])):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, path, text):
        path = self.home / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def run_scan(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            scan.main([str(a) for a in args])
        return out.getvalue()


class NeverPrintsValues(Case):
    def test_no_value_reaches_the_output_in_either_mode(self):
        self.write("code/app/.env", "\n".join([
            f"PRIVATE_KEY=0x{HEX}", f"export API_TOKEN='{GITHUB}'", f'SIGNING_KEY="{PEM}"',
            f"RAW_KEY={PEM}", f"DATABASE_URL=postgres://app:{PASSWORD}@db.internal/app",
            f"RPC_URL=https://eth.example.net/v2/{RPC_KEY}", f"JOINED={AI}={AWS}"]))
        self.write("code/app/app.js", f'const t = "{GITHUB}"; const k = "{AI}";\nprocess.env.PRIVATE_KEY')
        self.write("code/app/.mcp.json", json.dumps({"mcpServers": {"x": {"env": {"X_TOKEN": GITHUB}}}}))
        self.write("code/app/key.pem", PEM)
        self.write("code/app/.git/config", f"url = https://me:{PASSWORD}@git.example.org/x")
        self.write(".bash_history", f"export AWS_SECRET_ACCESS_KEY={PASSWORD}\ncurl -u {AWS} x\n")
        for args in (("repo", self.repo), ("repo", self.repo, "--all"), ("machine",), ("machine", "--all")):
            out = self.run_scan(*args)
            for value in VALUES:
                self.assertNotIn(value, out, args)
                self.assertNotIn(value[:12], out, args)
            for found in ("PRIVATE_KEY: has a value", "SIGNING_KEY", "RAW_KEY", "GitHub token",
                          "AI provider key", "X_TOKEN", "private key block", ".git/config:1 URL with a password"):
                self.assertIn(found, out, args)
        self.assertIn(".bash_history:1 AWS_SECRET_ACCESS_KEY: has a value", out)

    def test_control_characters_in_a_file_name_cannot_forge_a_line(self):
        self.write("code/app/a\n- fake.pem", PEM)
        self.assertNotIn("\n- fake.pem", self.run_scan("repo", self.repo))


class NeverOpensProtectedFiles(Case):
    def opened(self, *args):
        paths = []
        real = scan.load
        with mock.patch.object(scan, "load", lambda p: paths.append(p) or real(p)):
            return self.run_scan(*args), {str(p.relative_to(self.home)) for p in paths}

    def test_login_stores_are_named_but_not_entered(self):
        self.write(".ssh/id_ed25519", PEM)
        self.write(".codex/auth.json", GITHUB)
        out, opened = self.opened("machine")
        self.assertEqual(opened, set())
        self.assertIn("~/.ssh (login store)", out)
        self.assertIn("~/.codex/auth.json (login store)", out)
        self.assertNotIn("id_ed25519", out)

    def test_read_deny_rules_from_user_and_project_settings(self):
        deny = ["Read(~/private/**)", "Read(//etc/x)", "Bash(env)"]
        self.write(".claude/settings.json", json.dumps({"permissions": {"deny": deny}}))
        self.write("code/app/.claude/settings.json", json.dumps({"permissions": {"deny": ["Read(.env)", "Read(/keys/**)"]}}))
        self.write("private/notes.txt", GITHUB)
        for name in ("code/app/.env", "code/app/sub/.env", "code/app/keys/a.txt"):
            self.write(name, f"API_KEY={GITHUB}")
        out, opened = self.opened("repo", self.repo)
        self.assertEqual(opened, {"code/app/.claude/settings.json"})
        self.assertIn(".env (covered by a Read deny rule)", out)
        self.assertIn("keys (covered by a Read deny rule)", out)
        out, opened = self.opened("machine")
        self.assertNotIn("private/notes.txt", opened)
        self.assertIn("~/private (covered by a Read deny rule)", out)

    def test_a_denied_root_is_not_scanned(self):
        self.write(".ssh/id_rsa", PEM)
        out, opened = self.opened("machine", self.home / ".ssh")
        self.assertEqual(opened, set())
        self.assertIn("login store", out)

    def test_unreadable_deny_rules_stop_the_scan(self):
        self.write(".claude/settings.json", "{broken")
        with self.assertRaises(SystemExit) as stopped:
            self.run_scan("repo", self.repo)
        self.assertIn("nothing was scanned", str(stopped.exception.code))

    def test_a_named_pipe_is_reported_without_blocking(self):
        os.mkfifo(self.repo / ".env")
        out, opened = self.opened("repo", self.repo)
        self.assertIn(".env (named pipe", out)
        self.assertEqual(opened, set())


class Findings(Case):
    def test_reads_in_each_language(self):
        lines = {
            "a.ts": "process.env.A_KEY; process.env['B_KEY']; import.meta.env.C_KEY\nconst { D_KEY, E_KEY: e } = process.env",
            "b.py": "os.environ['F_KEY']; os.environ.get('G_KEY'); os.getenv(\"H_KEY\")",
            "c.go": 'os.Getenv("I_KEY"); os.LookupEnv("J_KEY")',
            "d.rs": 'std::env::var("K_KEY")',
            "e.rb": "ENV['L_KEY']; ENV.fetch('M_KEY')",
            "f.sol": 'vm.envUint("N_KEY"); vm.envOr("O_KEY", x)',
            "g.sh": 'cast send --private-key "$P_KEY" "${Q_KEY}"',
            "foundry.toml": 'mainnet = "${R_KEY}"',
        }
        for name, text in lines.items():
            self.write(f"code/app/{name}", text)
        out = self.run_scan("repo", self.repo)
        for letter in "ABCDEFGHIJKLMNOPQR":
            self.assertIn(f"- {letter}_KEY: ", out)
        self.assertIn("- D_KEY: a.ts:2", out)

    def test_code_that_reads_a_secret_file(self):
        self.write("code/app/a.py", "load_dotenv()\nopen('~/.aws/credentials')\nopen('.env.local')\nopen('.env.example')\n")
        out = self.run_scan("repo", self.repo)
        for found in ("file load_dotenv: a.py:1", "file ~/.aws: a.py:2", "file .env.local: a.py:3"):
            self.assertIn(found, out)
        self.assertNotIn(".env.example", out)

    def test_ordinary_names_are_counted_and_public_keys_are_not_secret(self):
        self.write("code/app/a.js", "process.env.PORT; process.env.PUBLIC_KEY; process.env.MONKEY")
        self.assertIn("3 other names", self.run_scan("repo", self.repo))
        self.assertIn("- PORT: a.js:1", self.run_scan("repo", self.repo, "--all"))

    def test_marks_a_variable_this_session_already_holds(self):
        self.write("code/app/a.js", "process.env.HELD_TOKEN; process.env.OTHER_TOKEN")
        with mock.patch.dict(os.environ, {"HELD_TOKEN": PASSWORD}):
            out = self.run_scan("repo", self.repo)
        self.assertIn("- HELD_TOKEN: a.js:1 [set in this session's environment]", out)
        self.assertIn("- OTHER_TOKEN: a.js:1\n", out)
        self.assertNotIn(PASSWORD, out)

    def test_describes_values_that_are_not_secrets(self):
        self.write("code/app/.env", "\n".join([
            "A_KEY=", "B_KEY=op://vault/item/key", "C_KEY=$OTHER", f"PRIVATE_KEYS={TEST_KEY},{TEST_KEY}",
            f"MIXED_KEYS={TEST_KEY},0x{HEX}"]))
        out = self.run_scan("repo", self.repo)
        for found in ("A_KEY: empty", "B_KEY: 1Password reference", "C_KEY: refers to another variable",
                      "PRIVATE_KEYS: public test key", "MIXED_KEYS: has a value"):
            self.assertIn(found, out)

    def test_test_keys_and_templates_are_not_reported_as_keys(self):
        self.write("code/app/a.sh", f"PRIVATE_KEY={TEST_KEY}")
        self.write("code/app/.env.example", "API_KEY=")
        out = self.run_scan("repo", self.repo)
        self.assertNotIn("EVM private key", out)
        self.assertNotIn(".env.example", out)
        self.write("code/app/b.sh", f"PRIVATE_KEY=0x{HEX}")
        self.assertIn("b.sh:1 EVM private key", self.run_scan("repo", self.repo))

    def test_npm_settings_count_only_with_a_login(self):
        self.write("code/app/.npmrc", "auto-install-peers=true\n//registry.example.org/:_authToken=${NPM_TOKEN}\n")
        self.write("code/app/CheckSecrets.json", "{}")
        out = self.run_scan("repo", self.repo)
        self.assertNotIn(".npmrc", out)
        self.assertNotIn("CheckSecrets", out)
        self.write("code/app/.npmrc", f"\n//registry.example.org/:_authToken={HEX}\n")
        out = self.run_scan("repo", self.repo)
        self.assertIn(".npmrc:2 npm registry login", out)
        self.assertNotIn(HEX[:8], out)

    def test_shell_locals_and_socket_paths_are_not_secrets(self):
        self.write("code/app/a.sh", 'curl "$token" "$SSH_AUTH_SOCK" "$REAL_TOKEN"')
        out = self.run_scan("repo", self.repo)
        self.assertIn("- REAL_TOKEN: a.sh:1", out)
        self.assertNotIn("token: a.sh", out.replace("REAL_TOKEN", ""))
        self.assertNotIn("SOCK", out)

    def test_git_state_of_each_secret_file(self):
        def git(*args):
            subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)
        git("init", "-q")
        self.write("code/app/.gitignore", ".env\n")
        for name in (".env", "old.pem", "new.pem"):
            self.write(f"code/app/{name}", "X=1")
        git("add", "old.pem")
        out = self.run_scan("repo", self.repo)
        self.assertRegex(out, r"- \.env \(.*, ignored by git\)")
        self.assertRegex(out, r"- old\.pem \(.*, committed to git\)")
        self.assertRegex(out, r"- new\.pem \(.*, not ignored, could be committed\)")

    def test_machine_groups_what_code_reads_by_repository(self):
        for name in ("one", "two"):
            self.write(f"code/{name}/.git/HEAD", "x")
            self.write(f"code/{name}/src/a.py", f"os.environ['{name.upper()}_TOKEN']")
        self.write("loose.py", "os.environ['LOOSE_TOKEN']")
        out = self.run_scan("machine")
        self.assertIn("- ~/code/one: ONE_TOKEN\n", out)
        self.assertIn("- ~/code/two: TWO_TOKEN\n", out)
        self.assertIn("- outside any git repository: LOOSE_TOKEN\n", out)
        self.write(".git/HEAD", "x")
        self.assertIn("- ~: LOOSE_TOKEN\n", self.run_scan("machine"))

    def test_says_what_it_did_not_check(self):
        self.write("code/app/big.txt", "x" * 50)
        self.write("code/app/node_modules/a/.env", "A_KEY=1")
        (self.repo / "big.png").write_bytes(b"\0" * 50)
        with mock.patch.object(scan, "MAX_BYTES", 40):
            out = self.run_scan("repo", self.repo)
        self.assertIn("not checked\n- big.txt\n", out)
        self.assertNotIn("big.png", out)
        self.assertIn("dependency, cache and build folders", out)
        self.assertNotIn("node_modules", out)


if __name__ == "__main__":
    unittest.main()
