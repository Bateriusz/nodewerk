"""D4.2 synthetic custody and exact word discriminators, not native evidence."""
from hashlib import sha256
from pathlib import Path
from struct import pack
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13 import d4_stage_receipt as d4


_AUTH = d4.SyntheticFixture.D4_STOCK_DONOR
_FIRST = bytes.fromhex("0200000001000000")


def _digest(label):
    return sha256(("synthetic-d4/" + label).encode("ascii")).hexdigest()


def _seed(post_word=0xbf6e8fb0, first_words=_FIRST):
    """Build the trusted test-double before any submitted capture exists."""
    artifact = d4.Artifact(
        "ca5a195b440340d4f51a3aa3f96e9880b7eb834f", "70892fc6d90ce15baa4ed97fdaa1c42780816b55",
        _digest("plan"), "d4-stage-diagnostic.v1", "5e82f506aab539543f43ff720f2012708fedbf8991e46d3c41e2492ac2c1f743",
        _digest("diagnostic PE"), _digest("sealed NWP"))
    stock_clock, donor_clock = d4.Clock(0, 1999, 2199, 2199), d4.Clock(1, 2000, 200, 200)
    prepare = d4.Stage("FilmPrepare", 5, _digest("exact Prepare"), 2, 17, 3, 7, 10, 11, 13, 7, 416, 40, 0, 8)
    refit = d4.Stage("FilmRefit", 6, _digest("exact Refit"), 2, 17, 3, 7, 16, 17, 19, 7, 416, 40, 8, 8)
    plan = d4.ExpectedStagePlan(artifact, stock_clock, donor_clock, (prepare, refit))
    stock = d4.Submission(stock_clock, 50, 51, 52, 1, 53, 54, 80, 55, 56, 1)
    donor = d4.Submission(donor_clock, 50, 51, 52, 1, 53, 54, 81, 57, 58, 3)
    stock_retired = d4.Retirement(55, 56, 53, 54, 80, 80, True, True, 2)
    donor_retired = d4.Retirement(57, 58, 53, 54, 81, 81, True, True, 4)
    mapped = d4.Mapping(57, 53, 54, 81, 40, 59, 2, 16, 5)
    second_words = pack("<II", post_word, 0x7fc00000)
    copies = tuple(d4.CopyFact(stage, donor_clock, 57, 58, 53, 52, 1, 59, 2, sha256(known).hexdigest())
                   for stage, known in zip((prepare, refit), (first_words, second_words), strict=True))
    facts = d4.StageFacts(artifact, stock, stock_retired, donor, copies, donor_retired, mapped,
                         d4.PrepareWords(200, 200))
    return plan, d4.TrustedObservation(facts)


def _fixture(post_word=0xbf6e8fb0, first_words=_FIRST):
    plan, trusted = _seed(post_word, first_words)
    raw = first_words + pack("<II", post_word, 0x7fc00000)
    return plan, trusted, d4.SubmittedCapture(trusted.facts._replace(), raw)


