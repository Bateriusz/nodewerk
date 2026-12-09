"""Synthetic E2 controls; no real handoff, capture or runner evidence."""
from hashlib import sha256
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from nw13 import hotel_corridor_custody as e2
from nw13 import hotel_corridor_transfer as e1


def h(label):
    return sha256(("synthetic-e2/" + label).encode("ascii")).hexdigest()


class NeverInspect:
    def __bool__(self):
        raise AssertionError("untrusted object inspected")

    def __eq__(self, _other):
        raise AssertionError("untrusted equality invoked")


def fixture(*, mismatch=False, claimed_tree=None):
    a, b = h("base")[:40], h("head")[:40]
    env = e1.Envelope(11, 12, b, a, h("merge")[:40], (a, b), claimed_tree or h("tree")[:40],
                      e1.SOURCE_BLOBS, e1.MATRIX_SHA256, h("selected-plan"), 21, 1, 23, 24, h("archive"))
    selected = e2.Selection(env, 41, h("inventory-seal"))
    producer = e2.Producer(11, 41, 23, 21, 1, env.tested_merge, h("tree")[:40], "completed", "success")
    marker = e2.Marker(23, 21, 1, "hotel-corridor-dxr-handoff.v1", env.ci_plan_sha256, 24,
                       selected.seal, "success")
    artifact = e2.Artifact(11, 21, 24, False, env.artifact_sha256, env.artifact_sha256)
    root = e2.ReturnRoot(e2.handoff_digest(selected), h("return-session"), h("device"))
    session = e2.return_digest(root)
    pixels = struct.pack("<ffff", 0.125, 0.25, 0.375, 1.0) * (48 * 27)
    # The first float advances one representable binary32 value on the B arm.
    diff = struct.pack("<I", 0x3E000001) + pixels[4:]
    catalog, anchors, snapshots, reads = {}, {}, {}, []
    for part, role, keys in ((91, "original-first", e1.PLAN[:2]), (92, "remaining", e1.PLAN[2:])):
        new, launches, frames = [], [], []
        for key in keys:
            if key.slot not in catalog:
                output = "original/dxr-a" if key.slot == "original/dxr-b" else key.slot
                build = e1.Build(key.slot, h("origin/" + key.slot), *(h(output + "/" + field) for field
                                 in ("pe", "nwp", "manifest", "program")), h("complete-song"))
                catalog[key.slot] = build
                new.append(build)
            raw = diff if mismatch and key.ordinal == 1 else pixels
            idx = str(key.ordinal)
            launches.append(e1.Launch(key, catalog[key.slot].origin_sha256, key.ordinal + 101,
                                      h("child/" + idx), h("command/" + idx), sha256(raw).hexdigest()))
            frames.append(raw)
        expected = e1.Expected(tuple(new), tuple(launches))
        receipt = e2.Receipt(root.handoff, session, role, part, expected)
        snapshots[part] = e2.Snapshot(env, receipt, e1.Submitted(expected.builds, expected.launches, tuple(frames)))
        anchors[root.handoff, session, role] = (part, e2.receipt_digest(receipt))

    def resolve(handle):
        reads.append(handle)
        return snapshots.get(handle)

    return e2.Trusted(selected, (producer,), marker, artifact, root, anchors, resolve), snapshots, reads


