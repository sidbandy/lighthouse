"""Outreach drafts.

The module most able to fabricate: it writes, in the operator's voice, a message
that a real person will read and that the operator will have to stand behind on
a call. 377 lines with no tests. These pin the rules that make it safe --
refuse on an empty corpus, only use this operator's facts, say which facts a
message rests on, never pass off a template as a model's work -- and the
templates themselves, which are what ships when no key is configured.

DB tests run in a transaction rolled back afterwards, scoped to fresh user ids.
"""

import uuid

import pytest
from sqlalchemy.orm import Session

from lighthouse.core import llm
from lighthouse.core.config import get_settings
from lighthouse.core.corpus import FactInput, add_fact
from lighthouse.core.db import engine
from lighthouse.core.models import Company, Contact, Posting
from lighthouse.network import drafts

KINDS = ("cold_outreach", "follow_up", "thank_you", "update", "reply")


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


def fact(session, user_id, title, body):
    return add_fact(
        session, FactInput(fact_type="project", title=title, body=body), user_id=user_id
    )


def contact(session, user_id, *, name="Priya Raman", company=None):
    row = Contact(
        user_id=user_id,
        name=name,
        company_id=company.id if company else None,
        company_name=company.name if company else "Optiver",
        role_title="Software Engineer",
    )
    session.add(row)
    session.flush()
    return row


def company_with_posting(session, *, title="Compiler Engineer Intern", where=("Austin, TX",)):
    slug = uuid.uuid4().hex[:10]
    comp = Company(name=f"Fixture {slug}", canonical_name=f"fixture {slug}")
    session.add(comp)
    session.flush()
    session.add(
        Posting(
            company_id=comp.id,
            title=title,
            normalized_title=title.lower(),
            url=f"https://boards.example/{slug}",
            canonical_url=f"https://boards.example/{slug}",
            is_active=True,
            location_labels=list(where),
        )
    )
    session.flush()
    return comp


class Scripted:
    """A provider that answers with whatever the test says, or raises."""

    name = llm.Provider.GEMINI

    def __init__(self, text=None, error=None):
        self.text, self.error = text, error

    def complete(self, conversation):
        if self.error:
            raise self.error
        return self.text


class TestRefusal:
    def test_an_empty_corpus_is_refused(self, session, user_id):
        with pytest.raises(drafts.CannotDraft, match="Nothing in your corpus"):
            drafts.draft_messages(session, contact(session, user_id), user_id=user_id)

    def test_another_operators_facts_are_never_borrowed(self, session, user_id):
        """The facts were read for the configured operator whatever user_id was
        passed, so a draft for one person could quote another person's
        history -- and an empty corpus stopped being refused whenever the
        configured operator had facts of their own."""
        fact(session, get_settings().operator_id, "Someone else's project", "Built a thing.")

        with pytest.raises(drafts.CannotDraft):
            drafts.draft_messages(session, contact(session, user_id), user_id=user_id)

    def test_only_this_operators_facts_are_used(self, session, user_id):
        fact(session, get_settings().operator_id, "Not mine", "Their work.")
        mine = fact(session, user_id, "Ledger", "A personal finance tracker in Rust.")

        (draft, *_) = drafts.draft_messages(session, contact(session, user_id), user_id=user_id)

        assert "Ledger" in draft.body
        assert "Not mine" not in draft.body
        assert set(draft.source_fact_ids) == {mine.id}


