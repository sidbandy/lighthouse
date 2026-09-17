"""Every endpoint, called the way the browser calls it.

These exist because of a specific bug that every other test missed. A route
handler called another route handler directly to reuse its response; done that
way, FastAPI's ``Query(default=6)`` arrives as the raw ``Query`` object rather
than as ``6``, and the first comparison against it raises. Unit tests over the
service layer all passed, the type checker was happy, and the endpoint returned
500 the moment a browser touched it — surfacing as a CORS error, which points at
entirely the wrong thing.

So: one request per endpoint, asserting it answers at all. Cheap, fast, and it
catches the whole family of "wired up wrong" that pure-function tests cannot
see. Every write goes to a scratch user so the real operator's data is untouched.
"""

import pytest
from fastapi.testclient import TestClient

from lighthouse.api import app


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def _isolate_writes(scratch_operator):
    """Every write in this module goes to a throwaway operator and is deleted
    afterwards. See ``scratch_operator`` in conftest for why identity rather
    than a transaction is what isolates these.

    Before this existed, each suite run left one committed row per write
    endpoint behind in whatever database the suite was pointed at — invisible,
    individually harmless, and unbounded.
    """


class TestReads:
    """Every GET answers. A 500 here is a wiring fault, not a data problem."""

    @pytest.mark.parametrize(
        "path",
        [
            "/health",
            "/api/postings?limit=1",
            "/api/discover?per_lane=1",
            "/api/cycles",
            "/api/sources/health",
            "/api/sources/breakdown",
            "/api/ingest/sources",
            "/api/ingest/refresh",
            "/api/corpus",
            "/api/corpus/stories",
            "/api/corpus/coverage",
            "/api/onboarding",
            "/api/onboarding/majors",
            "/api/applications",
            "/api/resume/versions",
            "/api/network/contacts",
            "/api/network/overview",
            "/api/network/referrals",
            "/api/study",
            "/api/study/patterns",
            "/api/practice/question",
            "/api/briefing/weekly",
            "/api/briefing/triage",
            "/api/companies/cycle-timing?season=summer&term_year=2027",
            "/api/companies/target-timing?season=summer&term_year=2027",
            "/api/schedule",
            "/api/schedule.ics",
        ],
    )
    def test_it_answers(self, client, path):
        response = client.get(path)
        detail = f"{path} -> {response.status_code} {response.text[:200]}"
        assert response.status_code == 200, detail


class TestWrites:
    def test_logging_an_attempt_returns_the_rebuilt_page(self, client):
        """The exact path that was broken: a POST whose response is the whole
        page, rebuilt."""
        response = client.post(
            "/api/study/attempts",
            json={"problem_slug": "two-sum", "outcome": "solved_clean"},
        )
        assert response.status_code == 201, response.text
        body = response.json()
        assert "suggestions" in body and "patterns" in body and "reviews" in body

    def test_an_unknown_outcome_is_rejected_cleanly(self, client):
        response = client.post(
            "/api/study/attempts",
            json={"problem_slug": "two-sum", "outcome": "nailed_it"},
        )
        assert response.status_code == 422

    def test_reviewing_an_answer_returns_all_three_layers(self, client):
        response = client.post(
            "/api/practice/answer",
            json={
                "transcript": (
                    "We were behind on the pipeline and I had to fix it before the demo. "
                    "So I rewrote the parser. As a result it ran faster."
                ),
                "duration_sec": 60,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["delivery"]["is_measurable"]
        assert len(body["structure"]) == 4
        assert "drift" in body

    def test_an_empty_transcript_is_refused(self, client):
        response = client.post(
            "/api/practice/answer", json={"transcript": "   ", "duration_sec": 10}
        )
        assert response.status_code == 422

    def test_parsing_a_paste_saves_nothing(self, client):
        response = client.post(
            "/api/network/parse",
            json={"text": "Jane Doe\nSoftware Engineer at Stripe"},
        )
        assert response.status_code == 200
        assert [c["name"] for c in response.json()] == ["Jane Doe"]
        assert client.get("/api/network/contacts").json() == []

    def test_a_contact_round_trips(self, client):
        created = client.post(
            "/api/network/contacts",
            json={"name": "Fixture Person", "company_name": "Fixture Co"},
        )
        assert created.status_code == 201, created.text
        contact_id = created.json()["id"]

        logged = client.post(
            f"/api/network/contacts/{contact_id}/interactions",
            json={"kind": "outreach", "summary": "hello"},
        )
        assert logged.status_code == 201
        assert logged.json()["stage"] == "awaiting_reply"

        assert client.delete(f"/api/network/contacts/{contact_id}").status_code == 204

    def test_drafting_refuses_without_a_corpus(self, client):
        """A message about the operator with nothing real behind it is the one
        artifact this project will not produce."""
        created = client.post("/api/network/contacts", json={"name": "Fixture Person"})
        contact_id = created.json()["id"]
        try:
            response = client.post(f"/api/network/contacts/{contact_id}/drafts")
            assert response.status_code == 422
            assert "corpus" in response.json()["detail"].lower()
        finally:
            client.delete(f"/api/network/contacts/{contact_id}")


class TestNotFound:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/postings/00000000-0000-4000-8000-000000000999",
            "/api/network/contacts/00000000-0000-4000-8000-000000000999/drafts",
            "/api/study/patterns/not-a-pattern/problems",
            "/api/study/topics/not-a-topic",
        ],
    )
    def test_unknown_ids_are_404_not_500(self, client, path):
        response = client.post(path) if "drafts" in path else client.get(path)
        assert response.status_code == 404, f"{path} -> {response.status_code}"


