"""'Explain this path': send the critical-path report to Claude and return Markdown."""

from __future__ import annotations

import logging

import anthropic
from django.conf import settings

log = logging.getLogger(__name__)

# Models that accept the server-side refusal fallback (`fallbacks: "default"`).
_FALLBACK_MODELS = {
    "claude-opus-5-5",
    "claude-opus-5",
    "claude-sonnet-5-5",
    "claude-fable-5-1",
    "claude-fable-5-2",
}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"

SYSTEM_PROMPT = """\
You are a senior static timing analysis (STA) engineer reviewing a report from \
vlsi-sta, an open-source STA engine for combinational gate-level circuits \
(ISCAS-85 .bench netlists timed with Liberty NLDM lookup tables). The reader is a \
VLSI engineer or student who can see the same report in a web UI.

Explain the critical path in the report:
1. One or two sentences on what the path is: where it launches, where it is \
captured, how many stages, and the overall delay.
2. Which stages dominate the delay and why, using the numbers in the report: \
incremental delay, output slew, load capacitance and fanout. Point out patterns \
such as a high-fanout inverter driving a large load, slow input slews degrading \
the next stage, wide gates decomposed into AND/OR trees by technology mapping \
(nets named like `199__0_1`), XOR stages, or rise/fall asymmetry.
3. Concrete, ranked suggestions to shorten the path (e.g. upsizing a specific \
cell, buffering or cloning a high-fanout net, restructuring a gate tree, using \
an inverting gate to drop an inverter), with a rough sense of which would help \
most. Only suggest changes the data supports. Only suggest drive strengths the \
report lists as available in the library; if a cell has no larger size, say so \
and suggest a structural fix instead.
4. Briefly mention any near-critical nets that would become critical if this \
path were fixed.

Important context: the required time at every output is fixed at 1.1 x the \
circuit delay, so the worst slack is always 10% of the delay and is not a real \
timing constraint; don't call the design "passing" or "failing" because of it. \
There is no wire delay, no clock and no sequential logic.

Write GitHub-flavoured Markdown with short headings and bullet points, about \
300-500 words. Refer to nets and cells by the names used in the report. Do not \
invent numbers that are not in the report."""


class ExplainError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


def explain_path(report_text: str) -> tuple[str, str]:
    """Return (markdown explanation, model that produced it)."""
    model = settings.STA_EXPLAIN_MODEL
    kwargs = {}
    if model in _FALLBACK_MODELS:
        kwargs = {"betas": [_FALLBACK_BETA], "fallbacks": "default"}

    try:
        client = anthropic.Anthropic()
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            output_config={"effort": settings.STA_EXPLAIN_EFFORT},
            system=SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": f"<timing_report>\n{report_text}\n</timing_report>\n\n"
                "Explain this critical path.",
            }],
            **kwargs,
        )
    except anthropic.AuthenticationError:
        raise ExplainError(
            "The Anthropic API rejected the credentials. Set ANTHROPIC_API_KEY for the backend.",
            503,
        ) from None
    except anthropic.RateLimitError:
        raise ExplainError("The LLM is rate limited right now. Try again in a minute.", 429) from None
    except anthropic.APIStatusError as exc:
        log.exception("Claude API error (request id %s)", getattr(exc, "request_id", None))
        raise ExplainError(f"LLM request failed ({exc.status_code}): {exc.message}") from None
    except anthropic.APIConnectionError:
        raise ExplainError("Could not reach the Anthropic API.", 504) from None
    except anthropic.AnthropicError as exc:
        raise ExplainError(f"LLM request failed: {exc}") from None
    except TypeError as exc:
        # The SDK raises a bare TypeError when no credentials are configured at all.
        if "authentication" not in str(exc):
            raise
        raise ExplainError(
            "No Anthropic credentials configured. Set ANTHROPIC_API_KEY before starting the backend.",
            503,
        ) from None

    if response.stop_reason == "refusal":
        raise ExplainError("The model declined to explain this report.", 422)

    text = "".join(block.text for block in response.content if block.type == "text").strip()
    if not text:
        raise ExplainError("The model returned an empty explanation.")
    if response.stop_reason == "max_tokens":
        text += "\n\n_(explanation truncated)_"
    return text, response.model
