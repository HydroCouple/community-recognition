import unittest
from datetime import date

from helpers import BADGES_MD, ENGINE, LAB, config, vocab

from recognition import commands, notify
from recognition.model import Candidate
from recognition.pipeline import propose
from recognition.render import contributors_md, pr_body
from recognition.vocab import parse_badges

TODAY = date(2026, 10, 10)


def cand(login, badge, evidence="https://github.com/x/y/pull/1", when="2026-01-01"):
    return Candidate(login, badge, evidence, badge, when)


def proposals(candidates, **overrides):
    args = dict(vocab=vocab(), awarded=set(), rejected=[], held=[], revoked=set(), optout=set(),
                is_bot=lambda login: login.endswith("[bot]"), previous_pending=[], today=TODAY)
    args.update(overrides)
    return propose(candidates, **args)


class Vocabulary(unittest.TestCase):
    def test_reads_every_badge_from_the_drafted_file(self):
        badges = vocab()
        self.assertEqual(len(badges), 27)
        self.assertEqual(badges["dyeTest"].anchor, "dye-test")
        self.assertEqual(badges["upstreamCredit"].name, "Upstream Credit")
        self.assertEqual(badges["dyeTest"].category, "Verification & testing")

    def test_duplicate_keys_are_rejected(self):
        row = '| 💧 | <a id="a"></a>**A** | x | Detected | `firstFlush` |'
        with self.assertRaises(ValueError):
            parse_badges(f"{row}\n{row}\n")


class Pipeline(unittest.TestCase):
    def test_each_filter_drops_with_a_reason(self):
        rows, dropped = proposals(
            [cand("a", "noSuchBadge"), cand("b[bot]", "ripple"), cand("c", "ripple"),
             cand("d", "ripple"), cand("e", "ripple"), cand("f", "ripple"), cand("g", "ripple"),
             cand("ok", "ripple")],
            optout={"c"}, revoked={("d", "ripple")}, awarded={("e", "ripple")},
            rejected=[{"login": "f", "badge": "ripple", "evidence": "https://github.com/x/y/pull/1"}],
            held=[{"login": "g", "badge": "ripple", "until": "2026-10-17"}])
        self.assertEqual([row["login"] for row in rows], ["ok"])
        self.assertEqual(sorted(reason for _, reason in dropped), sorted([
            "badge not in BADGES.md", "bot account", "opted out", "revoked", "already awarded",
            "rejected by a reviewer", "held by a reviewer"]))

    def test_rejection_is_specific_to_the_evidence(self):
        rows, _ = proposals(
            [cand("f", "ripple", "https://github.com/x/y/pull/1"),
             cand("f", "ripple", "https://github.com/x/y/pull/2", "2026-02-01")],
            rejected=[{"login": "f", "badge": "ripple", "evidence": "https://github.com/x/y/pull/1"}])
        self.assertEqual(rows[0]["evidence"], "https://github.com/x/y/pull/2")

    def test_expired_hold_lets_the_proposal_back(self):
        rows, _ = proposals([cand("g", "ripple")],
                            held=[{"login": "g", "badge": "ripple", "until": "2026-10-10"}])
        self.assertEqual(len(rows), 1)

    def test_earliest_evidence_wins_and_detection_date_is_kept(self):
        rows, _ = proposals(
            [cand("a", "ripple", "https://github.com/x/y/discussions/2", "2026-05-01"),
             cand("a", "ripple", "https://github.com/x/y/discussions/1", "2026-04-01")],
            previous_pending=[{"login": "a", "badge": "ripple", "detected_at": "2026-09-01"}])
        self.assertEqual(rows[0]["evidence"], "https://github.com/x/y/discussions/1")
        self.assertEqual(rows[0]["detected_at"], "2026-09-01")


