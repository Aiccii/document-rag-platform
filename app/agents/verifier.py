"""The Verifier is the last check before an answer reaches the user. It does two things:

(a) In plain code: every chunk id a claim cites must be one we really retrieved.
(b) With a model: for each claim, is it actually supported by the chunks it cites?

Claims that fail either check are dropped. If none are left, the answer becomes a refusal."""

from pathlib import Path

from app.agents.base import ChatFn, run_json_agent
from app.config import Settings
from app.schemas import (
    AnswerOutput, ChatMessage, Claim, ClaimVerdict, LLMUsage, RetrievedChunk, VerifierOutput,
)

PROMPT = (Path(__file__).parent.parent / "prompts" / "verifier.md").read_text(encoding="utf-8")


def check_citations(output: AnswerOutput, chunks: list[RetrievedChunk]) -> tuple[list[Claim], int]:
    """Keep only claims whose cited chunk ids were all really retrieved (and that cite something).

    Models sometimes invent a chunk id. Returns the claims we keep and how many we dropped.
    """
    valid = {c.chunk_id for c in chunks}
    kept = [
        claim for claim in output.claims
        if claim.text.strip() and claim.chunk_ids and all(cid in valid for cid in claim.chunk_ids)
    ]
    return kept, len(output.claims) - len(kept)


def _where(c: RetrievedChunk) -> str:
    """Source label shown with each chunk, so context that lives only in metadata (e.g. the year
    in a filename) is visible to the Verifier, as it already is to the Answerer."""
    return f"{c.filename} | page/slide {c.page_or_slide}" + (f" | {c.section}" if c.section else "")


def format_claims(claims: list[Claim], chunks: list[RetrievedChunk]) -> str:
    """Write the claims, each followed by the chunks it cites, as the text we show the Verifier."""
    by_id = {c.chunk_id: c for c in chunks}
    blocks = []
    for i, claim in enumerate(claims):
        cited = "\n".join(f"  [{cid} | {_where(by_id[cid])}] {by_id[cid].text}" for cid in dict.fromkeys(claim.chunk_ids))
        blocks.append(f"Claim {i}: {claim.text}\nCited chunks:\n{cited}")
    return "\n\n".join(blocks)


class Verifier:
    """Asks a model whether each claim is backed up by the chunks it cites."""

    def __init__(self, settings: Settings, chat_fn: ChatFn) -> None:
        self.settings = settings
        self.chat_fn = chat_fn

    def judge(
        self, claims: list[Claim], chunks: list[RetrievedChunk]
    ) -> tuple[dict[int, ClaimVerdict], list[LLMUsage]]:
        """Ask the model for a verdict on each claim, keyed by the claim's position in the list.

        If the model gives two verdicts for one claim, the claim counts as supported only if both
        say so. A claim the model skipped has no entry.
        """
        out, usage = run_json_agent(
            self.chat_fn, agent="verifier", model=self.settings.verifier_model,
            messages=[
                ChatMessage(role="system", content=PROMPT),
                ChatMessage(role="user", content=format_claims(claims, chunks)),
            ],
            schema=VerifierOutput,
        )
        verdicts: dict[int, ClaimVerdict] = {}
        for v in out.verdicts:
            prev = verdicts.get(v.claim_index)
            verdicts[v.claim_index] = v if prev is None else ClaimVerdict(
                claim_index=v.claim_index, supported=prev.supported and v.supported, reason=v.reason
            )
        return verdicts, usage

    def verify(
        self, claims: list[Claim], chunks: list[RetrievedChunk]
    ) -> tuple[list[Claim], int, list[LLMUsage]]:
        """Keep only the claims the Verifier says are supported.

        We are strict: a claim with no verdict, or with an "unsupported" verdict, is dropped.
        Returns the kept claims, how many were dropped, and the model usage.
        """
        verdicts, usage = self.judge(claims, chunks)
        kept = [c for i, c in enumerate(claims) if i in verdicts and verdicts[i].supported]
        return kept, len(claims) - len(kept), usage
