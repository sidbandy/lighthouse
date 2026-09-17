""""Tell me about yourself", built from the corpus.

The most under-prepared ninety seconds in the process. It opens nearly every
interview, it is the one answer you can write in advance, and almost nobody
does -- so it arrives as a rambling CV recital and sets the tone for everything
after it.

Three beats, in order: who you are now, two or three things you have actually
done, and why this company. Nothing else fits in ninety seconds, and the
discipline of cutting to it is most of what makes the answer good.

Every sentence traces to something real. The highlights are corpus facts and
their ids travel with the script. The reason for wanting the company comes from
a posting on their own board, the same checkable stand-in `network.drafts`
uses, or it is left out -- an invented "I've always admired your culture" is
exactly the sentence an interviewer stops listening to.

Refused on an empty corpus for the same reason a cold draft is: there is no
useful version of "introduce yourself using nothing about you".
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import llm
from ..core.models import Company, CorpusFact, Posting
from .delivery import WPM_HIGH, WPM_LOW

# The window the answer has to land in. Under forty seconds reads as
# under-prepared; past two minutes the interviewer has stopped listening.
TARGET_SECONDS = (60, 90)
HARD_MAX_SECONDS = 120
HIGHLIGHTS = 3


class CannotBuild(ValueError):
    """Raised when there is nothing real to introduce."""


@dataclass(slots=True)
class Tmay:
    script: str
    source_fact_ids: list[uuid.UUID]
    company_name: str | None
    company_hook: str | None
    provider: str
    is_fallback: bool
    grounding_note: str
    warnings: list[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len(self.script.split())

    @property
    def seconds_range(self) -> tuple[int, int]:
        """How long it runs, at a conversational pace rather than a read-aloud
        one. A range, because nobody delivers at a fixed rate."""
        return (
            round(self.word_count / WPM_HIGH * 60),
            round(self.word_count / WPM_LOW * 60),
        )

    def timing_note(self) -> str:
        low, high = self.seconds_range
        return f"About {low}-{high} seconds at a normal speaking pace ({self.word_count} words)."


def _highlights(session: Session, user_id: uuid.UUID) -> list[llm.SourceFact]:
    """The facts worth spending the middle of the answer on.

    Experience first, then projects: an internship is the stronger claim, and
    what someone was paid to do says more in one sentence than a side project.
    """
    facts = list(
        session.scalars(
            select(CorpusFact)
            .where(CorpusFact.user_id == user_id)
            .order_by(CorpusFact.created_at.desc())
        )
    )
    rank = {"experience": 0, "project": 1, "achievement": 2, "education": 3, "skill": 4}
    facts.sort(key=lambda f: rank.get(f.fact_type, 5))
    return [
        llm.SourceFact(fact_id=f.id, title=f.title, body=f.body or "")
        for f in facts[:HIGHLIGHTS]
    ]


def _company_hook(session: Session, company: Company | None) -> str | None:
    """One checkable thing about them, off their own board."""
    if company is None:
        return None
    posting = session.scalar(
        select(Posting)
        .where(Posting.company_id == company.id, Posting.is_active.is_(True))
        .order_by(Posting.posted_at.desc().nullslast())
        .limit(1)
    )
    if posting is None:
        return None
    return f"the {posting.title} opening"


def _opening_line(profile) -> str:
    """Who you are now, from the profile. Only what it actually holds."""
    bits: list[str] = []
    if profile is not None:
        year = getattr(profile, "graduation_year", None)
        major = (getattr(profile, "major", None) or "").strip()
        school = (getattr(profile, "school", None) or "").strip()
        if major and school:
            bits.append(f"I'm a {major} student at {school}")
        elif major:
            bits.append(f"I'm a {major} student")
        elif school:
            bits.append(f"I'm a student at {school}")
        if year:
            bits.append(f"graduating in {year}")
    if not bits:
        # No profile yet. Say nothing about who they are rather than guessing.
        return "Here's the short version of what I've been working on."
    return ", ".join(bits) + "."


def _clause(body: str, limit: int = 140) -> str:
    first = next((line.strip() for line in (body or "").splitlines() if line.strip()), "")
    clause = first.split(". ")[0].strip().rstrip(".;,")
    if len(clause) > limit:
        clause = clause[:limit].rsplit(" ", 1)[0] + "…"
    return clause


def _rule_based(profile, facts: list[llm.SourceFact], company: str | None, hook: str | None) -> str:
    """The script that ships with no key configured, so it has to be sayable."""
    lines = [_opening_line(profile)]

    for index, fact in enumerate(facts):
        detail = _clause(fact.body)
        # "I've also, B.S. Computer Science" does not read as a sentence.
        lead = "Most recently" if index == 0 else "Before that" if index == 1 else "Also"
        lines.append(f"{lead}, {fact.title}" + (f" — {detail}." if detail else "."))

    if company and hook:
        lines.append(
            f"I'm talking to {company} because of {hook}, and I'd like to work on that kind "
            "of problem next."
        )
    elif company:
        lines.append(f"I'm interested in {company} and what the team is working on now.")
    else:
        lines.append("I'm looking for a team where I can keep building things like that.")
    return " ".join(lines)


_SYSTEM = """You write a spoken 60-90 second "tell me about yourself" answer for a student.

