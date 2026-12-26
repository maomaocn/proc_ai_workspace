"""Expose bounded structured conclusion fields, never raw tool JSON or reasoning."""

import time
from collections.abc import Awaitable, Callable

from langchain_core.messages import AIMessageChunk
from langchain_core.utils.json import parse_partial_json


class AssessmentStream:
    def __init__(self, emit: Callable[[dict], Awaitable[None]] | None, *, json_content=False):
        self.emit = emit
        self.json_content = json_content
        self.content = ""
        self.message_id = None
        self.calls: dict[int, dict] = {}
        self.received = 0
        self.preview = ""
        self.last_sent = 0.0

    def _preview_json(self, fragment: str):
        try:
            parsed = parse_partial_json(fragment)
        except (ValueError, TypeError, RecursionError):
            return
        if not isinstance(parsed, dict):
            return
        findings = parsed.get("findings")
        parts = [
            parsed.get("summary", ""),
            *(findings[:4] if isinstance(findings, list) else []),
        ]
        self.preview = "\n".join(p[:500] for p in parts if isinstance(p, str))[:1800]

    async def chunk(self, message):
        if not isinstance(message, AIMessageChunk):
            return
        text = message.content if isinstance(message.content, str) else ""
        chunks = message.tool_call_chunks
        if not text and not chunks:
            return  # Ignore terminal metadata chunks; retain the last conclusion for validation.
        identifier = getattr(message, "id", None)
        if identifier != self.message_id:
            self.message_id = identifier
            self.calls = {}
            self.content = ""
            self.received = 0
            self.preview = ""
        self.received += len(text)
        if self.json_content and text:
            self.content = (self.content + text)[:24000]
            self._preview_json(self.content)
        for call in chunks:
            key = call.get("index") or 0
            value = self.calls.setdefault(key, {"name": "", "args": ""})
            if call.get("name"):
                value["name"] += call["name"]
            args = call.get("args") or ""
            self.received += len(args)
            # A response that exceeds our display budget is left for final schema validation.
            value["args"] = (value["args"] + args)[:24000]
            if value["name"] == "AgentAssessment":
                self._preview_json(value["args"])
        if self.emit and time.monotonic() - self.last_sent >= 0.75:
            self.last_sent = time.monotonic()
            await self.emit(
                {
                    "phase": "GENERATING",
                    "preview": self.preview,
                    "received_chars": self.received,
                }
            )

    async def finish(self):
        if self.emit:
            await self.emit(
                {
                    "phase": "VALIDATING",
                    "preview": self.preview,
                    "received_chars": self.received,
                }
            )
