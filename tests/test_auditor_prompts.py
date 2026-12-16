# Licensed under the Apache-2.0 license
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for RoT auditor prompt generalizations and language skill routing."""

from pathlib import Path
import sys
import unittest

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "app"))
sys.path.insert(0, str(ROOT_DIR / "app" / "mjolnir"))

from providers.adk.agents.auditor import build_auditor_instruction  # noqa: E402


class TestAuditorPromptsAndSkills(unittest.TestCase):
    def test_auditor_prompt_removes_opentitan_hardcoded_filters(self) -> None:
        auditor_md = (
            ROOT_DIR / "app" / "mjolnir" / "providers" / "adk" / "prompts" / "auditor.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("The UART Reachability Filter", auditor_md)
        self.assertNotIn("Watchdog Crash Exclusion", auditor_md)
        self.assertIn("Root-of-Trust (RoT) firmware and hardware RTL", auditor_md)
        self.assertIn("Project-Mandated Fault-Injection & Hardware Countermeasures", auditor_md)

    def test_language_skill_routing_for_rust_c_and_sv(self) -> None:
        rust_inst = build_auditor_instruction(extensions=["rs"])
        self.assertIn("# Rust Security Audit Guidelines", rust_inst)
        self.assertNotIn("# C/C++ Security Audit Guidelines", rust_inst)
        self.assertNotIn("# SystemVerilog / RTL Security Audit Guidelines", rust_inst)

        c_inst = build_auditor_instruction(extensions=[".c", ".h"])
        self.assertIn("# C/C++ Security Audit Guidelines", c_inst)
        self.assertNotIn("# Rust Security Audit Guidelines", c_inst)
        self.assertNotIn("# SystemVerilog / RTL Security Audit Guidelines", c_inst)

        sv_inst = build_auditor_instruction(extensions=["sv"])
        self.assertIn("# SystemVerilog / RTL Security Audit Guidelines", sv_inst)
        self.assertNotIn("# Rust Security Audit Guidelines", sv_inst)
        self.assertNotIn("# C/C++ Security Audit Guidelines", sv_inst)

        fallback_inst = build_auditor_instruction(extensions=None)
        self.assertIn("# Rust Security Audit Guidelines", fallback_inst)
        self.assertIn("# C/C++ Security Audit Guidelines", fallback_inst)
        self.assertIn("# SystemVerilog / RTL Security Audit Guidelines", fallback_inst)


if __name__ == "__main__":
    unittest.main()
