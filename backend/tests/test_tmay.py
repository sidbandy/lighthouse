""""Tell me about yourself", built from the corpus.

It opens nearly every interview and is the one answer that can be written in
advance. These pin the rules that make it safe to say out loud: refuse with
nothing real to say, only this operator's facts, no claim about a company that
did not come off its own board, and a length that actually fits the window."""

import uuid

import pytest
from sqlalchemy.orm import Session

from lighthouse.core import llm
from lighthouse.core.corpus import FactInput, add_fact
from lighthouse.core.db import engine
from lighthouse.core.models import Company, OperatorProfile, Posting
from lighthouse.practice import tmay


@pytest.fixture
def session():
    connection = engine.connect()
    transaction = connection.begin()
    sess = Session(bind=connection)
    try:
        yield sess
    finally:
        sess.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def user_id():
    return uuid.uuid4()


def fact(session, user_id, fact_type, title, body=""):
    return add_fact(
        session, FactInput(fact_type=fact_type, title=title, body=body), user_id=user_id
    )


def company(session, *, with_posting=True, name="Optiver"):
    slug = uuid.uuid4().hex[:10]
    comp = Company(name=name, canonical_name=f"{name.lower()} {slug}")
    session.add(comp)
    session.flush()
    if with_posting:
        session.add(
            Posting(
                company_id=comp.id, title="Quantitative Developer Intern",
                normalized_title="quantitative developer intern",
                url=f"https://ex.test/{slug}", canonical_url=f"https://ex.test/{slug}",
                is_active=True,
            )
        )
        session.flush()
    return comp


class Scripted:
    name = llm.Provider.GEMINI

    def __init__(self, text):
        self.text = text

    def complete(self, conversation):
        return self.text


class TestRefusal:
    def test_an_empty_corpus_is_refused(self, session, user_id):
        with pytest.raises(tmay.CannotBuild, match="Nothing in your corpus"):
            tmay.build(session, user_id=user_id)

    def test_only_this_operators_facts_are_used(self, session, user_id):
        from lighthouse.core.config import get_settings

        fact(session, get_settings().operator_id, "project", "Not mine")
        mine = fact(session, user_id, "project", "Ledger", "A finance tracker in Rust.")

        built = tmay.build(session, user_id=user_id)

        assert "Ledger" in built.script and "Not mine" not in built.script
        assert built.source_fact_ids == [mine.id]


class TestTheScript:
    def test_it_leads_with_who_they_are(self, session, user_id):
        session.add(
            OperatorProfile(
                user_id=user_id, school="UT Austin", major="Computer Science",
                graduation_year=2028,
            )
        )
        fact(session, user_id, "project", "Ledger", "A finance tracker.")

        script = tmay.build(session, user_id=user_id).script

        assert script.startswith("I'm a Computer Science student at UT Austin, graduating in 2028.")

    def test_with_no_profile_it_claims_nothing_about_them(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")

        script = tmay.build(session, user_id=user_id).script

        assert "student" not in script.lower()

    def test_experience_leads_over_projects(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")
        fact(session, user_id, "experience", "Intern at Cloudify", "Built ingest pipelines.")

        script = tmay.build(session, user_id=user_id).script

        assert script.index("Cloudify") < script.index("Ledger")

    def test_it_fits_the_window(self, session, user_id):
        for i in range(3):
            fact(session, user_id, "project", f"Project {i}", "Built a service that does things.")

        built = tmay.build(session, user_id=user_id)
        low, high = built.seconds_range

        assert 20 <= low <= high <= tmay.HARD_MAX_SECONDS
        assert "seconds" in built.timing_note()

    def test_at_most_three_highlights(self, session, user_id):
        for i in range(6):
            fact(session, user_id, "project", f"Project {i}", "Detail.")

        assert len(tmay.build(session, user_id=user_id).source_fact_ids) == tmay.HIGHLIGHTS


class TestTheCompanyLine:
    def test_it_cites_a_real_posting(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")
        comp = company(session)

        built = tmay.build(session, company_id=comp.id, user_id=user_id)

        assert "the Quantitative Developer Intern opening" in built.script
        assert built.company_hook == "the Quantitative Developer Intern opening"

    def test_no_posting_means_no_invented_reason(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")
        comp = company(session, with_posting=False)

        built = tmay.build(session, company_id=comp.id, user_id=user_id)

        assert built.company_hook is None
        for puffery in ("culture", "mission", "admired", "world-class", "innovative"):
            assert puffery not in built.script.lower()

    def test_without_a_company_it_says_nothing_about_one(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")

        built = tmay.build(session, user_id=user_id)

        assert built.company_name is None and built.company_hook is None


class TestGrounding:
    def test_an_invented_figure_is_replaced_and_labelled(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")

        built = tmay.build(
            session, user_id=user_id,
            provider=Scripted("I'm a student. I grew Ledger to 40,000 users."),
        )

        assert "40,000" not in built.script
        assert built.provider == llm.Provider.RULE_BASED.value
        assert built.is_fallback is True
        assert any("40,000" in w or "40000" in w for w in built.warnings)

    def test_a_grounded_script_is_kept(self, session, user_id):
        fact(session, user_id, "project", "Ledger", "A finance tracker.")
        text = "I'm a student who built Ledger, a finance tracker. I'd like to do more of that."

        built = tmay.build(session, user_id=user_id, provider=Scripted(text))

        assert built.script == text
        assert built.is_fallback is False