Hard rules:
- Three beats: who they are now, two or three things they have done, why this company.
- Use only the facts given. Never invent, embellish or round a number.
- No superlatives about the company and no claims about its culture.
- First person, plain spoken sentences. It is said aloud, not read.
- No preamble, no headings, no bullet points. Return only the answer.
"""


def build(
    session: Session,
    *,
    company_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    provider: llm.LlmProvider | None = None,
) -> Tmay:
    from ..core.config import get_settings
    from ..core.onboarding import load_profile

    uid = user_id or get_settings().operator_id
    facts = _highlights(session, uid)
    if not facts:
        raise CannotBuild(
            "Nothing in your corpus to introduce yourself with. Add a project or an "
            "experience on My corpus first — this answer is only worth anything when "
            "every line of it is true."
        )

    profile = load_profile(session, user_id=uid)
    company = session.get(Company, company_id) if company_id else None
    company_name = company.name if company else None
    hook = _company_hook(session, company)
    fallback = _rule_based(profile, facts, company_name, hook)

    conversation = llm.Conversation(system=_SYSTEM, notes={"fallback": fallback}).user(
        f"Who they are: {_opening_line(profile)}\n"
        f"Company: {company_name or '(none named)'}\n"
        f"Checkable detail about the company: {hook or '(none available)'}\n"
        "Things they have done:\n"
        + "\n".join(f"- {f.title}: {f.body}" for f in facts)
    )
    completion = llm.complete(
        conversation, sources=facts, require_grounding=True, provider=provider
    )

    script = completion.text
    provider_name = completion.provider.value
    is_fallback = completion.is_fallback
    grounding = completion.grounding
    warnings: list[str] = []
    if not grounding.is_clean:
        warnings.append(grounding.describe())
        script = fallback
        provider_name = llm.Provider.RULE_BASED.value
        is_fallback = True
        grounding = llm.verify_grounding(script, facts)

    result = Tmay(
        script=script.strip(),
        source_fact_ids=[f.fact_id for f in facts],
        company_name=company_name,
        company_hook=hook,
        provider=provider_name,
        is_fallback=is_fallback,
        grounding_note=grounding.describe(),
        warnings=warnings,
    )

    low, high = result.seconds_range
    if high > HARD_MAX_SECONDS:
        warnings.append(f"About {high}s at a slow pace — cut it before the interview.")
    elif low < TARGET_SECONDS[0]:
        warnings.append(
            f"About {low}s — short for an opener. One more sentence on what you did."
        )
    return result
