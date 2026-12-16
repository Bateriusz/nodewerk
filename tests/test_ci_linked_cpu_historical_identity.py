"""Portable tests for comparing independently pinned raw historical receipts."""

from hashlib import sha256

from tools.ci import linked_cpu_historical_identity as historical


def _pin(data):
    return len(data), sha256(data).hexdigest()


def _synthetic(monkeypatch):
    # Keep the exact allow-tuple and banner. Only the fixed raw-byte pins are
    # substituted; the real historical archive is not a test fixture.
    raw = b'{\n' + b' "version": "1",\n' + b'\n' * 12 + b' "description": "test"\n}'
    archive, receipt = b"synthetic original archive", b"synthetic original focused receipt"
    windows = raw.replace(b"\n", b"\r\n")
    assert raw.count(b"\n") == 15 and len(windows) == len(raw) + 15
    for name, value in (("_ARCHIVE", archive), ("_RECEIPT", receipt),
                        ("_GIT_RULES", raw), ("_WINDOWS_RULES", windows)):
        monkeypatch.setattr(historical, name, _pin(value))
    return dict(
        focused_context=dict(historical._CONTEXT), artifact_id=17036678493,
        artifact_zip=archive, focused_receipt=receipt, git_rules=raw,
        windows_rules_sha256=_pin(windows)[1],
        dxc_banner="dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)",
    )


def test_exact_raw_crlf_derivation_does_not_reuse_lf_digest(monkeypatch):
    inputs = _synthetic(monkeypatch)
    assert historical.matches_historical_windows_rules(**inputs)
    assert not historical.matches_historical_windows_rules(
        **(inputs | {"windows_rules_sha256": _pin(inputs["git_rules"])[1]})
    )


def test_reject_foreign_source_receipt_or_archive_even_with_matching_rules(monkeypatch):
    inputs = _synthetic(monkeypatch)
    match = historical.matches_historical_windows_rules
    for key, value in inputs["focused_context"].items():
        altered = dict(inputs["focused_context"])
        del altered[key]
        assert not match(**(inputs | {"focused_context": altered}))
        altered[key] = value + "!" if isinstance(value, str) else value + 1
        assert not match(**(inputs | {"focused_context": altered}))
    assert not match(**(inputs | {"focused_context": inputs["focused_context"] | {"extra": None}}))
    assert not match(**(inputs | {"focused_context": inputs["focused_context"] | {"pr_number": 283.0}}))
    for key, value in (
        ("artifact_id", 17036678494), ("artifact_id", 17036678493.0),
        ("artifact_zip", b"S" + inputs["artifact_zip"][1:]),
        ("focused_receipt", b"S" + inputs["focused_receipt"][1:]),
        ("focused_receipt", b""), ("focused_receipt", "Linux helper receipt hash is not raw receipt bytes"),
    ):
        assert not match(**(inputs | {key: value}))


def test_reject_mixed_bom_whitespace_or_changed_rule_semantics(monkeypatch):
    inputs = _synthetic(monkeypatch)
    match, raw = historical.matches_historical_windows_rules, inputs["git_rules"]
    changed = (
        raw.replace(b"\n", b"\r\n", 1), b"\xef\xbb\xbf" + raw,
        raw.replace(b' "description"', b'  "description"'),
        raw.replace(b'"version": "1"', b'"version": "2"'),
    )
    for rules in changed:
        assert not match(**(inputs | {"git_rules": rules}))
        assert not match(**(inputs | {
            "windows_rules_sha256": _pin(rules.replace(b"\n", b"\r\n"))[1],
        }))


def test_exact_banner_is_a_separate_requirement(monkeypatch):
    inputs = _synthetic(monkeypatch)
    for banner in ("", inputs["dxc_banner"] + " ", inputs["dxc_banner"].replace(".12", ".11")):
        assert not historical.matches_historical_windows_rules(**(inputs | {"dxc_banner": banner}))