class TestD4StageReceipt(unittest.TestCase):
    def assert_check(self, want, plan, trusted, capture, activation=_AUTH):
        self.assertIs(d4.check_stage_receipt(activation, plan, trusted, capture), want)

    def test_exact_f32_inclusive_and_exclusive_edges(self):
        for word, result in (
            (0xbf6e8fb0, d4.Result.SYNTHETIC_WORDS_MATCH),
            (0xbf6e8fb1, d4.Result.SYNTHETIC_WORDS_MATCH),
            (0xbf6e8faf, d4.Result.WORD_MISMATCH),
            (0x80000000, d4.Result.WORD_MISMATCH),
            (0x7fc00000, d4.Result.WORD_MISMATCH),
            (0xff800000, d4.Result.WORD_MISMATCH),
        ):
            with self.subTest(word=hex(word)):
                self.assert_check(result, *_fixture(post_word=word))

    def test_first_slice_word_order_is_exact(self):
        self.assert_check(d4.Result.WORD_MISMATCH, *_fixture(first_words=pack("<II", 1, 2)))

    def test_untrusted_or_runtime_input_cannot_self_authorize(self):
        plan, trusted, capture = _fixture()
        self.assert_check(d4.Result.REFUSED_AUTHORITY, plan, trusted, capture, activation="offline-d4-stock-donor")

        class SelfAttested(d4.SubmittedCapture):
            native_pass = True

        self.assert_check(d4.Result.INVALID_CAPTURE, plan, trusted, SelfAttested(*capture))
        self.assert_check(d4.Result.INVALID_OBSERVATION, plan, capture, capture)

    def test_observed_artifact_is_not_a_submitted_label(self):
        plan, trusted, capture = _fixture()
        for field in ("pe_sha256", "nwp_sha256", "plan_sha256", "fixture_sha256"):
            with self.subTest(field=field):
                facts = trusted.facts._replace(artifact=trusted.facts.artifact._replace(**{field: _digest(field)}))
                self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(facts), capture)
        changed = trusted.facts.artifact._replace(role="ordinary")
        self.assert_check(d4.Result.INVALID_OBSERVATION, plan,
                          d4.TrustedObservation(trusted.facts._replace(artifact=changed)), capture)

    def test_observed_stage_or_copy_change_refuses_unchanged_good_capture(self):
        plan, trusted, capture = _fixture()
        prep, refit = trusted.facts.copies
        for changes in (dict(program_sha256=_digest("wrong Prepare")), dict(dispatch_position=9),
                        dict(barrier_position=12), dict(scene_srv=16), dict(prepared_uav=8),
                        dict(source_offset=420), dict(destination_offset=8), dict(length=4), dict(slot=6)):
            with self.subTest(changes=changes):
                changed = prep._replace(stage=prep.stage._replace(**changes))
                facts = trusted.facts._replace(copies=(changed, refit))
                self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(facts), capture)
        for changes in (dict(source_generation=2), dict(destination_generation=3), dict(command_list=56),
                        dict(submission=55), dict(queue=52), dict(clock=prep.clock._replace(action_tick=2199))):
            with self.subTest(changes=changes):
                facts = trusted.facts._replace(copies=(prep._replace(**changes), refit))
                self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(facts), capture)
        for broken in ((refit, prep), (prep, prep), (prep,)):
            facts = trusted.facts._replace(copies=broken)
            self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(facts), capture)

    def test_changed_session_prepare_words_or_fence_refuse_good_capture(self):
        plan, trusted, capture = _fixture()
        f = trusted.facts
        for changes in (dict(player=61), dict(session=62), dict(generation=2), dict(allocation=63)):
            with self.subTest(changes=changes):
                x = f._replace(donor=f.donor._replace(**changes))
                self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(x), capture)
        for changes in (dict(fence=64), dict(queue=65), dict(completed=80), dict(on_time=False),
                        dict(success=False), dict(host_order=5)):
            with self.subTest(changes=changes):
                x = f._replace(donor_retired=f.donor_retired._replace(**changes))
                self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(x), capture)
        for x in (f._replace(prepare_words=d4.PrepareWords(2199, 2199)),
                  f._replace(stock_retired=f.stock_retired._replace(host_order=3)),
                  f._replace(mapped=f.mapped._replace(fence=66)),
                  f._replace(mapped=f.mapped._replace(allocation=f.donor.allocation))):
            self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(x), capture)

    def test_each_observed_digest_is_independent_and_each_submitted_slice_is_bound(self):
        plan, trusted, capture = _fixture()
        for index in range(2):
            with self.subTest(index=index):
                copies = list(trusted.facts.copies)
                copies[index] = copies[index]._replace(words_sha256=_digest("bad observer digest"))
                observed = d4.TrustedObservation(trusted.facts._replace(copies=tuple(copies)))
                self.assert_check(d4.Result.INVALID_CAPTURE, plan, observed, capture)
                # Matching claimed facts cannot make substituted observer digest match original bytes.
                self.assert_check(d4.Result.INVALID_CAPTURE, plan, observed, capture._replace(claims=observed.facts))
                byte = 8 * index
                raw = capture.raw[:byte] + bytes((capture.raw[byte] ^ 1,)) + capture.raw[byte + 1:]
                self.assert_check(d4.Result.INVALID_CAPTURE, plan, trusted, capture._replace(raw=raw))

    def test_claimed_facts_must_match_and_types_are_closed(self):
        plan, trusted, capture = _fixture()
        f = capture.claims
        self.assert_check(d4.Result.INVALID_CAPTURE, plan, trusted,
                          capture._replace(claims=f._replace(mapped=f.mapped._replace(length=15))))
        for bad in (capture.raw[:-1], capture.raw + b"x", bytearray(capture.raw)):
            self.assert_check(d4.Result.INVALID_CAPTURE, plan, trusted, capture._replace(raw=bad))

        class Trap(str):
            def __eq__(self, _other):
                raise AssertionError("untrusted equality was invoked")

        bad_artifact = f.artifact._replace(pe_sha256=Trap(f.artifact.pe_sha256))
        self.assert_check(d4.Result.INVALID_CAPTURE, plan, trusted,
                          capture._replace(claims=f._replace(artifact=bad_artifact)))
        x = f._replace(donor=f.donor._replace(generation=True))
        self.assert_check(d4.Result.INVALID_OBSERVATION, plan, d4.TrustedObservation(x), capture)

    def test_expected_plan_is_fixture_pinned_and_nonoverlapping(self):
        plan, trusted, capture = _fixture()
        prep, refit = plan.stages
        for stages in ((prep, refit._replace(destination_offset=0)), (prep, refit._replace(destination=7)),
                       (prep._replace(slot=6), refit), (prep, refit._replace(dispatch_position=13, barrier_position=14))):
            self.assert_check(d4.Result.INVALID_PLAN, plan._replace(stages=stages), trusted, capture)
        self.assert_check(d4.Result.INVALID_PLAN, plan._replace(artifact=plan.artifact._replace(source="a" * 40)),
                          trusted, capture)
