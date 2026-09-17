"""Facts pulled from a description, and the two ways that goes wrong.

Both cases here were found by running the extractor over real postings rather
than by reading it. A pattern matching "thrives under tight deadlines" reports a
soft-skills bullet as this posting's closing date; a GPA pattern with no bound
reports "8.00" -- a ten-point scale -- beside US postings on a four-point one.
Each produces a confident, checkable-looking fact that is simply wrong, which is
worse than extracting nothing.
"""

import pytest

from lighthouse.discover.brief import build


def _brief(text: str):
    return build(text)


class TestDeadline:
    def test_reads_a_real_application_deadline(self):
        b = _brief("Application Deadline: Friday, 28th August 2026.")
        assert b.deadline is not None
        assert "28th August" in b.deadline.value

    def test_reads_apply_by_phrasing(self):
        b = _brief("Please apply by 15 March 2027 to be considered.")
        assert b.deadline is not None

    def test_reads_deadline_to_apply(self):
        b = _brief("The deadline to apply for this opportunity is Friday, July 31.")
        assert b.deadline is not None

    def test_ignores_deadlines_as_a_soft_skill(self):
        """The false positive that made this field untrustworthy: a large
        minority of postings say something like this in their responsibilities,
        and none of them are stating a closing date."""
        for sentence in (
            "You work well under tight deadlines and juggle competing priorities.",
            "We move fast, hit our deadlines, and focus on how we can deliver.",
            "Manage project workflows and deadlines across multi-channel campaigns.",
        ):
            assert _brief(sentence).deadline is None

    def test_says_nothing_when_the_posting_says_nothing(self):
        assert _brief("We are hiring a software engineering intern.").deadline is None


class TestGpa:
    def test_reads_a_stated_floor(self):
        b = _brief("Candidates must have a GPA of 3.0 or above.")
        assert b.gpa is not None and b.gpa.value == "3.0"

    def test_reads_the_trailing_form(self):
        b = _brief("Minimum 3.5 GPA required.")
        assert b.gpa is not None and b.gpa.value == "3.5"

    def test_drops_an_out_of_scale_figure(self):
        """A ten-point scale rendered as a GPA requirement beside four-point
        postings invites exactly the wrong conclusion, and the posting never
        said which scale it meant, so converting would be inventing."""
        assert _brief("Student with a current GPA of 8.00 in Computer Science.").gpa is None

    def test_keeps_the_evidence_sentence(self):
        b = _brief("Applicants need a cumulative GPA of 3.2 to qualify.")
        assert b.gpa is not None
        assert "3.2" in b.gpa.evidence


class TestProratedPay:
    def test_adds_a_second_reading_of_an_annualised_intern_salary(self):
        """Quant firms quote interns an annualised base. The extraction is
        correct and reads as absurd, so the term figure goes beside it."""
        b = _brief(
            "The base salary for this position is $250,000 per year. "
            "This is a 10 week summer internship."
        )
        assert b.compensation is not None
        assert b.compensation.value.startswith("$250,000 per year")
        assert "~$48k over 10 weeks" in b.compensation.value

    def test_never_replaces_the_stated_figure(self):
        b = _brief("Base salary is $300,000 per year. The program runs 9 weeks.")
        assert "$300,000 per year" in b.compensation.value

    def test_leaves_hourly_pay_alone(self):
        b = _brief("Compensation is $45.00 per hour. The internship runs for 12 weeks.")
        assert b.compensation.value == "$45.00 per hour"

    def test_does_nothing_without_a_stated_length(self):
        """Both halves have to come from the posting. Assuming ten weeks would
        be inventing the number the whole line exists to avoid."""
        b = _brief("The annual base salary is $120,000.")
        assert b.compensation.value == "$120,000 per year"

    def test_ignores_a_length_that_is_not_weeks(self):
        b = _brief("Base salary $200,000 per year. This is a 6 month placement.")
        assert "over" not in b.compensation.value


