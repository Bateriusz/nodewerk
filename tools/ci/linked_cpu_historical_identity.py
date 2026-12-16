"""Non-executing identity-rule comparator for one historical focused receipt.

This exception does not authorize a receive or replace the focused receipt,
archive/member, tool, selector, or owner validation. No ordinary receiver calls
this module.
"""

from hashlib import sha256


# Trial #169 (PR #283), attempt 1; focused artifact 17036678493.
# The receipt was hashed as a raw member of the independently authenticated ZIP.
_ARTIFACT_ID = 17036678493
_ARCHIVE = (106816, "a5462af8e43708d78fadc0fe303aeadfb89869899ff1db9b589a768a7c72a7eb")
_RECEIPT = (1125, "07ee58d32f1f2c03583690404c35c873a0bce9d4579604c94e37bee1c67b2cef")
_CONTEXT = (
    ("repository", "Bateriusz/nodewerk"),
    ("role", "focused-tests"),
    ("event", "workflow_dispatch"),
    ("run_id", "49879902712"),
    ("run_attempt", "1"),
    ("pr_number", 283),
    ("head_sha", "3aba71b3149fafa627302695be1766abb1d3f229"),
    ("source_sha", "3aba71b3149fafa627302695be1766abb1d3f229"),
    ("tree", "88da69dc4cd8298b2b986f1fc73f62f19145445e"),
    ("base_sha", "049fb139edd1d38295f24b23e87318451cecf595"),
    ("source_ref", "refs/heads/nw45/es06-lamps-finite-r1"),
    ("selector", "tests/focused_windows_linked_package.py::test_linked_cpu_package"),
)
# Git blob dbee074b74cfa8b7a4e269e9aec92f6558b39a52;
# the Windows digest seals a distinct byte representation, not canonical JSON.
_GIT_RULES = (791, "8bc1f10d216395b5808fa0a0a37c43e3124f1f24dd9132876ca770ce651db89c")
_WINDOWS_RULES = (806, "f431b4b376bad7c8197a8ab13d5ccac414cba89f99355de3514a0e94faf1577b")
_DXC_BANNER = "dxcompiler.dll: 1.8 - 1.8.2407.7 (416fab6b5); dxil.dll: 1.8(101.8.2407.12)"


def _raw_matches(data, pin):
    return type(data) is bytes and len(data) == pin[0] and sha256(data).hexdigest() == pin[1]


def matches_historical_windows_rules(*, focused_context, artifact_id, artifact_zip,
                                     focused_receipt, git_rules, windows_rules_sha256,
                                     dxc_banner):
    """Check the exact observed Windows variant after normal custody checks.

    Use the already validated focused context (including its selector), the
    archive and raw Windows focused receipt, the pinned Git blob's bytes, and
    the two sealed Windows tool fields. The Linux helper receipt is not an input.
    Return False on all other contexts or representations, without fallback.
    """
    if (type(focused_context) is not dict or len(focused_context) != len(_CONTEXT) or
            not all(type(focused_context.get(key)) is type(value) and
                    focused_context[key] == value for key, value in _CONTEXT)):
        return False
    if (type(artifact_id) is not int or artifact_id != _ARTIFACT_ID or
            not _raw_matches(artifact_zip, _ARCHIVE) or not _raw_matches(focused_receipt, _RECEIPT)):
        return False
    if (type(dxc_banner) is not str or dxc_banner != _DXC_BANNER or
            type(windows_rules_sha256) is not str or windows_rules_sha256 != _WINDOWS_RULES[1]):
        return False
    if not _raw_matches(git_rules, _GIT_RULES) or b"\r" in git_rules or git_rules.count(b"\n") != 15:
        return False
    return _raw_matches(git_rules.replace(b"\n", b"\r\n"), _WINDOWS_RULES)