class TestTemplates:
    """With no key configured the template is what ships, so it has to be a
    message a person would send."""

    @pytest.mark.parametrize("kind", KINDS)
    def test_every_kind_is_short_specific_and_plain(self, session, user_id, kind):
        fact(session, user_id, "Ledger", "A personal finance tracker in Rust.\nSecond bullet.")

        for draft in drafts.draft_messages(
            session, contact(session, user_id), kind=kind, user_id=user_id
        ):
            assert draft.word_count <= drafts.MAX_WORDS
            assert "Ledger" in draft.body, "one checkable fact about the sender"
            assert "Second bullet" not in draft.body, "one clause, not the whole entry"
            for puffery in ("world-class", "amazing", "innovative", "passionate"):
                assert puffery not in draft.body.lower()

    def test_cold_outreach_offers_two_registers(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")

        written = drafts.draft_messages(session, contact(session, user_id), user_id=user_id)
        bodies = [d.body for d in written]

        assert len(bodies) == 2 and bodies[0] != bodies[1]

    @pytest.mark.parametrize("kind", ["follow_up", "thank_you", "update", "reply"])
    def test_other_kinds_do_not_pretend_to_offer_a_choice(self, session, user_id, kind):
        """Two identical drafts look like a choice and are not one."""
        fact(session, user_id, "Ledger", "A finance tracker.")

        assert len(
            drafts.draft_messages(session, contact(session, user_id), kind=kind, user_id=user_id)
        ) == 1

    def test_a_template_says_it_is_a_template(self, session, user_id):
        """With no key configured the rule-based provider is the configured one,
        so is_fallback was false and the UI never labelled these as templates."""
        fact(session, user_id, "Ledger", "A finance tracker.")

        (draft, *_) = drafts.draft_messages(
            session, contact(session, user_id), user_id=user_id,
            provider=llm.RuleBasedProvider(),
        )

        assert draft.provider == llm.Provider.RULE_BASED.value

    def test_a_blank_name_does_not_crash(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")

        (draft, *_) = drafts.draft_messages(
            session, contact(session, user_id, name="   "), user_id=user_id
        )

        assert draft.body.startswith("Hi")


class TestCompanyHook:
    def test_the_detail_about_them_comes_off_their_own_board(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")
        comp = company_with_posting(session)

        (draft, *_) = drafts.draft_messages(
            session, contact(session, user_id, company=comp), user_id=user_id
        )

        assert "the Compiler Engineer Intern opening in Austin, TX" in draft.body

    def test_no_known_company_means_no_invented_detail(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")

        for draft in drafts.draft_messages(session, contact(session, user_id), user_id=user_id):
            assert "I saw" not in draft.body


class TestModelOutput:
    def test_a_grounded_model_draft_names_every_fact_it_could_have_used(self, session, user_id):
        """The model is offered up to three facts and told to use one. Recording
        only the first as the source pointed the trace at the wrong fact whenever
        the model chose another."""
        a = fact(session, user_id, "Ledger", "A finance tracker.")
        b = fact(session, user_id, "Transit app", "Routing for city buses.")
        text = "Hi Priya — I built routing for city buses. Open to a short call?"

        (draft, *_) = drafts.draft_messages(
            session, contact(session, user_id), user_id=user_id, provider=Scripted(text)
        )

        assert draft.body == text
        assert set(draft.source_fact_ids) == {a.id, b.id}
        assert draft.is_fallback is False

    def test_an_invented_figure_is_replaced_and_labelled(self, session, user_id):
        """A figure the corpus does not contain is swapped for the template.
        It used to keep the model's name on it, so the UI claimed the model had
        written text it had not, and showed a grounding warning about text that
        was no longer there."""
        fact(session, user_id, "Ledger", "A finance tracker.")

        (draft, *_) = drafts.draft_messages(
            session,
            contact(session, user_id),
            user_id=user_id,
            provider=Scripted("I grew revenue by 340% at Ledger. Coffee?"),
        )

        assert "340" not in draft.body
        assert draft.provider == llm.Provider.RULE_BASED.value
        assert draft.is_fallback is True
        assert any("340" in w for w in draft.warnings), "the reason is still reported"

    def test_a_failing_provider_falls_back_to_the_template(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")

        (draft, *_) = drafts.draft_messages(
            session,
            contact(session, user_id),
            user_id=user_id,
            provider=Scripted(error=TimeoutError("quota")),
        )

        assert draft.is_fallback is True
        assert "Ledger" in draft.body

    def test_an_overlong_grounded_draft_is_flagged_not_cut(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")
        long = " ".join(["word"] * (drafts.MAX_WORDS + 30))

        (draft, *_) = drafts.draft_messages(
            session, contact(session, user_id), user_id=user_id, provider=Scripted(long)
        )

        assert any("over the" in w for w in draft.warnings)


class TestOneClause:
    def test_first_line_first_sentence(self):
        assert drafts._one_clause("Built X. Then Y.\nSecond bullet") == "Built X"

    def test_long_clauses_are_cut_at_a_word(self):
        out = drafts._one_clause("word " * 80, max_chars=40)

        assert len(out) <= 41 and out.endswith("…") and not out[:-1].endswith(" ")


class TestConversationMemory:
    """A follow-up three weeks after a coffee chat should reference what was
    actually discussed, from the operator's own log -- not 'just checking in',
    and not a recollection the template made up."""

    def _log(self, session, row, user_id, kind, summary, days_ago):
        from datetime import UTC, datetime, timedelta

        from lighthouse.network import contacts as contacts_service

        contacts_service.log_interaction(
            session,
            row,
            kind,
            summary=summary,
            occurred_at=datetime.now(UTC) - timedelta(days=days_ago),
            user_id=user_id,
        )
        session.flush()
        session.refresh(row)

    def test_a_thank_you_quotes_what_was_discussed(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")
        row = contact(session, user_id)
        topic = "the ingest pipeline they are rebuilding"
        self._log(session, row, user_id, "conversation", topic, 1)

        (draft,) = drafts.draft_messages(session, row, kind="thank_you", user_id=user_id)

        assert topic in draft.body

    def test_without_a_note_nothing_is_recalled(self, session, user_id):
        """Every thank-you used to say 'The part about your team's work stuck
        with me', whether or not anything had."""
        fact(session, user_id, "Ledger", "A finance tracker.")

        (draft,) = drafts.draft_messages(
            session, contact(session, user_id), kind="thank_you", user_id=user_id
        )

        assert "stuck with me" not in draft.body
        assert "talk about" not in draft.body

    def test_a_follow_up_states_the_real_gap(self, session, user_id):
        """It said 'a couple of weeks ago' about a note sent on any day."""
        fact(session, user_id, "Ledger", "A finance tracker.")
        row = contact(session, user_id)
        self._log(session, row, user_id, "outreach", "", 9)

        (draft,) = drafts.draft_messages(session, row, kind="follow_up", user_id=user_id)

        assert "9 days ago" in draft.body
        assert "couple of weeks" not in draft.body

    def test_a_conversation_outranks_a_newer_message(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")
        row = contact(session, user_id)
        self._log(session, row, user_id, "conversation", "their move to Rust services", 10)
        self._log(session, row, user_id, "note", "sent my resume over", 2)

        (draft,) = drafts.draft_messages(session, row, kind="update", user_id=user_id)

        assert "their move to Rust services" in draft.body

    def test_a_figure_from_the_note_is_grounded_but_not_a_corpus_fact(self, session, user_id):
        """The note may be quoted, so a model repeating its number is not
        fabrication. It is still not a corpus fact, so it is never provenance."""
        mine = fact(session, user_id, "Ledger", "A finance tracker.")
        row = contact(session, user_id)
        self._log(session, row, user_id, "conversation", "their 40-person platform team", 3)
        text = "Hi Priya — thanks for the chat about your 40-person platform team. Ledger next?"

        (draft,) = drafts.draft_messages(
            session, row, kind="thank_you", user_id=user_id, provider=Scripted(text)
        )

        assert draft.body == text, "not swapped for the template"
        assert set(draft.source_fact_ids) == {mine.id}

    def test_the_model_is_told_whether_there_is_a_note(self, session, user_id):
        fact(session, user_id, "Ledger", "A finance tracker.")
        row = contact(session, user_id)

        without = drafts._prompt(
            drafts.build_context(session, row, user_id=user_id), "thank_you", "direct"
        )
        self._log(session, row, user_id, "conversation", "latency budgets", 1)
        with_note = drafts._prompt(
            drafts.build_context(session, row, user_id=user_id), "thank_you", "direct"
        )

        assert "No note of any previous conversation" in without
        assert "latency budgets" in with_note