class Commands(unittest.TestCase):
    pending = [{"login": "alice", "badge": "dyeTest", "evidence": "u1", "detected_at": "2026-10-01"},
               {"login": "bob", "badge": "ripple", "evidence": "u2", "detected_at": "2026-10-01"}]

    def test_parse_requires_a_reason_to_reject_and_reports_bad_lines(self):
        parsed, errors = commands.parse(
            "Thanks!\n/reject @alice dyeTest not a verification case\n/hold bob ripple\n"
            "/reject @carol ripple\n/hold ; rm -rf /")
        self.assertEqual([(c.verb, c.login, c.badge) for c in parsed],
                         [("reject", "alice", "dyeTest"), ("hold", "bob", "ripple")])
        self.assertEqual(len(errors), 2)

    def test_only_approvers_can_act(self):
        parsed, _ = commands.parse("/reject @alice dyeTest nope")
        pending, rejected, held, replies = commands.apply(parsed, "mallory", {"reviewer"},
                                                          self.pending, TODAY)
        self.assertEqual(pending, self.pending)
        self.assertEqual(rejected, [])
        self.assertIn("only badge reviewers", replies[0])

    def test_reject_and_hold_move_rows_out_of_pending(self):
        parsed, _ = commands.parse("/reject @alice dyeTest not a case\n/hold @bob ripple")
        pending, rejected, held, _ = commands.apply(parsed, "Reviewer", {"reviewer"},
                                                    self.pending, TODAY)
        self.assertEqual(pending, [])
        self.assertEqual(rejected[0]["reason"], "not a case")
        self.assertEqual(rejected[0]["evidence"], "u1")
        self.assertEqual(held[0]["until"], "2026-10-17")


class Rendering(unittest.TestCase):
    def test_contributors_table_links_badges_and_respects_opt_out(self):
        rows = [{"login": "alice", "badge": "dyeTest", "detected_at": "2026-01-01"},
                {"login": "alice", "badge": "firstFlush", "detected_at": "2026-01-01"},
                {"login": "gone", "badge": "ripple", "detected_at": "2026-01-01"}]
        text = contributors_md(rows, vocab(), config().badges_url, optout={"gone"})
        self.assertIn("alice", text)
        self.assertNotIn("gone", text)
        self.assertIn('BADGES.md#dye-test" title="Dye Test">🧪</a>', text)
        self.assertLess(text.index("💧"), text.index("🧪"))

    def test_pr_body_groups_by_category_and_flags_old_rows(self):
        rows = [{"login": "alice", "badge": "dyeTest", "evidence": "u", "rule": "dyeTest",
                 "detected_at": "2026-08-01"}]
        text = pr_body(rows, vocab(), TODAY)
        self.assertIn("### Verification & testing", text)
        self.assertIn("⚠️", text)
        self.assertIn("/reject @login badgeKey", text)


class Accounts(unittest.TestCase):
    def test_graphql_bot_accounts_get_the_bot_suffix(self):
        from recognition.github import _login
        self.assertEqual(_login({"login": "giscus", "__typename": "Bot"}), "giscus[bot]")
        self.assertEqual(_login({"login": "alice", "__typename": "User"}), "alice")
        self.assertEqual(_login(None), "ghost")

    def test_aliases_map_old_accounts_and_ai_assistants_are_ignored(self):
        cfg = config()
        self.assertEqual(cfg.canonical("WiesnerFriedman"), "corinne-wf-home")
        self.assertEqual(cfg.canonical("alice"), "alice")
        self.assertIn("claude", cfg.ignored_logins)


class Notifications(unittest.TestCase):
    def test_groups_by_item_and_skips_non_items(self):
        rows = [
            {"login": "alice", "badge": "firstFlush", "evidence": f"https://github.com/{ENGINE}/pull/3"},
            {"login": "alice", "badge": "cipp", "evidence": f"https://github.com/{ENGINE}/pull/3"},
            {"login": "bob", "badge": "fieldGuide", "evidence": f"https://github.com/{LAB}/milestone/4"},
            {"login": "carol", "badge": "upstreamCredit", "evidence": "https://github.com/else/where"},
        ]
        plans = notify.plan(rows, vocab(), config().badges_url, {ENGINE, LAB})
        self.assertEqual(list(plans), [f"https://github.com/{ENGINE}/pull/3"])
        body = plans[f"https://github.com/{ENGINE}/pull/3"][3]
        self.assertIn("First Flush", body)
        self.assertIn("CIPP", body)
        self.assertIn("<!-- hydrocouple-recognition:alice:cipp -->", body)


if __name__ == "__main__":
    unittest.main()
