import unittest

from helpers import ENGINE, LAB, context, discussion, found, issue, label, pull

from recognition import rules


def run(rule_key, **data):
    ctx = context(**data)
    return rules.RULES[rule_key](ctx, ctx.config.rule(rule_key))


class ContributionRules(unittest.TestCase):
    def test_first_flush_credits_first_pr_and_coauthors_not_bots(self):
        result = run("firstFlush", pulls=[
            pull(1, "alice", "2026-01-01T00:00:00Z"),
            pull(2, "alice", "2026-02-01T00:00:00Z", coauthors=["bob"]),
            pull(3, "dependabot[bot]"),
        ])
        self.assertEqual(found(result), {("alice", "firstFlush"), ("bob", "firstFlush")})
        alice = next(c for c in result if c.login == "alice")
        self.assertTrue(alice.evidence.endswith("/pull/1"))

    def test_cipp_needs_a_closed_bug(self):
        result = run("cipp", pulls=[pull(1, "alice", closing=[["bug"]]),
                                    pull(2, "bob", closing=[["enhancement"]])])
        self.assertEqual(found(result), {("alice", "cipp")})

    def test_labeled_pull_requires_trunk_labeler_other_than_author(self):
        result = run("trenchless", pulls=[
            pull(1, "alice", labels=["refactor"], label_events=[label("refactor", "triager")]),
            pull(2, "triager", labels=["refactor"], label_events=[label("refactor", "triager")]),
            pull(3, "carol", labels=["refactor"], label_events=[label("refactor", "outsider")]),
            pull(4, "dave", labels=[], label_events=[label("refactor", "triager")]),
        ])
        self.assertEqual(found(result), {("alice", "trenchless")})

    def test_labeler_who_is_a_coauthor_is_not_credited(self):
        result = run("asBuilt", pulls=[
            pull(1, "alice", coauthors=["triager"], labels=["docs-fix"],
                 label_events=[label("docs-fix", "triager")]),
        ])
        self.assertEqual(found(result), {("alice", "asBuilt")})

    def test_base_flow_needs_consecutive_release_windows(self):
        tags = [{"name": "v1.0.0", "date": "2026-03-01T00:00:00Z"},
                {"name": "v1.1.0", "date": "2026-09-01T00:00:00Z"},
                {"name": "v1.1.1", "date": "2026-10-01T00:00:00Z"}]
        result = run("baseFlow", tags=tags, pulls=[
            pull(1, "alice", "2026-04-01T00:00:00Z"),
            pull(2, "alice", "2026-10-02T00:00:00Z"),
            pull(3, "bob", "2026-01-01T00:00:00Z"),
            pull(4, "bob", "2026-10-02T00:00:00Z"),
        ])
        self.assertEqual(found(result), {("alice", "baseFlow")})


class FileRules(unittest.TestCase):
    def test_dye_test_needs_an_added_case(self):
        result = run("dyeTest", pulls=[
            pull(1, "alice", files=[("tests/benchmarks/manufactured/new-case/model.inp", "ADDED")]),
            pull(2, "bob", files=[("tests/benchmarks/manufactured/old-case/model.inp", "MODIFIED")]),
            pull(3, "carol", files=[("src/solver.cpp", "ADDED")]),
        ])
        self.assertEqual(found(result), {("alice", "dyeTest")})

    def test_rain_gauge_needs_license_metadata(self):
        result = run("rainGauge", pulls=[
            pull(1, "alice", files=[("tests/regression/data/basin/model.inp", "ADDED"),
                                    ("tests/regression/data/basin/LICENSE", "ADDED")]),
            pull(2, "bob", files=[("tests/regression/data/other/model.inp", "ADDED")]),
        ])
        self.assertEqual(found(result), {("alice", "rainGauge")})

    def test_rating_curve_reads_the_lab_repo(self):
        result = run("ratingCurve", pulls=[
            pull(1, "alice", repo=LAB, files=[("notebooks/intro.ipynb", "ADDED")]),
            pull(2, "bob", repo=ENGINE, files=[("notebooks/intro.ipynb", "ADDED")]),
        ])
        self.assertEqual(found(result), {("alice", "ratingCurve")})

    def test_field_guide_needs_three_tutorials_in_a_closed_series_milestone(self):
        series = {"number": 4, "title": "Tutorial series: getting started", "state": "CLOSED",
                  "url": f"https://github.com/{LAB}/milestone/4"}
        open_series = dict(series, number=5, state="OPEN", url=f"https://github.com/{LAB}/milestone/5")
        tutorial = [("notebooks/t.ipynb", "ADDED")]
        result = run("fieldGuide", pulls=[
            *[pull(i, "alice", repo=LAB, files=tutorial, milestone=series) for i in (1, 2, 3)],
            *[pull(i, "bob", repo=LAB, files=tutorial, milestone=series) for i in (4, 5)],
            *[pull(i, "carol", repo=LAB, files=tutorial, milestone=open_series) for i in (6, 7, 8)],
        ])
        self.assertEqual(found(result), {("alice", "fieldGuide")})


