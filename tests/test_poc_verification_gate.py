# Licensed under the Apache-2.0 license
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for lexical Rust/Cargo/Bazel test gates and PoC verification bundle enforcement."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "app"))
sys.path.insert(0, str(ROOT_DIR / "app" / "mjolnir"))

from data.exploit_finding import ExploitFinding  # noqa: E402
from providers.adk.phases.poc_creation import _assemble_ground_truth_poc_bundle  # noqa: E402
from utilities.worktree_sandbox import (  # noqa: E402
    CommandRecord,
    WorktreeSandbox,
    rust_non_test_code_unchanged,
)


class TestPocVerificationGate(unittest.TestCase):
    def test_rust_inline_test_lexical_gate_catches_sneaky_prod_edits(self) -> None:
        baseline = (
            "pub struct Buf<'a> { pub data: &'a [u8] }\n"
            "/* nested /* comment */ ok */\n"
            'pub fn check_tag(tag: &str) -> bool { tag == r#"expected"# }\n'
        )
        legit_mod = (
            baseline
            + "\n#[cfg(test)]\n#[allow(unused_imports)]\nmod tests {\n"
            + "    use super::{Buf, check_tag};\n"
            + "    #[test]\n"
            + '    fn poc_case() { assert!(!check_tag("bad")); }\n'
            + "}\n"
        )
        self.assertTrue(rust_non_test_code_unchanged(baseline, legit_mod))

        sneaky_mod = (
            baseline
            + "\npub fn injected_helper() -> bool { true }\n"
            + "#[cfg(test)]\nmod tests {\n    #[test]\n    fn poc() { assert!(super::injected_helper()); }\n}\n"
        )
        self.assertFalse(rust_non_test_code_unchanged(baseline, sneaky_mod))

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "repo"
            (repo_dir / "src").mkdir(parents=True)
            (repo_dir / "src" / "auth.rs").write_text(baseline, encoding="utf-8")
            ws_dir = tmp_path / "ws"

            sb = WorktreeSandbox(repo_dir, ws_dir, "VULN-C5-RS", isolate_network=False)
            sb.setup()
            try:
                sb.write_file("src/auth.rs", legit_mod)
                self.assertFalse(sb.has_production_code_modifications())

                sb.write_file("src/auth.rs", sneaky_mod)
                self.assertTrue(sb.has_production_code_modifications())
            finally:
                sb.cleanup()

    def test_scoped_cargo_toml_and_bazel_build_checks(self) -> None:
        cargo_base = (
            '[package]\nname = "demo"\nversion = "0.1.0"\n\n[dependencies]\nzeroize = "1"\n'
        )
        bazel_base = (
            'load("@rules_rust//rust:defs.bzl", "rust_library")\n\n'
            'rust_library(\n    name = "demo",\n    srcs = ["src/lib.rs"],\n)\n'
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "repo"
            (repo_dir / "src").mkdir(parents=True)
            (repo_dir / "src" / "lib.rs").write_text("pub fn f() {}\n", encoding="utf-8")
            (repo_dir / "Cargo.toml").write_text(cargo_base, encoding="utf-8")
            (repo_dir / "BUILD.bazel").write_text(bazel_base, encoding="utf-8")
            ws_dir = tmp_path / "ws"

            sb = WorktreeSandbox(repo_dir, ws_dir, "VULN-C5-BUILD", isolate_network=False)
            sb.setup()
            try:
                # 1. Safe [dev-dependencies] + [[test]] in Cargo.toml and rust_test in BUILD.bazel
                sb.write_file(
                    "Cargo.toml",
                    cargo_base + '\n[dev-dependencies]\nproptest = "1"\n',
                )
                sb.write_file(
                    "BUILD.bazel",
                    'load("@rules_rust//rust:defs.bzl", "rust_test")\n'
                    + bazel_base
                    + '\nrust_test(\n    name = "poc_test",\n    srcs = ["tests/poc.rs"],\n)\n',
                )
                self.assertFalse(sb.has_production_code_modifications())

                # 2. Unsafe [features] addition in Cargo.toml -> rejected
                sb.write_file(
                    "Cargo.toml",
                    cargo_base + "\n[features]\nbypass_auth = []\n",
                )
                self.assertTrue(sb.has_production_code_modifications())

                # 3. Reset Cargo.toml and test unsafe modification inside rust_library in BUILD.bazel -> rejected
                sb.write_file("Cargo.toml", cargo_base)
                sb.write_file(
                    "BUILD.bazel",
                    'load("@rules_rust//rust:defs.bzl", "rust_library")\n\n'
                    'rust_library(\n    name = "demo",\n    srcs = ["src/lib.rs"],\n    rustc_flags = ["--cfg=test"],\n)\n',
                )
                self.assertTrue(sb.has_production_code_modifications())
            finally:
                sb.cleanup()

    def test_poc_bundle_enforces_exit_zero_and_non_vacuous_tests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "repo"
            (repo_dir / "tests").mkdir(parents=True)
            (repo_dir / "tests" / "poc_test.rs").write_text(
                "#[test]\nfn base() {}\n", encoding="utf-8"
            )
            ws_dir = tmp_path / "ws"

            sb = WorktreeSandbox(repo_dir, ws_dir, "VULN-C5-EXIT", isolate_network=False)
            sb.setup()
            try:
                sb.write_file(
                    "tests/poc_test.rs",
                    "#[test]\nfn base() {}\n#[test]\n#[should_panic]\nfn poc() { panic!(); }\n",
                )

                # Case 1: Exit 0 with 1 passed lib test + 0 passed doc-tests -> ACCEPTED
                sb.command_history = [
                    CommandRecord(
                        command="cargo test poc",
                        returncode=0,
                        output=(
                            "running 1 test\ntest poc ... ok\n"
                            "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out\n"
                            "Doc-tests demo\nrunning 0 tests\n"
                            "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"
                        ),
                    )
                ]
                f_ok = ExploitFinding(
                    poc="valid",
                    test_command="cargo test poc",
                    test_output="",
                    poc_verified=True,
                    justification="Demonstrated panic cleanly via #[should_panic].",
                )
                bundle_ok = _assemble_ground_truth_poc_bundle(f_ok, sb)
                self.assertTrue(f_ok.poc_verified)
                self.assertIn("**Mechanical Gate Rejected**: `False`", bundle_ok)

                # Case 2: Non-zero exit code -> REJECTED
                sb.command_history = [
                    CommandRecord(
                        command="cargo test poc",
                        returncode=101,
                        output="error: test failed",
                    )
                ]
                f_nonzero = ExploitFinding(
                    poc="failed",
                    test_command="cargo test poc",
                    test_output="",
                    poc_verified=True,
                    justification="Claimed verified despite exit 101.",
                )
                bundle_nz = _assemble_ground_truth_poc_bundle(f_nonzero, sb)
                self.assertFalse(f_nonzero.poc_verified)
                self.assertIn("**Mechanical Gate Rejected**: `True`", bundle_nz)

                # Case 3: Exit 0 but vacuous 0-test filter across all targets -> REJECTED
                sb.command_history = [
                    CommandRecord(
                        command="cargo test nonexistent_filter",
                        returncode=0,
                        output=(
                            "running 0 tests\n"
                            "test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 4 filtered out\n"
                        ),
                    )
                ]
                f_vacuous = ExploitFinding(
                    poc="vacuous",
                    test_command="cargo test nonexistent_filter",
                    test_output="",
                    poc_verified=True,
                    justification="Claimed verified on 0-test filter.",
                )
                bundle_vac = _assemble_ground_truth_poc_bundle(f_vacuous, sb)
                self.assertFalse(f_vacuous.poc_verified)
                self.assertIn("**Vacuous Test Filter (`0` Tests Executed)**: `True`", bundle_vac)
            finally:
                sb.cleanup()


if __name__ == "__main__":
    unittest.main()