class TestThankYouAfterAnInterview:
    """The button end to end: offered once an interview is logged, accepted when
    pressed, and not a stage change."""

    @pytest.fixture
    def posting_id(self):
        import uuid as _uuid

        from lighthouse.core.db import SessionLocal
        from lighthouse.core.models import Company, Posting

        slug = _uuid.uuid4().hex[:12]
        with SessionLocal() as s:
            company = Company(name=f"Smoke {slug}", canonical_name=f"smoke {slug}")
            s.add(company)
            s.flush()
            posting = Posting(
                company_id=company.id, title="Smoke Intern", normalized_title="smoke intern",
                url=f"https://smoke.test/{slug}", canonical_url=f"https://smoke.test/{slug}",
            )
            s.add(posting)
            s.commit()
            pid, cid = posting.id, company.id
        yield pid
        # Core deletes, not session.delete: the ORM would null the posting's
        # company_id first instead of letting the database cascade, and the
        # application rows still reference the posting at this point.
        from sqlalchemy import delete

        with SessionLocal() as s:
            s.execute(delete(Posting).where(Posting.id == pid))
            s.execute(delete(Company).where(Company.id == cid))
            s.commit()

    def test_offered_accepted_and_not_a_stage(self, client, posting_id):
        app = client.post(f"/api/postings/{posting_id}/apply", json={"event_type": "applied"})
        assert app.status_code == 201, app.text
        app_id = app.json()["id"]

        after_interview = client.post(
            f"/api/applications/{app_id}/events", json={"event_type": "interview_completed"}
        ).json()
        offered = {t["event_type"] for t in after_interview["next_events"]}
        assert "thank_you_sent" in offered

        thanked = client.post(
            f"/api/applications/{app_id}/events", json={"event_type": "thank_you_sent"}
        )
        assert thanked.status_code == 200, thanked.text
        assert thanked.json()["stage"] == after_interview["stage"]

@pytest.fixture
def make_tracked(client):
    """A posting on the board, plus its cleanup. Postings are shared rows, so
    they are removed by hand; everything user-scoped goes with the scratch
    operator sweep."""
    import uuid as _uuid

    from sqlalchemy import delete

    from lighthouse.core.db import SessionLocal
    from lighthouse.core.models import Company, Posting

    made: list[tuple] = []

    def _make() -> str:
        slug = _uuid.uuid4().hex[:12]
        with SessionLocal() as s:
            company = Company(name=f"Bulk {slug}", canonical_name=f"bulk {slug}")
            s.add(company)
            s.flush()
            posting = Posting(
                company_id=company.id, title=f"Bulk Intern {slug}",
                normalized_title="bulk intern",
                url=f"https://bulk.test/{slug}", canonical_url=f"https://bulk.test/{slug}",
            )
            s.add(posting)
            s.commit()
            made.append((posting.id, company.id))
            pid = posting.id
        return client.post(f"/api/postings/{pid}/apply").json()["id"]

    yield _make

    with SessionLocal() as s:
        for posting_id, company_id in made:
            s.execute(delete(Posting).where(Posting.id == posting_id))
            s.execute(delete(Company).where(Company.id == company_id))
        s.commit()


class TestBulkEvents:
    """Logging ten rows one at a time is friction exactly when volume matters.
    The rule that keeps it honest: a transition that is not true from where a
    row sits is refused with a reason, never forced into the timeline every
    wait figure is computed from."""

    def test_one_event_across_several_applications(self, client, make_tracked):
        ids = [make_tracked() for _ in range(3)]

        body = client.post(
            "/api/applications/events/bulk",
            json={"application_ids": ids, "event_type": "applied"},
        ).json()

        assert len(body["updated"]) == 3
        assert body["skipped"] == []
        assert {a["stage"] for a in body["updated"]} == {"APPLIED"}

    def test_a_dishonest_transition_is_skipped_with_its_reason(self, client, make_tracked):
        saved = make_tracked()
        applied = make_tracked()
        client.post(f"/api/applications/{applied}/events", json={"event_type": "applied"})

        body = client.post(
            "/api/applications/events/bulk",
            json={"application_ids": [saved, applied], "event_type": "assessment_received"},
        ).json()

        assert [a["id"] for a in body["updated"]] == [applied]
        (skip,) = body["skipped"]
        assert skip["application_id"] == saved
        assert "Already at Saved" in skip["reason"]

    def test_an_unknown_application_is_reported_not_fatal(self, client, make_tracked):
        import uuid as _uuid

        real = make_tracked()
        body = client.post(
            "/api/applications/events/bulk",
            json={"application_ids": [real, str(_uuid.uuid4())], "event_type": "applied"},
        ).json()

        assert len(body["updated"]) == 1
        assert "No longer on the board" in body["skipped"][0]["reason"]

    def test_an_unknown_event_type_is_refused_outright(self, client, make_tracked):
        response = client.post(
            "/api/applications/events/bulk",
            json={"application_ids": [make_tracked()], "event_type": "vibes"},
        )

        assert response.status_code == 422
