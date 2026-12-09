"""Checks exact offline metadata only. No packages, Windows, or signature tools."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "ci"))
import nw51_offline_publisher_reference as reference  # noqa: E402
import nw51_synthetic_reference_parity as synthetic  # noqa: E402

RECEIPT = "tools/nw01/nw51-offline-publisher-reference.v1.json.txt"
# Separately reviewed byte anchor. No receipt field supplies this value.
EXPECTED_SHA256 = "0230fb5ad6546fac405fde759336b81360983db6cd0f2b5f6364fbdc944ede02"


def wire(value):
    return (json.dumps(value, sort_keys=True, indent=2, separators=(",", ": "), ensure_ascii=True) + "\n").encode()


def check(raw, anchor=EXPECTED_SHA256):
    return reference.check_offline_reference(raw, expected_sha256=anchor)


def altered_digest(value):
    # Targets structural policy, not an assertion that the wire reader
    # authenticates credentials or can distrust an authorized digest.
    raw = wire(value)
    return raw, sha256(raw).hexdigest()


class TestOfflineReference(unittest.TestCase):
    def setUp(self):
        self.raw = (ROOT / RECEIPT).read_bytes()
        self.doc = json.loads(self.raw)

    def test_exact_published_coordinates_and_immutable_summary(self):
        self.assertEqual(sha256(self.raw).hexdigest(), EXPECTED_SHA256)
        self.assertEqual(len(self.raw), 55_392)
        got = check(self.raw)
        self.assertEqual(got.status, "CHECKED_OFFLINE_REFERENCE")
        self.assertEqual(got.sha256, EXPECTED_SHA256)
        self.assertEqual(len(got.members), 20)
        counts = {owner: sum(row["owner"] == owner for row in self.doc["roles"].values())
                  for owner in ("vs", "sdk", "llvm")}
        self.assertEqual(counts, {"vs": 8, "sdk": 8, "llvm": 4})
        assets = self.doc["assets"].values()
        self.assertEqual({tag: sum(a["kind"] == tag for a in assets)
                          for tag in ("CAB", "MSI", "VSIX", "LLVM_EXE")},
                         {"CAB": 6, "MSI": 5, "VSIX": 4, "LLVM_EXE": 1})
        for asset in assets:
            if asset["kind"] == "LLVM_EXE":
                self.assertNotIn("catalog_locator", asset)
                continue
            locator = asset["catalog_locator"]
            self.assertEqual(locator["reported_sha256"], asset["sha256"])
            self.assertEqual(locator["scope"], "unsigned-locator-row-only")
            self.assertEqual(locator["advertised_size"] != asset["size"], asset["kind"] == "VSIX")
        found = {r.role: r for r in got.members}
        a, b = found["llvm-ar"], found["llvm-lib"]
        self.assertEqual(a.sha256, b.sha256)
        self.assertEqual(a.asset_sha256, b.asset_sha256)
        self.assertNotEqual(a.original_member, b.original_member)
        self.assertEqual(found["sdk-ucrt-release-library"].size, 43_370_172)
        self.assertTrue(found["sdk-um-library"].relative_path.endswith("/kernel32.Lib"))
        self.assertEqual(tuple(got._fields), ("status", "sha256", "members"))
        with self.assertRaises(AttributeError):
            got.status = "ACTIVE"

    def test_projection_is_exactly_the_approved_twenty_role_schema(self):
        approved = dict(synthetic._ROLES)
        seen = {role: (row["owner"], row["relative_path"], row["kind"], row["release_or_selected_root_label"])
                for role, row in self.doc["roles"].items()}
        self.assertEqual(seen, approved)

    def test_project_receipt_never_mints_an_anchor(self):
        with self.assertRaises(TypeError):
            reference.check_offline_reference(self.raw)
        for digest in (None, "0" * 64, EXPECTED_SHA256.upper(), "a" * 64, b"a" * 64):
            with self.subTest(digest=digest), self.assertRaises(reference.Refused):
                check(self.raw, digest)
        modified = deepcopy(self.doc)
        asset = modified["roles"]["cl"]["asset"]
        modified["assets"][asset]["sha256"] = sha256(b"altered publisher asset").hexdigest()
        modified["roles"]["cl"]["sha256"] = sha256(b"altered but consistent leaf").hexdigest()
        with self.assertRaisesRegex(reference.Refused, "separately pinned digest"):
            check(wire(modified))
        # Structural validity under a caller-supplied digest is not signature
        # validation or authorization. An independently seeded hash is required.
        for field in ("reference_sha256", "expected_sha256", "signatures_verified",
                      "verified_reference", "authority", "eligible_installed_toolchain"):
            fake = deepcopy(self.doc)
            fake[field] = EXPECTED_SHA256
            with self.subTest(field=field), self.assertRaises(reference.Refused):
                check(*altered_digest(fake))

    def test_closed_publisher_trust_classes_allow_only_offline_metadata(self):
        mutations = (
            lambda d: d.update(schema=True), lambda d: d.update(schema=2),
            lambda d: d.update(purpose=""), lambda d: d.update(purpose="accepted-runtime"),
            lambda d: d["candidate"].update(sdk="10.0.26100.9457"),
            lambda d: d["microsoft"].update(root_cert_sha256="b" * 64),
            lambda d: d["microsoft"].update(catalog_authority="signed-catalog-provenance"),
            lambda d: d["microsoft"].update(sdk_join="signed-msi-cryptographically-pins-external-cab"),
            lambda d: d["microsoft"]["crl_audit"].update(scope="current-validity"),
            lambda d: d["microsoft"]["crl_audit"].update(observed_at="2027-03-01T04:38:17Z"),
            lambda d: d["microsoft"]["crl_audit"]["snapshots"]["timestamp-2010"].update(next_update="2020-01-01T00:00:00Z"),
            lambda d: d["microsoft"]["crl_audit"]["snapshots"]["timestamp-2010"].update(https_url="http://example.invalid/"),
            lambda d: d["microsoft"]["crl_audit"]["snapshots"]["code-signing-2024"]["examined_serials"].pop(),
            lambda d: d["assets"]["shared-headers.msi"]["audit"]["caveats"].pop(),
            lambda d: d["assets"]["onecore-shared-headers.msi"]["audit"].update(
                caveats=["HTTP_CRL_CONTENT_TYPE_FALLBACK_TO_CHECKED_LOCAL_SNAPSHOTS"]),
            lambda d: d["assets"]["shared-headers.msi"]["audit"]["tool_warning_literals"].pop(),
            lambda d: d["assets"]["shared-libs.msi"]["catalog_locator"].update(scope="signed-catalog"),
            lambda d: d["assets"]["shared-libs.msi"]["catalog_locator"].update(reported_sha256="b" * 64),
            lambda d: d["assets"][d["roles"]["cl"]["asset"]]["catalog_locator"].update(size_relationship="matches-retained-asset"),
            lambda d: d["assets"]["shared-libs.msi"]["audit"]["caveats"].append(
                "CRL_VALIDATION_IGNORED_CERTIFICATE_HAS_EXPIRED"),
            lambda d: d["assets"]["shared-libs.msi"].update(publisher_policy="foreign-policy"),
            lambda d: d["assets"]["shared-libs.msi"].update(proof_kind=""),
            lambda d: d["assets"]["LLVM-20.1.8-win64.exe"]["audit"].update(key_fingerprint="F" * 40),
            lambda d: d["assets"]["LLVM-20.1.8-win64.exe"]["audit"].update(detached_signature_sha256="b" * 64),
            lambda d: d["assets"]["LLVM-20.1.8-win64.exe"]["audit"].update(caveats=[]),
        )
        for index, mutate in enumerate(mutations):
            modified = deepcopy(self.doc)
            mutate(modified)
            with self.subTest(index=index), self.assertRaises(reference.Refused):
                check(*altered_digest(modified))

    def test_sdk_rows_have_separate_cab_bytes_and_exact_original_layout(self):
        sdk = self.doc["roles"]
        release = sdk["sdk-ucrt-release-library"]["layout_row"]
        dev = sdk["sdk-ucrt-dev-library"]["layout_row"]
        header = sdk["sdk-ucrt-header"]["layout_row"]
        self.assertEqual((dev["sequence"], release["sequence"], header["sequence"]), (539, 542, 583))
        self.assertEqual((dev["media"]["previous_last_sequence"], release["media"]["last_sequence"]), (534, 543))
        self.assertEqual((header["media"]["previous_last_sequence"], header["media"]["last_sequence"]), (543, 610))
        bad = deepcopy(self.doc)
        r = bad["roles"]["sdk-ucrt-release-library"]
        other = bad["roles"]["sdk-ucrt-header"]
        r["asset"] = other["asset"]
        r["layout_row"]["media"] = deepcopy(other["layout_row"]["media"])
        with self.assertRaises(reference.Refused):
            check(*altered_digest(bad))
        for field, rejected in (("disk_id", 8), ("previous_last_sequence", 542),
                                ("last_sequence", 541), ("external_cabinet_name", "#" + sdk["sdk-ucrt-release-library"]["asset"])):
            cand = deepcopy(self.doc)
            cand["roles"]["sdk-ucrt-release-library"]["layout_row"]["media"][field] = rejected
            with self.subTest(field=field), self.assertRaises(reference.Refused):
                check(*altered_digest(cand))
        # These remain syntactically valid and in-interval but are not the
        # exact offline signed layout coordinates.
        for field, rejected in (("sequence", 540), ("file_name", "exact~1.lib|libucrt.lib"),
                                ("component_key", release["component_key"].upper()),
                                ("directory_key", release["directory_key"].upper()),
                                ("file_size", release["file_size"] + 1)):
            cand = deepcopy(self.doc)
            cand["roles"]["sdk-ucrt-release-library"]["layout_row"][field] = rejected
            with self.subTest(field=field), self.assertRaises(reference.Refused):
                check(*altered_digest(cand))
        cand = deepcopy(self.doc)
        r = cand["roles"]["sdk-ucrt-release-library"]
        r["layout_row"]["media"]["previous_last_sequence"] = 535
        with self.assertRaisesRegex(reference.Refused, "foreign exact signed MSI layout role row"):
            check(*altered_digest(cand))
        cand = deepcopy(self.doc)
        r = cand["roles"]["sdk-ucrt-release-library"]
        cand["assets"][r["asset"]]["sha256"] = cand["assets"][r["layout_asset"]]["sha256"]
        cand["assets"][r["asset"]]["catalog_locator"]["reported_sha256"] = cand["assets"][r["asset"]]["sha256"]
        with self.assertRaisesRegex(reference.Refused, "aliased"):
            check(*altered_digest(cand))
        cand = deepcopy(self.doc)
        r = cand["roles"]["sdk-ucrt-release-library"]
        r["layout_row"]["directory_lineage"][1][0] = r["layout_row"]["directory_lineage"][1][0].upper()
        with self.assertRaises(reference.Refused):
            check(*altered_digest(cand))

    def test_roles_paths_asset_families_member_selectors_and_size_limits(self):
        mutations = (
            lambda d: d["roles"].pop("llvm-ar"),
            lambda d: d["roles"].update(unknown=d["roles"]["llvm-ar"]),
            lambda d: d["roles"]["llvm-lib"].update(original_member=d["roles"]["llvm-ar"]["original_member"]),
            lambda d: d["roles"]["sdk-um-library"].update(relative_path="Lib/10.0.26100.0/um/x64/kernel32.lib"),
            lambda d: d["roles"]["rc"].update(original_member=d["roles"]["mt"]["original_member"]),
            lambda d: d["roles"]["rc"].update(machine="arm64"),
            lambda d: d["roles"]["vc-crt-dev-library"].update(asset=d["roles"]["vc-crt-release-library"]["asset"]),
            lambda d: d["roles"]["vc-crt-dev-library"].update(original_member=d["roles"]["vc-crt-dev-library"]["original_member"].replace("/x64/", "/x64/store/")),
            lambda d: d["assets"][d["roles"]["cl"]["asset"]].update(family="vs-desktop-release-crt-x64"),
            lambda d: d["assets"][d["roles"]["cl"]["asset"]].update(owner_type="windows-sdk-x64"),
            lambda d: d["roles"]["cl"].update(size=False),
            lambda d: d["roles"]["clang-cl"].update(size=128 * 1024 * 1024 + 1),
            lambda d: d["roles"]["cl"].update(size=32 * 1024 * 1024 + 1),
            lambda d: d["roles"]["vc-stl-header"].update(size=4 * 1024 * 1024 + 1),
            lambda d: d["roles"]["sdk-ucrt-release-library"].update(size=64 * 1024 * 1024 + 1),
            lambda d: d["roles"]["link"].update(active=True),
        )
        for index, mutate in enumerate(mutations):
            cand = deepcopy(self.doc)
            mutate(cand)
            with self.subTest(index=index), self.assertRaises(reference.Refused):
                check(*altered_digest(cand))

    def test_passive_literal_and_fixed_versions_remain_independent(self):
        roles = self.doc["roles"]
        self.assertEqual(roles["lld-link"]["passive_versions"]["file_literal"]["value"], "0")
        self.assertEqual(roles["lld-link"]["passive_versions"]["fixed_file"]["value"], [20, 1, 8, 0])
        self.assertEqual(roles["lld-link"]["passive_versions"]["fixed_product"]["value"], [0, 0, 0, 0])
        self.assertEqual(roles["cl"]["passive_versions"]["fixed_file"]["value"], [19, 44, 35230, 0])
        self.assertEqual(roles["cl"]["passive_versions"]["fixed_product"]["value"], [14, 44, 35230, 0])
        self.assertEqual(roles["rc"]["passive_versions"]["file_literal"]["value"], "10.0.26100.9457 (WinBuild.160101.0800)")
        self.assertEqual(roles["rc"]["version_resource_zero_tail_bytes"], 4)
        for role, field, state, value in (
            ("cl", "fixed_product", "OBSERVED", [19, 44, 35230, 0]),
            ("llvm-ar", "fixed_file", "OBSERVED", [20, 1, 8, True]),
            ("lld-link", "file_literal", "OBSERVED", "20.1.8"),
            ("rc", "file_literal", "OBSERVED", "10.0.26100.9457"),
            ("mt", "fixed_product", "OBSERVED", [10, 0, 26100, 9456]),
            ("rc", "product_literal", "ABSENT", None),
            ("rc", "product_literal", "UNOBSERVED", None),
            ("link", "file_literal", "UNAVAILABLE", None),
            ("sdk-um-header", "file_literal", "ABSENT", None),
        ):
            cand = deepcopy(self.doc)
            cand["roles"][role]["passive_versions"][field] = {"state": state, "value": value}
            with self.subTest(role=role, state=state), self.assertRaises(reference.Refused):
                check(*altered_digest(cand))

    def test_canonical_json_never_normalizes_input(self):
        for raw in (self.raw.replace(b"\n", b"\r\n"), self.raw[:-1], self.raw + b"\n",
                    b"\xef\xbb\xbf" + self.raw, self.raw.replace(b'"schema": 1', b'"schema": 1.0'),
                    self.raw.replace(b'"schema": 1', b'"schema": NaN'),
                    self.raw.replace(b'"schema": 1', b'"schema": 1,\n  "schema": 1'),
                    b" " * (64 * 1024 + 1), b"[]\n", b"\xff\n"):
            with self.assertRaises(reference.Refused):
                check(raw, sha256(raw).hexdigest())
        with self.assertRaises(reference.Refused):
            check(bytearray(self.raw))

    def test_real_git_checkout_retains_receipt_under_exact_txt_rule(self):
        with tempfile.TemporaryDirectory(prefix="nw51-offline-git-") as directory:
            tmp = Path(directory)
            isolated_home = tmp / "home"
            isolated_home.mkdir()
            empty_templates = tmp / "empty-templates"
            empty_templates.mkdir()
            env = {k: v for k, v in os.environ.items() if k.upper() in
                   {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP"}}
            env.update(HOME=str(isolated_home), USERPROFILE=str(isolated_home),
                       XDG_CONFIG_HOME=str(isolated_home), GIT_CONFIG_GLOBAL=str(isolated_home / "unused-global"),
                       GIT_CONFIG_SYSTEM=str(isolated_home / "unused-system"),
                       GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")

            def git(*args):
                return subprocess.check_output(
                    ["git", "-c", f"core.attributesFile={isolated_home / 'unused-attributes'}", "-c", "core.autocrlf=true",
                     "-c", f"init.templateDir={empty_templates}", "-c", "commit.gpgsign=false",
                     "-c", "user.name=NW51 offline test", "-c", "user.email=nw51-test@example.invalid", *args],
                    cwd=tmp, env=env, stderr=subprocess.PIPE, timeout=15,
                )

            git("init", "--quiet")
            attrs = (ROOT / ".gitattributes").read_bytes()
            self.assertIn(b"*.txt text eol=lf", attrs.splitlines())
            (tmp / ".gitattributes").write_bytes(attrs)
            receipt = tmp / RECEIPT
            receipt.parent.mkdir(parents=True)
            receipt.write_bytes(self.raw)
            git("add", "--", ".gitattributes", RECEIPT)
            git("commit", "--quiet", "-m", "Exact offline checkout fixture")
            self.assertEqual(git("check-attr", "text", "eol", "--", RECEIPT).splitlines(),
                             [f"{RECEIPT}: text: set".encode(), f"{RECEIPT}: eol: lf".encode()])
            receipt.unlink()
            git("checkout", "HEAD", "--", RECEIPT)
            passed = receipt.read_bytes()
            self.assertEqual(passed, self.raw)
            self.assertEqual(check(passed).status, "CHECKED_OFFLINE_REFERENCE")
            deliberate = passed.replace(b"\n", b"\r\n")
            receipt.write_bytes(deliberate)
            reread = receipt.read_bytes()
            self.assertEqual(reread, deliberate)
            with self.assertRaises(reference.Refused):
                check(reread)
            with self.assertRaisesRegex(reference.Refused, "noncanonical receipt bytes"):
                check(reread, sha256(reread).hexdigest())