class TestProcessStepsNameTheInterview:
    """These render as "Interview process, as stated", so a match is a claim
    someone prepares for. Every sentence below is from a real posting in the
    table on 17 Sep 2026. On 580 descriptions the old "Behavioural interview"
    pattern fired 24 times and was wrong every time."""

    def _steps(self, text):
        from lighthouse.discover import brief

        return {label for label, pat in brief._PROCESS_STEPS if pat.search(text)}

    @pytest.mark.parametrize(
        "sentence",
        [
            "a global product design and technology company, with a"
            " diversified portfolio of 5-star rated lifestyle solutions",
            "Harness & PCBA fabrication experience or proven competency"
            " in mechanical system design and analysis",
            "Proficient in SQL or advanced competency in MS Excel",
            "pipeline conversion tracking by gathering behavioral signals, post-event feedback",
            "Complex system-on-chip verification - Behavioral level"
            " modeling and model equivalence checking",
            "interpreting neural signals and behavioral data, to developing novel BCI paradigms",
            "The ASTE team works on autonomy behavioral validation.",
            "a rising star on the team",
        ],
    )
    def test_not_a_behavioural_round(self, sentence):
        assert "Behavioural interview" not in self._steps(sentence)

    @pytest.mark.parametrize(
        ("sentence", "label"),
        [
            (
                "Anduril Mission Engineering Operations Analysts (AME OA)"
                " provide rigorous analysis", "Online assessment",
            ),
            ("forecast product business case viability, opportunities, and risks", "Case study"),
            (
                "contribute to our customer advocacy program by supporting"
                " case study development", "Case study",
            ),
            (
                "Participate in design reviews and code reviews with senior"
                " engineers", "Portfolio review",
            ),
            ("Competitive salary and take-home pay", "Online assessment"),
        ],
    )
    def test_ordinary_duties_are_not_interview_rounds(self, sentence, label):
        assert label not in self._steps(sentence)

    @pytest.mark.parametrize(
        ("sentence", "label"),
        [
            (
                "an online programming test will be emailed to you via"
                " HackerRank", "Online assessment",
            ),
            (
                "shortlisted candidates will be invited to complete an"
                " online assessment", "Online assessment",
            ),
            ("you will receive an email invitation to participate in a case study", "Case study"),
            ("Expect a behavioral interview with the hiring manager", "Behavioural interview"),
            ("Answers in the STAR method are encouraged", "Behavioural interview"),
            ("a take-home assignment of about three hours", "Online assessment"),
            ("Portfolio Submission Instructions - A portfolio is required", "Portfolio review"),
            ("finalists are invited to a superday", "Onsite / final round"),
        ],
    )
    def test_real_rounds_are_still_found(self, sentence, label):
        assert label in self._steps(sentence)


class TestWorkingPatternIsThisRoles:
    """The first matching sentence decides a posting's working pattern, so one
    stray phrase was enough to mislabel it. Every sentence here is from a real
    posting in the table on 17 Sep 2026."""

    def _pattern(self, *sentences):
        from lighthouse.discover.brief import extract_arrangement

        fact = extract_arrangement(list(sentences))
        return fact.value.split(" · ")[0] if fact else None

    @pytest.mark.parametrize(
        "sentence",
        [
            "- Support pad technicians remotely or in person during installation",
            "- Perks : Daily Breakfast, Lunch Allowance, Onsite Gym & Workout Classes",
            "- In-office perks: lunch, snacks, drinks, and more",
            "Go onsite and meet with customer analysts to understand their questions",
            "This includes working on our hybrid-cloud high-performance compute clusters",
            "Additionally, if hired you will be required to attend in person onboarding.",
            (
                "Please note that applicants who progress to the offer stage may be asked"
                " to attend an in-person interview within one of the Cloudflare Offices."
            ),
            (
                "all members of our team can contribute effectively, whether they are"
                " working on-site, in a hybrid model, or fully remotely."
            ),
        ],
    )
    def test_not_a_statement_about_this_role(self, sentence):
        assert self._pattern(sentence) is None

    def test_a_negated_arrangement_does_not_win(self):
        """This posting was labelled Fully remote."""
        assert self._pattern(
            "Fully remote work is not available.",
            "This role follows a hybrid schedule and requires in-office presence"
            " three days per week.",
        ) == "Hybrid"

    @pytest.mark.parametrize(
        ("sentence", "expected"),
        [
            ("The program runs in person during Summer 2027 in our Chicago and New York offices.",
             "On-site"),
            ("- Ability to complete an in-person 12-week internship in our Sydney office.",
             "On-site"),
            ("This is a full-time internship, in-person role based in our San Mateo, CA office.",
             "On-site"),
            ("Able to work full time, onsite for a minimum of 12 consecutive weeks", "On-site"),
            ("At Geotab, we have adopted a flexible hybrid working model", "Hybrid"),
            ("5-20 hours a week, and fully remote (within the U.S.)", "Fully remote"),
            ("This role is hybrid; onsite gym and cafeteria available", "Hybrid"),
        ],
    )
    def test_real_arrangements_are_still_found(self, sentence, expected):
        assert self._pattern(sentence) == expected
