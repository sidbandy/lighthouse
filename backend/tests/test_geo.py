"""Radius filtering: "within 200 miles of Austin".

A state box cannot ask this -- Round Rock is the same search and Houston is
four hours away in the same state. The rule that matters is that an unresolved
or differently-stated place is never assumed near: the radius is a claim about
distance, and every label below that returns None was matching its famous
namesake before the fallback was tightened."""

import pytest

from lighthouse.discover.geo import labels_within, miles_between, resolve


class TestResolving:
    @pytest.mark.parametrize(
        "label",
        ["Austin, TX", "austin, tx", "AUSTIN, TX", "Austin, Texas", "Austin, TX, USA", "Austin"],
    )
    def test_the_forms_postings_actually_use(self, label):
        assert resolve(label) == (30.27, -97.74)

    @pytest.mark.parametrize(
        "label", ["Austin, MN", "Austin, CA", "Berkeley, MO", "Brooklyn, OH", "Fremont, NE"]
    )
    def test_a_stated_state_is_not_a_hint_to_guess(self, label):
        """These all matched their famous namesakes on the live table."""
        assert resolve(label) is None

    def test_a_known_namesake_resolves_to_itself(self):
        """Columbus, GA is a real place in the table. It is simply not Ohio."""
        assert resolve("Columbus, GA") != resolve("Columbus, OH")
        assert miles_between(resolve("Columbus, GA"), resolve("Columbus, OH")) > 400

    @pytest.mark.parametrize("label", ["Remote", "United States", "", None, "Anywhere"])
    def test_non_places_do_not_resolve(self, label):
        assert resolve(label) is None

    def test_noise_on_the_region_is_tolerated(self):
        assert resolve("Jersey City, NJ (multiple US)") == resolve("Jersey City, NJ")

    def test_ambiguous_bare_names_are_refused(self):
        """Portland, Columbus, Kansas City and Rochester are each in the table
        twice, so the bare name refuses: guessing puts a job in Maine into a
        search for Oregon. None of them appear bare in the posting table, so
        holding both costs nothing real."""
        for bare in ("Portland", "Columbus", "Rochester", "Kansas City"):
            assert resolve(bare) is None, bare
        assert resolve("Portland, OR") is not None
        assert resolve("Rochester, NY") is not None

    def test_a_foreign_city_is_not_its_north_american_namesake(self):
        assert miles_between(resolve("London, UK"), resolve("Toronto, ON")) > 3000


class TestDistance:
    def test_known_distances(self):
        austin, houston = resolve("Austin, TX"), resolve("Houston, TX")
        sf, nyc = resolve("San Francisco, CA"), resolve("New York, NY")

        assert 140 <= miles_between(austin, houston) <= 170
        assert 2500 <= miles_between(sf, nyc) <= 2650
        assert miles_between(austin, austin) == 0


class TestLabelsWithin:
    def test_it_includes_the_metro_and_excludes_the_far_side_of_the_state(self):
        labels = ["Austin, TX", "Round Rock, TX", "San Antonio, TX", "El Paso, TX", "Remote"]

        near = labels_within("Austin, TX", 100, labels)

        assert set(near) == {"Austin, TX", "Round Rock, TX", "San Antonio, TX"}

    def test_unresolvable_labels_are_left_out_not_assumed(self):
        assert labels_within("Austin, TX", 500, ["Remote", "United States", "Mars"]) == []

    def test_an_unknown_origin_matches_nothing(self):
        """Better an empty result the operator can see than a filter that
        silently stops filtering."""
        assert labels_within("Atlantis", 500, ["Austin, TX"]) == []