class IssueRules(unittest.TestCase):
    def test_smoke_test_ignores_self_applied_labels(self):
        result = run("smokeTest", issues=[
            issue(1, "alice", ["reproducer-confirmed"], [label("reproducer-confirmed", "triager")]),
            issue(2, "triager", ["reproducer-confirmed"], [label("reproducer-confirmed", "triager")]),
        ])
        self.assertEqual(found(result), {("alice", "smokeTest")})

    def test_continuity_error_also_needs_bug(self):
        events = [label("mass-balance", "triager")]
        result = run("continuityError", issues=[
            issue(1, "alice", ["mass-balance", "bug"], events),
            issue(2, "bob", ["mass-balance"], events),
        ])
        self.assertEqual(found(result), {("alice", "continuityError")})

    def test_reported_by_credits_the_person_an_issue_was_filed_for(self):
        events = [label("reproducer-confirmed", "triager")]
        filed = "Found by Mitch.\n\nReported by: @mitch"
        result = run("smokeTest", issues=[
            issue(1, "officer", ["reproducer-confirmed"], events, body=filed),
            issue(2, "triager", ["reproducer-confirmed"], events, body="Reported by: @carol"),
            issue(3, "alice", ["reproducer-confirmed"], events,
                  body="Reported by: @dependabot[bot]"),
        ])
        # Issue 2 was filed by the labeller, so it doesn't count; issue 3 names a bot.
        self.assertEqual(found(result), {("mitch", "smokeTest")})
        self.assertIn("filed by @officer for @mitch", result[0].note)

    def test_cctv_crawl_counts_issues_in_one_release_window(self):
        triage = lambda: [{"type": "LabeledEvent", "actor": "triager",
                           "created_at": "2026-04-01T00:00:00Z"}]
        enough = [issue(i, f"user{i}", triage=triage()) for i in range(25)]
        result = run("cctvCrawl", issues=enough)
        self.assertEqual(found(result), {("triager", "cctvCrawl")})
        self.assertEqual(found(run("cctvCrawl", issues=enough[:24])), set())

    def test_datum_credits_the_linked_proposal_author_when_the_executive_director_accepts(self):
        link = f"Accepted: https://github.com/{ENGINE}/discussions/7"
        result = run("datum",
                     discussions=[discussion(7, "proposer")],
                     issues=[issue(1, "lead", ["rfc-accepted"],
                                   [label("rfc-accepted", "lead")], body=link),
                             issue(2, "bob", ["rfc-accepted"],
                                   [label("rfc-accepted", "triager")], body=link)])
        self.assertEqual(found(result), {("proposer", "datum")})

    def test_overflow_event_credits_the_discussion_behind_a_roadmap_item(self):
        result = run("overflowEvent",
                     discussions=[discussion(3, "idea-person")],
                     issues=[issue(9, "triager", ["roadmap"], [label("roadmap", "triager")],
                                   body=f"From https://github.com/{ENGINE}/discussions/3")])
        self.assertEqual(found(result), {("idea-person", "overflowEvent")})


class DiscussionRules(unittest.TestCase):
    def test_ripple_and_surcharge_thresholds(self):
        crowd = [f"p{i}" for i in range(10)]
        discussions = [discussion(1, "alice", ["alice"]),
                       discussion(2, "bob", ["carol"]),
                       discussion(3, "dave", crowd + ["dave"])]
        self.assertEqual(found(run("ripple", discussions=discussions)),
                         {("bob", "ripple"), ("dave", "ripple")})
        self.assertEqual(found(run("surcharge", discussions=discussions)), {("dave", "surcharge")})

    def test_wet_weather_response_counts_accepted_answers_in_release_week(self):
        tags = [{"name": "v1.0.0", "date": "2026-03-01T00:00:00Z"}]
        answer = lambda who, day, chooser="asker": {
            "author": who, "created_at": f"2026-03-0{day}T00:00:00Z", "chosen_by": chooser}
        result = run("wetWeatherResponse", tags=tags, discussions=[
            discussion(1, "asker", answer=answer("helper", 2)),
            discussion(2, "asker", answer=answer("helper", 3)),
            discussion(3, "asker", answer=answer("helper", 4)),
            discussion(4, "asker", answer=answer("selfie", 2, "selfie")),
            discussion(5, "asker", answer=answer("selfie", 3, "selfie")),
            discussion(6, "asker", answer=answer("selfie", 4, "selfie")),
        ])
        self.assertEqual(found(result), {("helper", "wetWeatherResponse")})

    def test_tributary_reads_the_first_pr_only(self):
        result = run("tributary", pulls=[
            pull(1, "newbie", "2026-01-01T00:00:00Z", body="Referred by: @mentor"),
            pull(2, "newbie", "2026-02-01T00:00:00Z", body="Referred by: @other"),
            pull(3, "selfish", body="Referred by: @selfish"),
        ])
        self.assertEqual(found(result), {("mentor", "tributary")})


class DetectAll(unittest.TestCase):
    def test_disabled_rules_do_not_run(self):
        ctx = context(pulls=[pull(1, "alice", files=[("po/fr.po", "ADDED")])])
        badges = {c.badge for c in rules.detect(ctx)}
        self.assertNotIn("unitConversion", badges)
        self.assertIn("firstFlush", badges)


if __name__ == "__main__":
    unittest.main()
