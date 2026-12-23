"""The structured message every agent must finish with."""
from dataclasses import asdict, dataclass, field

ROLES = ("pm", "architect", "backend", "frontend", "fullstack", "reviewer", "security",
         "qa")

# What each role may say. The orchestrator decides what happens next.
STATUSES = {
    "pm": ("done", "question", "blocked"),
    "architect": ("done", "question", "blocked"),
    "backend": ("done", "contract_problem", "question", "blocked"),
    "frontend": ("done", "contract_problem", "question", "blocked"),
    "fullstack": ("done", "question", "blocked"),
    "reviewer": ("approved", "changes_requested", "question", "blocked"),
    "security": ("approved", "changes_requested", "question", "blocked"),
    "qa": ("done", "question", "blocked"),
}


@dataclass
class Handoff:
    status: str
    summary: str
    evidence: list[str] = field(default_factory=list)
    send_to: str = ""  # a suggestion; the orchestrator decides

    def to_dict(self):
        return asdict(self)


@dataclass
class AgentResult:
    """One agent call. `handoff` is None when the call failed; `error` says why."""
    handoff: Handoff | None
    cost_usd: float = 0.0
    turns: int = 0
    error: str = ""


def schema(role):
    return {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": list(STATUSES[role])},
            "summary": {"type": "string", "description": "What you did, found or need to know."},
            "evidence": {"type": "array", "items": {"type": "string"},
                         "description": "File and line, or a concrete failing example."},
            "send_to": {"type": "string", "enum": [*ROLES, "human"],
                        "description": "Who should act next. If something must change, who has to fix it."},
        },
        "required": ["status", "summary", "evidence", "send_to"],
        "additionalProperties": False,
    }


def parse(role, data):
    """Check an agent's output. Raises ValueError if it breaks the contract."""
    if not isinstance(data, dict):
        raise ValueError("the agent returned no structured handoff")
    status, summary = data.get("status"), data.get("summary")
    evidence, send_to = data.get("evidence", []), data.get("send_to", "")
    if status not in STATUSES[role]:
        raise ValueError(f"{role} may not return status {status!r}")
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("the handoff has no summary")
    if not isinstance(evidence, list) or not all(isinstance(e, str) for e in evidence):
        raise ValueError("evidence must be a list of strings")
    return Handoff(status, summary, evidence, send_to if isinstance(send_to, str) else "")
