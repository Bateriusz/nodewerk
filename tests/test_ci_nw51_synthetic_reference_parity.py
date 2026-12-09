"""Synthetic-only tests through the dormant comparator's wire entry point."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import nw51_synthetic_reference_parity as parity  # noqa: E402


ROLES = (
    "cl", "clang-cl", "link", "lld-link", "llvm-ar", "llvm-lib", "mt", "rc",
    "sdk-shared-header", "sdk-ucrt-dev-library", "sdk-ucrt-header",
    "sdk-ucrt-release-library", "sdk-um-header", "sdk-um-library", "vc-crt-dev-library",
    "vc-crt-release-library", "vc-stl-dev-library", "vc-stl-header",
    "vc-stl-release-library", "vc-vcruntime-dev-library",
)
# Seeded out of band from the candidates. Never recompute this during a match.
REFERENCE_SHA = "75e3f23ff960eaab37dbf923f679795ca0e82a1ce532155fb1dbf37d44070e0a"
ABSENT_REFERENCE_SHA = "5b1f8af3d281ee056d75375bb2e4af3003ac5d8dcb9e8f25e5551a3067dc86bb"


def wire(value):
    return (json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True) + "\n").encode()


def fixtures_context():
    return {
        "repository": "synthetic/nw51-unit", "repository_id": 273, "merge": "1" * 40,
        "head": "2" * 40, "tree": "3" * 40, "run": 405, "attempt": 2,
        "workflow": "synthetic/nw51-reference-parity", "role": "synthetic-reference-comparison",
        "host_arch": "x64", "target_arch": "x64", "image_id": "fixture-stock-image.1",
        "owner_enrollment_sha256": "4" * 64,
    }


def fixtures_owners():
    tags = (("llvm", "independent-stock-allowlist"), ("sdk", "registered-windows-kit"),
            ("vs", "registered-vs-instance"))
    return [{"owner": tag, "owner_type": kind, "owner_id": "stock-" + tag,
             "root": "S:/Synthetic/" + tag.upper(), "volume_guid": "a" * 32,
             "volume_serial": "b" * 16, "root_file_id": format(index + 1, "032x")}
            for index, (tag, kind) in enumerate(tags)]


def metadata(role, kind, absent):
    row = dict(state="NOT_APPLICABLE", file=None, product=None, fixed_file=None, fixed_product=None)
    if kind != "PE":
        return row
    if role in absent:
        return row | {"state": "ABSENT"}
    if role in ("rc", "mt"):
        return row | dict(state="LITERAL_AND_FIXED", file="10.0.26100.9457 (WinBuild.160101.0800)",
                          product="10.0.26100.9457", fixed_file=[10, 0, 26100, 9457],
                          fixed_product=[10, 0, 26100, 9457])
    if role in ("lld-link", "llvm-ar", "llvm-lib"):
        return row | dict(state="LITERAL_WITH_NO_FIXED", file="0", product="0")
    # Selected fixture for absent individual FileVersion, not a whole-resource exception.
    if role == "link":
        return row | dict(state="LITERAL_AND_FIXED", product="14.44.35230.0",
                          fixed_file=[14, 44, 35230, 0], fixed_product=[14, 44, 35230, 0])
    version = "19.44.35230" if role == "cl" else "20.1.8"
    return row | dict(state="LITERAL_WITH_NO_FIXED", file=version)


def expected_fixture(absent=()):
    return {
        "schema": 1, "kind": "nw51-synthetic-expected", "context": fixtures_context(),
        "owners": fixtures_owners(), "reference_sha256": ABSENT_REFERENCE_SHA if absent else REFERENCE_SHA,
        "absence_fixture": ({"format": "synthetic-pe-version-absent-v1", "roles": list(absent)}
                            if absent else None),
    }


def frame(kind, absent=()):
    # Rebuild separate role records and owner rows for each input; nothing is
    # read from a host, fixture executable, reference archive or result file.
    owners = fixtures_owners()
    roots = {item["owner"]: item["root"] for item in owners}
    rows = []
    for index, role in enumerate(ROLES):
        tag, rel, category, label = parity._ROLES[role]
        token = "identical-llvm-payload" if role in ("llvm-ar", "llvm-lib") else role
        row = dict(role=role, owner=tag, owner_id="stock-" + tag, relative_path=rel, kind=category,
                   machine="x64" if category == "PE" else None,
                   size=43_370_172 if role == "sdk-ucrt-release-library" else 812 + len(token),
                   sha256=sha256(token.encode()).hexdigest(), metadata=metadata(role, category, absent))
        if kind == "reference":
            row.update(
                manifest_semantic_version=label,
                selector=dict(asset_id="asset-" + tag, asset_sha256=sha256(tag.encode()).hexdigest(),
                              signer_policy_id="signer-" + tag, family=parity._OWNERS[tag][1],
                              component="component-" + tag, member_selector="member-" + role,
                              member_original_path=rel),
            )
        elif kind == "observed":
            row.update(final_path=roots[tag] + "/" + rel, file_id=f"{index + 100:032x}")
        else:
            raise AssertionError("not a synthetic frame")
        rows.append(row)
    return dict(schema=1, kind="nw51-synthetic-" + kind, context=fixtures_context(),
                owners=owners, members=rows)


def member(doc, role):
    return next(row for row in doc["members"] if row["role"] == role)


class TestParity(unittest.TestCase):
    def setUp(self):
        self.expected = expected_fixture()
        self.reference = frame("reference")
        self.observed = frame("observed")

    def compare(self):
        return parity.compare_synthetic_reference(wire(self.expected), wire(self.reference), wire(self.observed))

    def test_exact_parity_across_complete_twenty_roles_has_only_synthetic_result(self):
        self.assertEqual(len(ROLES), 20)
        self.assertEqual(tuple(sorted(parity._ROLES)), ROLES)
        self.assertEqual(sha256(wire(self.reference)).hexdigest(), REFERENCE_SHA)
        self.assertEqual(self.compare(), "SYNTHETIC_REFERENCE_PARITY")
        self.assertEqual(member(self.observed, "sdk-ucrt-release-library")["size"], 43_370_172)
        self.assertTrue(member(self.observed, "sdk-um-library")["relative_path"].endswith("/kernel32.Lib"))
        self.assertEqual(member(self.reference, "lld-link")["manifest_semantic_version"], "20.1.8")
        self.assertEqual(member(self.observed, "lld-link")["metadata"]["file"], "0")
        self.assertEqual(member(self.observed, "llvm-ar")["sha256"], member(self.observed, "llvm-lib")["sha256"])

    def test_external_context_is_never_derived_from_candidate_equality(self):
        for name, value in (("repository", "synthetic/other"), ("repository_id", 701),
                            ("merge", "8" * 40), ("head", "8" * 40), ("tree", "8" * 40),
                            ("run", 490), ("attempt", 3), ("image_id", "fixture-other"),
                            ("owner_enrollment_sha256", "9" * 64)):
            with self.subTest(field=name):
                want = deepcopy(self.expected)
                want["context"][name] = value
                with self.assertRaises(parity.Refused):
                    parity.compare_synthetic_reference(wire(want), wire(self.reference), wire(self.observed))
                seen = deepcopy(self.observed)
                seen["context"][name] = value
                with self.assertRaises(parity.Refused):
                    parity.compare_synthetic_reference(wire(self.expected), wire(self.reference), wire(seen))
                ref = deepcopy(self.reference)
                ref["context"][name] = value
                with self.assertRaises(parity.Refused):
                    parity.compare_synthetic_reference(wire(self.expected), wire(ref), wire(seen))
                # Test context binding independently of the original digest guard.
                want = deepcopy(self.expected)
                want["reference_sha256"] = sha256(wire(ref)).hexdigest()
                with self.assertRaisesRegex(parity.Refused, "context"):
                    parity.compare_synthetic_reference(wire(want), wire(ref), wire(seen))

    def test_independent_digest_and_exact_package_member_selectors(self):
        want = deepcopy(self.expected)
        del want["reference_sha256"]
        with self.assertRaises(parity.Refused):
            parity.compare_synthetic_reference(wire(want), wire(self.reference), wire(self.observed))
        for field in ("asset_id", "asset_sha256", "signer_policy_id", "family", "component",
                      "member_selector", "member_original_path"):
            with self.subTest(field=field):
                ref = deepcopy(self.reference)
                member(ref, "llvm-lib")["selector"][field] = "9" * 64 if field.endswith("sha256") else "foreign"
                with self.assertRaises(parity.Refused):
                    parity.compare_synthetic_reference(wire(self.expected), wire(ref), wire(self.observed))
        ref = deepcopy(self.reference)
        # Fully shape-valid shared replacement under unchanged independent anchor.
        for item in ref["members"]:
            item["selector"]["signer_policy_id"] = "replacement-signer"
        with self.assertRaisesRegex(parity.Refused, "independent synthetic digest"):
            parity.compare_synthetic_reference(wire(self.expected), wire(ref), wire(self.observed))
        want = deepcopy(self.expected)
        want["reference_sha256"] = "e" * 64
        with self.assertRaises(parity.Refused):
            parity.compare_synthetic_reference(wire(want), wire(self.reference), wire(self.observed))
        ref, seen = deepcopy(self.reference), deepcopy(self.observed)
        replacement = sha256(b"same proposed but unseeded byte identity").hexdigest()
        member(ref, "cl")["sha256"] = replacement
        member(seen, "cl")["sha256"] = replacement
        with self.assertRaisesRegex(parity.Refused, "independent synthetic digest"):
            parity.compare_synthetic_reference(wire(self.expected), wire(ref), wire(seen))
        seen = deepcopy(self.observed)
        seen["reference_sha256"] = REFERENCE_SHA
        with self.assertRaises(parity.Refused):
            parity.compare_synthetic_reference(wire(self.expected), wire(self.reference), wire(seen))

    def test_same_original_member_cannot_be_renamed_to_another_asset_id(self):
        ref = deepcopy(self.reference)
        llvm_ar = member(ref, "llvm-ar")["selector"]
        llvm_lib = member(ref, "llvm-lib")["selector"]
        self.assertEqual(llvm_ar["asset_sha256"], llvm_lib["asset_sha256"])
        llvm_lib.update(asset_id="renamed-same-asset", member_selector=llvm_ar["member_selector"])
        want = deepcopy(self.expected)
        want["reference_sha256"] = sha256(wire(ref)).hexdigest()
        with self.assertRaisesRegex(parity.Refused, "aliased original member selector"):
            parity.compare_synthetic_reference(wire(want), wire(ref), wire(self.observed))

    def test_same_asset_digest_cannot_carry_conflicting_canonical_labels(self):
        for field in ("asset_id", "signer_policy_id"):
            with self.subTest(field=field):
                ref = deepcopy(self.reference)
                member(ref, "llvm-lib")["selector"][field] = "conflicting-label"
                want = deepcopy(self.expected)
                want["reference_sha256"] = sha256(wire(ref)).hexdigest()
                with self.assertRaisesRegex(parity.Refused, "conflicting"):
                    parity.compare_synthetic_reference(wire(want), wire(ref), wire(self.observed))

    def test_bytes_and_path_may_not_move_to_another_role(self):
        original = self.observed
        changes = (
            lambda d: member(d, "rc").update(sha256=member(d, "mt")["sha256"]),
            lambda d: member(d, "rc").update(metadata=member(d, "mt")["metadata"],
                                              relative_path=member(d, "mt")["relative_path"]),
            lambda d: member(d, "llvm-lib").update(final_path=member(d, "llvm-ar")["final_path"]),
            lambda d: member(d, "llvm-lib").update(relative_path=member(d, "llvm-ar")["relative_path"]),
            lambda d: member(d, "llvm-lib").update(file_id=member(d, "llvm-ar")["file_id"]),
            lambda d: member(d, "cl").update(sha256=sha256(b"old cl same banner").hexdigest()),
            lambda d: member(d, "clang-cl").update(sha256=sha256(b"old LLVM same banner").hexdigest()),
            lambda d: member(d, "cl").update(final_path="S:/Synthetic/LLVM/" + member(d, "cl")["relative_path"]),
            lambda d: member(d, "sdk-um-library").update(relative_path=member(d, "sdk-um-library")["relative_path"].lower()),
            lambda d: member(d, "sdk-um-library").update(final_path=member(d, "sdk-um-library")["final_path"].replace("kernel32.Lib", "kernel32.lib")),
            lambda d: member(d, "cl").update(final_path=member(d, "cl")["final_path"].replace("/", "\\")),
            lambda d: member(d, "cl").update(final_path=member(d, "cl")["final_path"].replace("/", "\u2215", 1)),
            lambda d: member(d, "cl").update(final_path=member(d, "cl")["final_path"].replace("/VC/", "/VC/../VC/")),
            lambda d: member(d, "vc-crt-dev-library").update(kind="PE", machine="x64"),
            lambda d: member(d, "clang-cl").update(machine="arm64"),
            lambda d: member(d, "clang-cl").update(owner_id="stock-vs"),
            lambda d: d["owners"][0].update(owner_type="registered-vs-instance"),
            lambda d: d["owners"][0].update(volume_guid="f" * 32),
            lambda d: d["owners"][0].update(volume_serial="f" * 16),
            lambda d: d["owners"][0].update(root_file_id="f" * 32),
            lambda d: d["owners"][0].update(owner_id=d["owners"][1]["owner_id"]),
        )
        for index, change in enumerate(changes):
            with self.subTest(change=index):
                self.observed = deepcopy(original)
                change(self.observed)
                with self.assertRaises(parity.Refused):
                    self.compare()

    def test_literal_and_fixed_are_independent_and_unavailable_is_nonpositive(self):
        orig = self.observed
        for role, field, value in (
            ("rc", "fixed_file", [10, 0, 26100, 9458]),
            ("mt", "fixed_product", [10, 0, 26100, True]),
            ("mt", "fixed_product", [10, 0, 26100, 65_536]),
            ("mt", "fixed_product", None),
            ("clang-cl", "fixed_file", [20, 1, 8, 0]),
            ("rc", "file", "10.0.26100.9457"),
            ("rc", "file", "10.0.26100.9457 (winbuild.160101.0800)"),
            ("rc", "file", "10.0.26100.9457 (WinBuild.160101.0800) "),
            ("rc", "file", "10.0.26100.9457 (WinBuild.160101.0800)\0"),
            ("link", "file", "14.44.35230.0"),
            ("lld-link", "file", "20.1.8"),
            ("lld-link", "state", "MALFORMED"),
            ("mt", "state", "UNAVAILABLE"),
            ("cl", "state", "ABSENT"),
            ("sdk-um-library", "file", "10.0.26100.0"),
        ):
            with self.subTest(role=role, field=field, value=value):
                self.observed = deepcopy(orig)
                member(self.observed, role)["metadata"][field] = value
                with self.assertRaises(parity.Refused):
                    self.compare()

    def test_whole_metadata_absence_is_a_separately_seeded_synthetic_case(self):
        ref = frame("reference", ("cl",))
        seen = frame("observed", ("cl",))
        self.assertEqual(sha256(wire(ref)).hexdigest(), ABSENT_REFERENCE_SHA)
        want = expected_fixture(("cl",))
        self.assertEqual(parity.compare_synthetic_reference(wire(want), wire(ref), wire(seen)),
                         "SYNTHETIC_REFERENCE_PARITY")
        for changed in (expected_fixture(), want | {"absence_fixture": None},
                        want | {"absence_fixture": {"format": "unknown", "roles": ["cl"]}},
                        want | {"absence_fixture": {"format": "synthetic-pe-version-absent-v1",
                                                     "roles": ["sdk-um-header"]}}):
            with self.assertRaises(parity.Refused):
                parity.compare_synthetic_reference(wire(changed), wire(ref), wire(seen))
        member(seen, "cl")["metadata"]["state"] = "UNAVAILABLE"
        with self.assertRaises(parity.Refused):
            parity.compare_synthetic_reference(wire(want), wire(ref), wire(seen))

    def test_positive_size_bounds_kind_and_metadata_types(self):
        for role, cap in (("llvm-ar", 128), ("rc", 32), ("sdk-um-header", 4),
                          ("sdk-ucrt-release-library", 64)):
            with self.subTest(role=role):
                for size in (False, 0, -1, cap * 1024 * 1024 + 1):
                    self.observed = frame("observed")
                    member(self.observed, role)["size"] = size
                    with self.assertRaises(parity.Refused):
                        self.compare()
        self.observed = frame("observed")
        self.observed["context"]["run"] = True
        with self.assertRaises(parity.Refused):
            self.compare()

    def test_roster_wire_and_no_live_domain(self):
        base = wire(self.observed)
        for candidate in (
            base + b" ", bytearray(base), b"x" * (49 * 1024), base.replace(b'"schema":1', b'"schema":true'),
            base.replace(b'"schema":1', b'"schema":1,"schema":1'),
            base.replace(b'"schema":1', b'"schema":1.0'), base.replace(b'"schema":1', b'"schema":Infinity'),
            wire(self.observed | {"kind": "nw51-stock-observed"}),
            wire(self.observed | {"context": self.observed["context"] | {"workflow": ".github/workflows/ci.yml"}}),
            wire(self.observed | {"context": self.observed["context"] | {"repository": "Bateriusz/nodewerk"}}),
            wire(self.observed | {"context": self.observed["context"] | {"target_arch": "ARM64"}}),
            wire(self.observed | {"members": self.observed["members"][:-1]}),
            wire(self.observed | {"members": [self.observed["members"][1]] + self.observed["members"][1:]}),
            wire(self.observed | {"members": [self.observed["members"][0] | {"role": "unknown"}] + self.observed["members"][1:]}),
            wire(self.observed | {"owners": self.observed["owners"][::-1]}),
        ):
            with self.assertRaises(parity.Refused):
                parity.compare_synthetic_reference(wire(self.expected), wire(self.reference), candidate)
