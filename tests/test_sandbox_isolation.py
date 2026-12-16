# Licensed under the Apache-2.0 license
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for WorktreeSandbox bubblewrap isolation, path boundaries, and CI guide hardening."""

import asyncio
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "app"))
sys.path.insert(0, str(ROOT_DIR / "app" / "mjolnir"))

from utilities.worktree_sandbox import WorktreeSandbox  # noqa: E402


class TestSandboxIsolation(unittest.TestCase):
    def test_integration_guide_hardens_ci_fork_pr_workflow(self) -> None:
        guide = (ROOT_DIR / "INTEGRATION_GUIDE.md").read_text(encoding="utf-8")
        yaml_block = guide.split("```yaml", 1)[1].split("```", 1)[0]
        self.assertNotIn("nix run path:.", yaml_block)
        self.assertIn("pull_request_target:", yaml_block)
        self.assertIn("mjolnir:run-audit", yaml_block)
        self.assertIn("MJOLNIR_FLAKE", yaml_block)

    def test_sandbox_network_isolation_and_path_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "repo"
            repo_dir.mkdir()
            (repo_dir / "lib.rs").write_text("pub fn ok() -> bool { true }\n", encoding="utf-8")
            ws_dir = tmp_path / "ws"

            sb = WorktreeSandbox(repo_dir, ws_dir, "VULN-C1")
            sb.setup()
            try:
                # 1. Path traversal in write_file must fail closed
                with self.assertRaises(ValueError):
                    sb.write_file("../escaped.txt", "bad")

                # 2. Explicit network CLI tools are blocked by validate_harness_command
                for net_cmd in ("curl https://example.com", "wget https://example.com", "ssh host"):
                    rec = asyncio.run(sb.run_harness_command_async(net_cmd))
                    self.assertEqual(rec.returncode, 126)
                    self.assertIn("Access denied", rec.output)

                # 3. Kernel netns (--unshare-net) blocks outbound socket connections on Linux
                if WorktreeSandbox._probe_bwrap_netns():
                    probe_cmd = (
                        "python3 -c 'import socket; s=socket.socket(); "
                        's.settimeout(1.0); s.connect(("8.8.8.8", 53))\''
                    )
                    rec = asyncio.run(sb.run_harness_command_async(probe_cmd))
                    self.assertNotEqual(rec.returncode, 0)
            finally:
                sb.cleanup()

    def test_tmp_git_worktree_resolves_inside_bwrap_netns(self) -> None:
        """Verifies git worktrees rooted under /tmp resolve `.git/worktrees/scratch` inside bwrap --tmpfs /tmp."""
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="mjolnir-test-tmpwt-") as td:
            src_dir = Path(td) / "workspace"
            out_dir = Path(td) / "output"
            src_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            (src_dir / "lib.rs").write_text("pub fn v() -> u8 { 1 }\n", encoding="utf-8")
            for git_cmd in (
                ["init"],
                ["config", "user.email", "test@local"],
                ["config", "user.name", "Test"],
                ["add", "-A"],
                ["commit", "-m", "init"],
            ):
                subprocess.run(
                    ["git", "-C", str(src_dir), *git_cmd],
                    capture_output=True,
                    check=True,
                )

            sb = WorktreeSandbox(src_dir, out_dir, "vuln-tmp-git")
            sb.setup()
            try:
                if sb._probe_bwrap_netns():
                    env = sb._build_env()
                    wrapped = sb._wrap_bwrap_command(["git", "rev-parse", "HEAD"], env)
                    res = subprocess.run(
                        wrapped,
                        cwd=str(sb.worktree_dir),
                        env=env,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(res.returncode, 0, msg=res.stderr)
                    self.assertEqual(len(res.stdout.strip()), 40)
            finally:
                sb.cleanup()


if __name__ == "__main__":
    unittest.main()
