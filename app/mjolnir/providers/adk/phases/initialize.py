# Licensed under the Apache-2.0 license
# SPDX-License-Identifier: Apache-2.0
import json
from typing import Union

from google.adk import Context
from google.adk.workflow import node

from utilities.logger import logger


@node
async def initialize(ctx: Context, node_input: str) -> Union[list[str], str]:
    """Saves global execution configs to session state and returns target files or ingest path."""
    logger.info("Initializing ADK execution parameters...")
    input_data = json.loads(node_input)

    ctx.state["model"] = input_data["model"]
    ctx.state["code_dir"] = input_data["code_dir"]
    ctx.state["threat_model_context"] = input_data["threat_model_context"]
    ctx.state["batch_size"] = input_data["batch_size"]
    ctx.state["run_dir"] = input_data.get("run_dir")
    ctx.state["diff_base"] = input_data.get("diff_base")
    ctx.state["diff_head"] = input_data.get("diff_head")
    ctx.state["files"] = input_data.get("files", [])
    ctx.state["ingest_path"] = input_data.get("ingest_path")
    ctx.state["mode"] = input_data["mode"]
    ctx.state["min_poc_severity"] = input_data.get("min_poc_severity", "Medium")
    ctx.state["test_path_tokens"] = input_data.get("test_path_tokens", [])
    ctx.state["extensions"] = input_data.get("extensions", [])
    ctx.state["enable_project_expert"] = input_data["enable_project_expert"]
    ctx.state.setdefault("vulnerabilities", [])
    ctx.state.setdefault("project_expert_qa_history", [])
    run_dir = ctx.state.get("run_dir")
    if run_dir and not ctx.state.get("project_expert_summary"):
        from pathlib import Path
        from constants import PROJECT_EXPERT_SUMMARY_FILENAME

        summary_file = Path(run_dir) / PROJECT_EXPERT_SUMMARY_FILENAME
        if summary_file.is_file():
            try:
                ctx.state["project_expert_summary"] = summary_file.read_text(
                    encoding="utf-8"
                ).strip()
            except Exception as e:
                logger.warning(
                    f"Failed to read cached {PROJECT_EXPERT_SUMMARY_FILENAME} from {summary_file}: {e}"
                )

    ingest_path = input_data.get("ingest_path")
    if ingest_path:
        return ingest_path
    return input_data["files"]
