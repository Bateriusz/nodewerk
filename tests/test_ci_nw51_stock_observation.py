"""Synthetic-only tests for the inactive NW-51 stock observation adapter."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "ci"))
import nw51_stock_observation as obs  # noqa: E402


def header():
    return {
        "schema": 1, "kind": "nw51-stock-expected",
        "context": {"repository": "Bateriusz/nodewerk", "repository_id": 77,
                    "source": "a" * 40, "tree": "b" * 40, "role": obs.ROLE,
                    "run": 9901, "attempt": 2},
        "host_arch": "x64", "target_arch": "x64",
        "image": {"id": "test-image", "version": "20261208.1", "runner_label": "windows-2025"},
        "enrollment": {"source_id": "external-test-object", "provenance_sha256": "f" * 64},
        "roles": obs.requested_roles(),
    }


def fixtures():
    expected = header()
    expected["owners"] = {
        tag: {**pins, "id": f"test-{tag}", "root": rf"C:\Synthetic {tag}",
              "volume_id": "f" * 16, "volume_guid": "e" * 32, "root_file_id": format(i + 1, "032x")}
        for i, (tag, pins) in enumerate(obs.OWNERS.items())
    }
    sdk = expected["owners"]["sdk"]
    sdk["registry"] = [{"key": obs.SDK_KEY, "value": obs.SDK_VALUE, "view": "64", "root": sdk["root"]}]
    census = deepcopy(expected)
    census["kind"] = "nw51-stock-census"
    census["owners"] = {name: [row] for name, row in census["owners"].items()}
    del census["roles"]
    return expected, census


def wires(expected, census):
    raw = obs.encode(expected)
    return raw, obs.encode(census | {"expectation_sha256": obs.digest(raw)})


def pad4(data):
    return data + b"\0" * ((-len(data)) % 4)


def block(key, kind, value=b"", children=()):
    length = len(value) // 2 if kind == 1 else len(value)
    content = pad4(b"\0" * 6 + (key + "\0").encode("utf-16-le"))[6:]
    content += value
    if children:
        content += b"\0" * ((-len(content) - 6) % 4)
        content += b"".join(pad4(row) for row in children[:-1]) + children[-1]
    return struct.pack("<HHH", 6 + len(content), length, kind) + content


def ver_blob(text="20.1.8", product="20.1.8", alternate=None):
    text = block("FileVersion", 1, (text + "\0").encode("utf-16-le"))
    product = block("ProductVersion", 1, (product + "\0").encode("utf-16-le"))
    tables = [block("040904B0", 1, children=(block("Comments", 1), text, product))]
    if alternate:
        other = block("FileVersion", 1, (alternate + "\0").encode("utf-16-le"))
        tables.append(block("041504E4", 1, children=(other, product)))
    strings = block("StringFileInfo", 1, children=tuple(tables))
    var = block("VarFileInfo", 1, children=(block("Translation", 0, bytes.fromhex("0904b004")),))
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x00010000, 0x00140001, 0x00080000, *([0] * 9))
    return block("VS_VERSION_INFO", 0, fixed, (strings, var))


def pe(blob=None, machine=0x8664):
    image = bytearray(0x600)
    pe_off = 0x80
    opt = pe_off + 24
    optional, directories, magic = (224, 92, 0x10B) if machine == 0x14C else (240, 108, 0x20B)
    section = opt + optional
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 60, pe_off)
    image[pe_off:pe_off + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", image, pe_off + 4, machine, 1, 0, 0, 0, optional, 2)
    struct.pack_into("<H", image, opt, magic)
    struct.pack_into("<I", image, opt + 60, 0x200)
    struct.pack_into("<I", image, opt + directories, 16)
    image[section:section + 8] = b".rsrc\0\0\0"
    struct.pack_into("<IIII", image, section + 8, 0x400, 0x1000, 0x400, 0x200)
    if blob is not None:
        assert len(blob) + 100 <= 0x400
        struct.pack_into("<II", image, opt + directories + 4 + 16, 0x1000, 0x400)
        for directory, name, ptr in ((0, 16, 0x80000018), (24, 1, 0x80000030), (48, 0x409, 72)):
            struct.pack_into("<HHII", image, 0x200 + directory + 12, 0, 1, name, ptr)
        struct.pack_into("<IIII", image, 0x200 + 72, 0x1000 + 100, len(blob), 1200, 0)
        image[0x200 + 100:0x200 + 100 + len(blob)] = blob
    return bytes(image)


def changed(raw, offset, fmt, *values):
    copy = bytearray(raw)
    struct.pack_into(fmt, copy, offset, *values)
    return bytes(copy)


class Backend:
    def __init__(self, expected, mutate=lambda r, s: s):
        self.expected = expected
        self.mutate = mutate
        self.calls = []
        self.saved_payloads = {}

    def snapshot(self, root, relative, limit, *, expected_volume_id, expected_root_file_id, expected_volume_guid):
        row = next(item for item in self.expected["owners"].values() if item["root"] == root)
        rel = "\\".join(relative)
        role, exe = next((name, record[2]) for name, record in obs.MEMBERS.items() if record[1] == rel)
        assert limit == (obs.MAX_PE if exe else obs.MAX_DATA)
        assert (expected_volume_id, expected_root_file_id, expected_volume_guid) == (
            row["volume_id"], row["root_file_id"], row["volume_guid"],
        )
        self.calls.append(role)
        snapshot = SimpleNamespace(final_path=root + "\\" + rel, volume_id=expected_volume_id,
                                   root_file_id=expected_root_file_id, volume_guid=expected_volume_guid,
                                   file_id=format(len(self.calls) + 16, "032x"),
                                   data=pe(ver_blob()) if exe else ("fixture file " + role).encode(),
                                   # An unrelated secondary hash or version must never be read.
                                   sha256="e" * 64, version="8.8.8.8")
        answer = self.mutate(role, snapshot)
        self.saved_payloads[role] = answer.data
        return answer


def change_field(snapshot, key, value):
    setattr(snapshot, key, value)
    return snapshot


class TestStockObservation(unittest.TestCase):
    def setUp(self):
        self.expected, self.census = fixtures()
        self.want, self.seen = wires(self.expected, self.census)

    def test_exact_facts_no_qualification_and_same_bytes(self):
        backend = Backend(self.expected)
        raw = obs.observe_stock(self.want, self.seen, backend)
        got = obs.validate_report(self.want, self.seen, raw)
        self.assertEqual(got["status"], "OBSERVATIONS")
        self.assertEqual(got["context_echo_not_authenticated"], self.expected["context"])
        self.assertEqual(got["expectation_sha256_echo_not_authentication"], sha256(self.want).hexdigest())
        self.assertEqual(got["census_sha256_echo_not_authentication"], sha256(self.seen).hexdigest())
        self.assertEqual(len(backend.calls), len(set(backend.calls)))
        self.assertEqual(set(backend.calls), set(obs.MEMBERS))
        for role, item in got["members"].items():
            data = backend.saved_payloads[role]
            self.assertEqual(item["sha256"], sha256(data).hexdigest())
            self.assertEqual(item["size"], len(data))
            self.assertEqual(item["volume_guid"], "e" * 32)
            if item["pe"]:
                self.assertEqual(item["pe"]["versions"], {"file": "20.1.8", "product": "20.1.8"})
        self.assertNotIn(b'"qualified"', raw)
        self.assertNotIn(b'"approved"', raw)
        self.assertNotIn(b'"selected"', raw)

    def test_matching_optional_alternate_view_is_not_a_fallback(self):
        for doc in (self.expected, self.census):
            item = doc["owners"]["sdk"]
            if type(item) is list:
                item = item[0]
            item["registry"].append(item["registry"][0] | {"view": "32"})
        want, seen = wires(self.expected, self.census)
        self.assertEqual(obs.validate_report(want, seen, obs.observe_stock(want, seen, None))["status"],
                         "UNSUPPORTED")

    def test_census_must_be_unique_fresh_external_and_exact_before_backend(self):
        modifications = [
            lambda e, c: c["context"].update(repository_id=78),
            lambda e, c: c["context"].update(source="3" * 40),
            lambda e, c: c["context"].update(tree="3" * 40),
            lambda e, c: c["context"].update(run=1),
            lambda e, c: c["context"].update(attempt=1),
            lambda e, c: c["context"].update(role="build-checks"),
            lambda e, c: c["image"].update(version="different"),
            lambda e, c: c["image"].update(runner_label="windows-latest"),
            lambda e, c: c["enrollment"].update(provenance_sha256="4" * 64),
            lambda e, c: c["owners"]["vs"].append(deepcopy(c["owners"]["vs"][0])),
            lambda e, c: c["owners"].update(llvm=[]),
            lambda e, c: c["owners"]["vs"][0].update(component="same-version-different-component"),
            lambda e, c: c["owners"]["vs"][0].update(root=r"D:\Foreign"),
            lambda e, c: c["owners"]["llvm"][0].update(volume_id="c" * 16),
            lambda e, c: c["owners"]["llvm"][0].update(volume_guid="c" * 32),
            lambda e, c: e["owners"]["llvm"].update(volume_guid="0" * 32),
            lambda e, c: c["owners"]["llvm"][0].update(root_file_id="c" * 32),
            lambda e, c: c["owners"]["sdk"][0]["registry"][0].update(view="32"),
            lambda e, c: c["owners"]["sdk"][0]["registry"][0].update(key=r"HKCU\Example"),
            lambda e, c: c["owners"]["sdk"][0]["registry"].append(
                c["owners"]["sdk"][0]["registry"][0] | {"view": "32", "root": r"C:\Foreign"}),
            lambda e, c: e["context"].update(attempt=True),
            lambda e, c: e["roles"].pop("rc"),
            lambda e, c: e["roles"]["sdk-ucrt-release-library"].update(relative=r"x64\ucrt.lib"),
            lambda e, c: e["owners"]["vs"].update(root=r"C:\Synthetic vs\.."),
            lambda e, c: e["owners"]["vs"].update(root=r"C:\Synthe~1"),
            lambda e, c: e["owners"]["vs"].update(root=r"\\?\C:\Synthetic vs"),
            lambda e, c: e["owners"]["vs"].update(root=r"C:\con.txt"),
        ]
        for index, mutate in enumerate(modifications):
            with self.subTest(index=index):
                expected, census = fixtures()
                mutate(expected, census)
                want, seen = wires(expected, census)
                backend = Backend(expected)
                with self.assertRaises(obs.Refused):
                    obs.observe_stock(want, seen, backend)
                self.assertEqual(backend.calls, [])

    def test_strict_input_and_report_envelopes(self):
        report = obs.observe_stock(self.want, self.seen, Backend(self.expected))
        record = obs.document(report, obs.MAX_REPORT)
        for bad in (self.want[:-2] + b',"schema":1}', b"x" * (obs.MAX_INPUT + 1), b'\xff',
                    self.want.replace(b'"schema":1', b'"schema":1.0'),
                    self.want.replace(b'"schema":1', b'"schema":NaN')):
            with self.assertRaises(obs.Refused):
                obs.observe_stock(bad, self.seen, None)
        with self.assertRaises(obs.Refused):
            obs.observe_stock(self.want + b" ", self.seen, None)
        changes = [
            lambda r: r["context_echo_not_authenticated"].update(attempt=3),
            lambda r: r.update(census_sha256_echo_not_authentication="1" * 64),
            lambda r: r.update(status="READY"),
            lambda r: r["members"].pop("rc"),
            lambda r: r["members"]["cl"].update(pe={
                "machine": "x64", "version_status": "UNAVAILABLE", "versions": {"file": "20.1.8"}}),
            lambda r: r["members"]["cl"].update(sha256="not-a-digest"),
            lambda r: r["members"]["cl"].update(size=False),
            lambda r: r["members"]["link"].update(file_id=r["members"]["cl"]["file_id"]),
            lambda r: r["members"]["link"].update(path=r["members"]["cl"]["path"]),
            lambda r: r["members"]["link"].update(volume_guid="5" * 32),
            lambda r: r["members"]["link"].update(status="UNAVAILABLE"),
        ]
        for index, modification in enumerate(changes):
            with self.subTest(report_edit=index):
                bad = deepcopy(record)
                modification(bad)
                with self.assertRaises(obs.Refused):
                    obs.validate_report(self.want, self.seen, obs.encode(bad))

    def test_escaped_mixed_pe_machine_swapped_volume_and_backend_statuses(self):
        for key, value in (("final_path", r"C:\escaped\cl.exe"), ("volume_id", "1" * 16),
                           ("root_file_id", "1" * 32), ("data", pe(ver_blob(), 0x14C)),
                           ("data", bytearray(pe())), ("file_id", "0" * 32)):
            with self.subTest(snapshot_edit=key, value_type=type(value)):
                def mutate(role, snapshot):
                    return change_field(snapshot, key, value) if role == "cl" else snapshot
                with self.assertRaises(obs.Refused):
                    obs.observe_stock(self.want, self.seen, Backend(self.expected, mutate))

        for error, status, reason in ((OSError, "UNAVAILABLE", "file-snapshot"),
                                      (NotImplementedError, "UNSUPPORTED", "snapshot-primitive")):
            def failed(role, snapshot):
                if role == "cl":
                    raise error("not exposed in report")
                return snapshot
            raw = obs.observe_stock(self.want, self.seen, Backend(self.expected, failed))
            got = obs.validate_report(self.want, self.seen, raw)
            self.assertEqual(got["members"]["cl"], {"status": status, "reason": reason})
            self.assertEqual(got["status"], status)
            self.assertNotIn(b"not exposed", raw)

        class ChangedAncestor(Backend):
            def snapshot(self, *args, **kwargs):
                raise ValueError("ancestor identity changed")
        with self.assertRaisesRegex(obs.Refused, "unstable snapshot"):
            obs.observe_stock(self.want, self.seen, ChangedAncestor(self.expected))

    def test_same_serial_and_root_file_id_do_not_admit_volume_clone_between_roles(self):
        real, cloned = "e" * 32, "d" * 32
        def redirect(role, snapshot):
            if role == "link":
                # The clone reports the same path spelling, serial, root file ID,
                # member file ID, and payload. The independently enrolled GUID differs.
                self.assertEqual(snapshot.volume_guid, real)
                snapshot.volume_guid = cloned
            return snapshot
        backend = Backend(self.expected, redirect)
        with self.assertRaisesRegex(obs.Refused, "foreign member snapshot"):
            obs.observe_stock(self.want, self.seen, backend)
        self.assertEqual(backend.calls, ["cl", "link"])

        expected, census = fixtures()
        census["owners"]["llvm"][0]["volume_guid"] = cloned
        backend = Backend(expected)
        with self.assertRaisesRegex(obs.Refused, "foreign census"):
            obs.observe_stock(*wires(expected, census), backend)
        self.assertEqual(backend.calls, [])

        # Even two agreeing documents cannot enroll a serial ambiguously.
        expected["owners"]["llvm"]["volume_guid"] = cloned
        with self.assertRaisesRegex(obs.Refused, "ambiguous independent Windows volume identity"):
            obs.observe_stock(*wires(expected, census), backend)
        self.assertEqual(backend.calls, [])

    def test_absence_or_ambiguity_never_uses_fixed_numeric_version(self):
        self.assertEqual(obs.pe_metadata(pe(ver_blob("20, 1, 8, 0", "20.1.8"))),
                         {"machine": "x64", "version_status": "OBSERVED",
                          "versions": {"file": "20, 1, 8, 0", "product": "20.1.8"}})
        self.assertIsNone(obs.pe_metadata(b"this is not a PE"))
        malformed = [
            pe(), pe(ver_blob(alternate="21.0.0")), pe(ver_blob("includes / absolute")),
            pe(ver_blob()[:-1]), pe(changed(ver_blob(), 40, "<I", 0)),
            changed(pe(ver_blob()), 0x200 + 76, "<I", 65537),
            changed(pe(ver_blob()), 0x200 + 16, "<I", 15),
            changed(pe(ver_blob()), 0x200 + 20, "<I", 0x80000000),
            changed(pe(ver_blob()), 0x200 + 78, "<H", 0xF000),
            changed(pe(ver_blob()), 0x200 + 72, "<I", 0xB000),
            changed(pe(ver_blob()), 0x200 + 48 + 20, "<I", 0x80000030),
        ]
        absent = {"machine": "x64", "version_status": "UNAVAILABLE", "versions": None}
        for index, data in enumerate(malformed):
            with self.subTest(malformed=index):
                self.assertEqual(obs.pe_metadata(data), absent)
        fixed_only = struct.pack("<13I", 0xFEEF04BD, 0x00010000, 0x00140001, 0x00080000, *([0] * 9))
        self.assertEqual(obs.pe_metadata(pe(block("VS_VERSION_INFO", 0, fixed_only))), absent)

    def test_no_default_and_missing_pe_header_does_not_infer_machine(self):
        raw = obs.observe_stock(self.want, self.seen, None)
        got = obs.validate_report(self.want, self.seen, raw)
        self.assertEqual({row["status"] for row in got["members"].values()}, {"UNSUPPORTED"})
        def mutate(role, row):
            return change_field(row, "data", b"MZ") if role == "cl" else row
        report = obs.observe_stock(self.want, self.seen, Backend(self.expected, mutate))
        got = obs.validate_report(self.want, self.seen, report)
        self.assertEqual(got["members"]["cl"], {"status": "UNAVAILABLE", "reason": "pe-header"})
        self.assertEqual(got["status"], "UNAVAILABLE")