class TestHotelCorridorCustody(unittest.TestCase):
    def assert_status(self, trusted, status, handles=e2.Handles(91, 92)):
        result = e2.admit_from_custody(trusted, handles)
        self.assertIs(result.status, status)
        return result

    def test_authentic_negative_never_touches_tail_handle_or_storage(self):
        trusted, snapshots, reads = fixture(mismatch=True)

        def poison_tail(handle):
            if handle != 91:
                raise AssertionError("tail storage resolved")
            return trusted.read_part(handle)

        result = self.assert_status(trusted._replace(read_part=poison_tail), e1.Status.FIRST_AB_MISMATCH,
                                    e2.Handles(91, NeverInspect()))
        self.assertEqual(reads, [91])
        self.assertEqual(result.first_raw_sha256, tuple(sha256(raw).hexdigest() for raw in snapshots[91].submitted.frames))

    def test_producer_gate_precedes_frame_attribution(self):
        trusted, _snapshots, reads = fixture(mismatch=True)
        job = trusted.producers[0]
        for rows, outcome in (
            ((job._replace(state="in_progress", conclusion=None),), e1.Status.INCOMPLETE_FIRST),
            ((job._replace(conclusion="failure"),), e1.Status.INVALID_FIRST),
            ((job._replace(conclusion="cancelled"),), e1.Status.INVALID_FIRST),
            ((job._replace(conclusion=True),), e1.Status.INVALID_FIRST),
            ((job._replace(workflow=42),), e1.Status.INVALID_FIRST),
            ((job._replace(job=29),), e1.Status.INVALID_FIRST),
            ((job._replace(attempt=2),), e1.Status.INVALID_FIRST),
            ((job, job), e1.Status.INVALID_FIRST),
            ((), e1.Status.INCOMPLETE_FIRST),
        ):
            with self.subTest(rows=rows):
                self.assert_status(trusted._replace(producers=rows), outcome)
        self.assertEqual(reads, [])
        self.assert_status(trusted, e1.Status.FIRST_AB_MISMATCH)

    def test_actual_producer_tree_is_joined_before_frame_lookup(self):
        trusted, _snapshots, reads = fixture(mismatch=True, claimed_tree=h("wrong-tree")[:40])
        self.assertNotEqual(trusted.selection.envelope.tested_tree, trusted.producers[0].tested_tree)
        self.assert_status(trusted, e1.Status.INVALID_FIRST)
        self.assertEqual(reads, [])

    def test_marker_artifact_and_plan_join_independently(self):
        trusted, _snapshots, reads = fixture(mismatch=True)
        marker, artifact = trusted.marker, trusted.artifact
        for changes, outcome in (
            (dict(marker=None), e1.Status.INCOMPLETE_FIRST),
            (dict(marker=None, artifact=artifact._replace(expired=True)), e1.Status.INVALID_FIRST),
            (dict(marker=marker._replace(plan=h("foreign-plan"))), e1.Status.INVALID_FIRST),
            (dict(marker=marker._replace(plan=e1.MATRIX_SHA256)), e1.Status.INVALID_FIRST),
            (dict(marker=marker._replace(seal=h("foreign-seal"))), e1.Status.INVALID_FIRST),
            (dict(marker=marker._replace(conclusion="failure")), e1.Status.INVALID_FIRST),
            (dict(marker=marker._replace(attempt=2)), e1.Status.INVALID_FIRST),
            (dict(artifact=artifact._replace(artifact=25)), e1.Status.INVALID_FIRST),
            (dict(artifact=artifact._replace(observed_archive_sha256=h("rehash"))), e1.Status.INVALID_FIRST),
            (dict(artifact=artifact._replace(archive_sha256=h("foreign-archive"))), e1.Status.INVALID_FIRST),
        ):
            with self.subTest(changes=changes):
                self.assert_status(trusted._replace(**changes), outcome)
        self.assertEqual(reads, [])

    def test_equal_pair_opens_only_independently_bound_tail(self):
        trusted, snapshots, reads = fixture()
        self.assert_status(trusted, e1.Status.INCOMPLETE_TAIL, e2.Handles(91))
        self.assertEqual(reads, [91])
        reads.clear()
        self.assert_status(trusted, e1.Status.INVALID_TAIL, e2.Handles(91, 91))
        self.assertEqual(reads, [91])
        reads.clear()
        self.assert_status(trusted, e1.Status.INPUTS_ADMITTED)
        self.assertEqual(reads, [91, 92])
        self.assertEqual(sum(len(raw) for sn in snapshots.values() for raw in sn.submitted.frames), 912384)

    def test_tail_cannot_reuse_original_part_id_with_a_new_snapshot(self):
        for mismatch, outcome in ((False, e1.Status.INVALID_TAIL), (True, e1.Status.FIRST_AB_MISMATCH)):
            with self.subTest(mismatch=mismatch):
                trusted, snapshots, reads = fixture(mismatch=mismatch)
                first, tail = snapshots[91], snapshots[92]
                duplicate = tail._replace(receipt=tail.receipt._replace(part=first.receipt.part))
                digest = e2.receipt_digest(duplicate.receipt)
                self.assertNotEqual(digest, e2.receipt_digest(first.receipt))
                key = (duplicate.receipt.handoff, duplicate.receipt.session, duplicate.receipt.role)
                role_lookups = []

                class TrackedAnchors(dict):
                    def get(self, selector, default=None):
                        role_lookups.append(selector[-1])
                        return super().get(selector, default)

                anchors = TrackedAnchors(trusted.anchors)
                anchors[key] = (duplicate.receipt.part, digest)
                successive = iter((first, duplicate))

                def faulty_reader(handle):
                    reads.append(handle)
                    return next(successive)

                result = self.assert_status(trusted._replace(anchors=anchors, read_part=faulty_reader),
                                            outcome, e2.Handles(91, 91))
                self.assertEqual(reads, [91])
                self.assertEqual(role_lookups, ["original-first"] if mismatch else ["original-first", "remaining"])
                self.assertEqual(result.first_raw_sha256,
                                 tuple(sha256(raw).hexdigest() for raw in first.submitted.frames))

    def test_arrival_after_first_snapshot_cannot_replace_it(self):
        trusted, snapshots, reads = fixture()
        resolve = trusted.read_part

        def replace_on_tail(handle):
            if handle == 92:
                snapshots[91] = None
            return resolve(handle)

        self.assert_status(trusted._replace(read_part=replace_on_tail), e1.Status.INPUTS_ADMITTED)
        self.assertEqual(reads, [91, 92])

    def test_missing_role_anchor_cannot_resolve_foreign_part(self):
        trusted, _snapshots, reads = fixture(mismatch=True)
        only_tail = {key: value for key, value in trusted.anchors.items() if key[-1] == "remaining"}
        for handle in (91, 92):
            self.assert_status(trusted._replace(anchors=only_tail), e1.Status.INCOMPLETE_FIRST,
                               e2.Handles(handle))
        self.assertEqual(reads, [])

        trusted, _snapshots, reads = fixture()
        only_first = {key: value for key, value in trusted.anchors.items() if key[-1] == "original-first"}
        self.assert_status(trusted._replace(anchors=only_first), e1.Status.INCOMPLETE_TAIL,
                           e2.Handles(91, 91))
        self.assertEqual(reads, [91])

    def test_provider_failures_are_typed_in_each_phase(self):
        for part, error, outcome, expected_reads in (
            (91, FileNotFoundError, e1.Status.INCOMPLETE_FIRST, [91]),
            (91, e2.MalformedPart, e1.Status.INVALID_FIRST, [91]),
            (92, OSError, e1.Status.INCOMPLETE_TAIL, [91, 92]),
            (92, e2.MalformedPart, e1.Status.INVALID_TAIL, [91, 92]),
        ):
            with self.subTest(part=part, error=error):
                trusted, snapshots, reads = fixture()

                def resolve(handle):
                    reads.append(handle)
                    if handle == part:
                        raise error("controlled provider result")
                    return snapshots.get(handle)

                result = self.assert_status(trusted._replace(read_part=resolve), outcome)
                self.assertEqual(reads, expected_reads)
                expected_hashes = (tuple(sha256(raw).hexdigest() for raw in snapshots[91].submitted.frames)
                                   if part == 92 else None)
                self.assertEqual(result.first_raw_sha256, expected_hashes)

    def test_foreign_return_device_part_and_rehash_do_not_authenticate(self):
        trusted, snapshots, reads = fixture(mismatch=True)
        self.assert_status(trusted._replace(returned=trusted.returned._replace(device=h("foreign-device"))),
                           e1.Status.INCOMPLETE_FIRST)
        self.assertEqual(reads, [])
        original = snapshots[91]
        snapshots[91] = original._replace(receipt=original.receipt._replace(session=h("foreign-return")))
        self.assert_status(trusted, e1.Status.INVALID_FIRST)
        snapshots[91] = original._replace(receipt=original.receipt._replace(role="remaining"))
        self.assert_status(trusted, e1.Status.INVALID_FIRST)
        forged = original.submitted.frames[0]
        u = original.receipt.expected
        new_launches = (u.launches[0], u.launches[1]._replace(raw_sha256=sha256(forged).hexdigest()))
        snapshots[91] = original._replace(
            receipt=original.receipt._replace(expected=u._replace(launches=new_launches)),
            submitted=original.submitted._replace(launches=new_launches, frames=(forged, forged)))
        self.assert_status(trusted, e1.Status.INVALID_FIRST)

    def test_oversize_or_noncanonical_on_anchored_parts(self):
        trusted, snapshots, reads = fixture()
        first, tail = snapshots[91], snapshots[92]
        raw = first.submitted.frames[0]
        snapshots[91] = first._replace(submitted=first.submitted._replace(frames=(raw + b"x", raw)))
        self.assert_status(trusted, e1.Status.INVALID_FIRST)
        self.assertEqual(reads, [91])
        reads.clear()
        snapshots[91] = first
        snapshots[92] = tail._replace(submitted=tail.submitted._replace(frames=(NeverInspect(),) * 42))
        self.assert_status(trusted, e1.Status.INVALID_TAIL)
        self.assertEqual(reads, [91, 92])
        snapshots[92] = tail._replace(receipt=tail.receipt._replace(part=93))
        self.assert_status(trusted, e1.Status.INVALID_TAIL)

    def test_structural_first_failure_beats_missing_frame_shape(self):
        trusted, snapshots, _reads = fixture()
        first = snapshots[91]
        origin = first.receipt.expected
        duplicate = origin.launches[1]._replace(child_id=origin.launches[0].child_id)
        calls = (origin.launches[0], duplicate)
        snapshots[91] = first._replace(receipt=first.receipt._replace(expected=origin._replace(launches=calls)),
                                       submitted=first.submitted._replace(launches=calls, frames=None))
        self.assert_status(trusted, e1.Status.INVALID_FIRST)

    def test_malformed_available_anchor_beats_absent_handle(self):
        trusted, _snapshots, reads = fixture()
        anchors = {key: None if key[-1] == "original-first" else value
                   for key, value in trusted.anchors.items()}
        self.assert_status(trusted._replace(anchors=anchors), e1.Status.INVALID_FIRST, e2.Handles(None))
        self.assertEqual(reads, [])

    def test_invalid_first_handle_is_inert_even_if_producer_is_missing(self):
        trusted, _snapshots, reads = fixture()
        self.assert_status(trusted._replace(producers=None), e1.Status.INVALID_FIRST, e2.Handles(NeverInspect()))
        self.assertEqual(reads, [])

    def test_canonical_domain_and_role_hashes(self):
        trusted, snapshots, _reads = fixture()
        first = snapshots[91].receipt
        self.assertEqual(first.handoff, e2.handoff_digest(trusted.selection))
        self.assertEqual(first.session, e2.return_digest(trusted.returned))
        self.assertNotEqual(e2.receipt_digest(first), e2.receipt_digest(first._replace(role="remaining")))
        self.assertNotEqual(e2.receipt_digest(first), e2.receipt_digest(first._replace(part=92)))
        self.assertNotEqual(e2.handoff_digest(trusted.selection),
                            e2.handoff_digest(trusted.selection._replace(seal=h("other-seal"))))
