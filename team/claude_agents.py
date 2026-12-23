"""Runs one agent call through the Claude Agent SDK, fenced into its workspace."""
import asyncio
import os
import tomllib
from pathlib import Path, PureWindowsPath

from claude_agent_sdk import (ClaudeAgentOptions, ClaudeSDKError, HookMatcher, ResultMessage,
                              query)

from . import handoff

READ_TOOLS = ("Read", "Glob", "Grep")
WRITE_TOOLS = ("Write", "Edit")
OUTPUT_TOOL = "StructuredOutput"  # added by the SDK when output_format is set


def refusal(workspace, writable, tool, tool_input, hidden=()):
    """Return why a tool call isn't allowed, or an empty string if it is."""
    if tool == OUTPUT_TOOL:
        return ""
    if tool not in READ_TOOLS + WRITE_TOOLS:
        return f"{tool} is not available to you."
    workspace = Path(workspace).resolve()
    raw = tool_input.get("path" if tool in ("Glob", "Grep") else "file_path") or "."
    try:
        # Elsewhere than on Windows, "C:/x" would count as a file inside the workspace.
        if PureWindowsPath(raw).drive and not Path(raw).is_absolute():
            return "You can only use files inside your workspace."
        target = (workspace / raw).resolve()
    except (OSError, ValueError, TypeError):
        return "That path is not valid."
    if not target.is_relative_to(workspace):
        return "You can only use files inside your workspace."
    # On a Mac, BRACKET_POOL/ and bracket_pool/ can be the same folder.
    seen = Path(str(target).casefold())
    for folder in (Path(str(workspace / name).casefold()) for name in hidden):
        # A search from above a hidden folder would reveal what's in it.
        if seen.is_relative_to(folder) or (tool in ("Glob", "Grep")
                                           and folder.is_relative_to(seen)):
            return (f"You can't see {', '.join(f'{name}/' for name in hidden)}. Set `path` to "
                    "another folder when you search.")
    for key in {"Glob": ("pattern",), "Grep": ("glob",)}.get(tool, ()):
        pattern = str(tool_input.get(key) or "")
        # A pattern could otherwise climb out of the folder that was just checked.
        if ".." in pattern or ":" in pattern or pattern.startswith(("/", "\\", "~")):
            return "Search patterns must stay inside your workspace."
    if tool in WRITE_TOOLS:
        if not any(target.is_relative_to(workspace / f) and target != workspace / f
                   for f in writable):
            allowed = ", ".join(f"{f}/" for f in writable) or "nothing"
            return f"You can only change files in: {allowed}."
    return ""


class ClaudeRunner:
    def __init__(self, root):
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set, so the live agents can't run.\n"
                "Create a key in the Claude Console (https://platform.claude.com), then set it "
                "in this terminal.\nThe `demo` command works without one.")
        self.root = Path(root)
        with (self.root / "agents.toml").open("rb") as f:
            self.config = tomllib.load(f)

    def run(self, role, prompt, workspace, budget_usd):
        return asyncio.run(self._run(role, prompt, Path(workspace), budget_usd))

    def options(self, role, workspace, budget_usd):
        config = self.config[role]
        tools = [*READ_TOOLS, *(WRITE_TOOLS if config["write"] else ())]

        async def guard(data, tool_use_id, context):
            reason = refusal(workspace, config["write"], data["tool_name"], data["tool_input"],
                             config.get("hide", ()))
            if not reason:
                return {}
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": reason}}

        return ClaudeAgentOptions(
            model=config["model"],
            effort=config["effort"],
            system_prompt=(self.root / "prompts" / f"{role}.md").read_text(encoding="utf-8"),
            cwd=workspace,
            tools=tools,
            allowed_tools=[*tools, OUTPUT_TOOL],
            permission_mode="dontAsk",
            setting_sources=[],  # ignore your personal Claude Code settings
            max_turns=config["max_turns"],
            max_budget_usd=min(config["max_usd"], budget_usd),
            output_format={"type": "json_schema", "schema": handoff.schema(role)},
            hooks={"PreToolUse": [HookMatcher(hooks=[guard], on_failure="block")]},
        )

    async def _run(self, role, prompt, workspace, budget_usd):
        result, error = None, ""
        try:
            async for message in query(prompt=prompt,
                                       options=self.options(role, workspace, budget_usd)):
                if isinstance(message, ResultMessage):
                    result = message
        except ClaudeSDKError as exc:  # also raised after an error result was delivered
            error = str(exc)
        cost = (result.total_cost_usd or 0.0) if result else 0.0
        turns = result.num_turns if result else 0
        if result is None:
            return handoff.AgentResult(None, cost, turns, error or "no result was returned")
        if result.is_error or result.subtype != "success":
            detail = "; ".join(result.errors or []) or result.result or error
            return handoff.AgentResult(None, cost, turns, f"{result.subtype}: {detail}")
        try:
            return handoff.AgentResult(handoff.parse(role, result.structured_output), cost, turns)
        except ValueError as exc:
            return handoff.AgentResult(None, cost, turns, str(exc))
