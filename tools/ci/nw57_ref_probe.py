#!/usr/bin/env python3
"""Disposable NW-57 GraphQL updateRefs feasibility probe; not a publisher.

Run with the proposed scoped source-index App token in a separately authorized
sandbox. Never targets nodewerk main, its download index or release storage.
Keep all results until independent review; retire this spike before adoption.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import urllib.request

ZERO = "0" * 40
MAIN = "refs/heads/nw57-probe-main"
INDEX = "refs/heads/nw57-probe-index"
NEXT = "refs/heads/nw57-probe-next"
QUERY = """
query($owner:String!, $name:String!, $main:String!, $index:String!, $next:String!) {
  repository(owner:$owner,name:$name) {
    id
    main:ref(qualifiedName:$main) { target { oid } }
    index:ref(qualifiedName:$index) { target { oid } }
    next:ref(qualifiedName:$next) { target { oid } }
  }
}
"""
MUTATION = """
mutation($input:UpdateRefsInput!) {
  updateRefs(input:$input) { clientMutationId }
}
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def api(token, query, variables):
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                 "User-Agent": "nodewerk-nw57-disposable-probe"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as reply:
        value = json.load(reply)
    require(isinstance(value, dict), "invalid GraphQL response")
    return value


def ref_update(name, before, after):
    require(name in (MAIN, INDEX), "ref is not a disposable probe ref")
    require(all(re.fullmatch(r"[a-f0-9]{40}", v) for v in (before, after)), "invalid ref OID")
    require(after != ZERO, "probe may not delete refs")
    return {"name": name, "beforeOid": before, "afterOid": after, "force": False}


def probe(token, repository):
    owner, name = repository.split("/")
    require(name.endswith("-nw57-sandbox") and name not in ("nodewerk", "nodewerk-studio-downloads"),
            "use an explicitly separate disposable *-nw57-sandbox repository")
    def read():
        value = api(token, QUERY, {"owner": owner, "name": name, "main": MAIN,
                                   "index": INDEX, "next": NEXT})
        require(not value.get("errors") and value.get("data", {}).get("repository"),
                "cannot authenticate disposable repository/refs")
        repo = value["data"]["repository"]
        def oid(key):
            row = repo[key]
            return ZERO if row is None else row["target"]["oid"]
        return repo["id"], (oid("main"), oid("index"), oid("next"))

    repository_id, start = read()
    source, index, following = start
    require(source != ZERO and index == ZERO and following not in (ZERO, source),
            "prepare protected probe-main, a distinct descendant probe-next, and absent probe-index")

    observations = []
    def attempt(label, updates, expected, rejected=False):
        result = api(token, MUTATION, {"input": {"repositoryId": repository_id,
                                                 "clientMutationId": label, "refUpdates": updates}})
        actual_id, after = read()
        require(actual_id == repository_id and after == expected,
                label + ": unexpected ref state; stop and inspect disposable repository")
        errors = result.get("errors") or []
        if rejected:
            require(bool(errors), label + ": service did not reject the operation")
        else:
            require(not errors and result.get("data", {}).get("updateRefs") is not None,
                    label + ": required atomic operation not supported by service/policy")
        observations.append({"case": label, "rejected": rejected, "refs": after})
        print(json.dumps(observations[-1]), flush=True)

    # beforeOid differs from current protected source, afterOid equals it.
    # This proves whether a same-OID no-op still checks its expected value.
    attempt("wrong-main-no-op-before-oid", [ref_update(MAIN, following, source),
            ref_update(INDEX, ZERO, source)], start, rejected=True)
    attempt("correct-main-no-op-and-first-index", [ref_update(MAIN, source, source),
            ref_update(INDEX, ZERO, source)], (source, source, following))
    attempt("stale-index-creation-conflict", [ref_update(MAIN, source, source),
            ref_update(INDEX, ZERO, following)], (source, source, following), rejected=True)
    attempt("correct-index-fast-forward", [ref_update(MAIN, source, source),
            ref_update(INDEX, source, following)], (source, following, following))
    attempt("old-index-writer", [ref_update(MAIN, source, source),
            ref_update(INDEX, source, source)], (source, following, following), rejected=True)
    # This is intentionally a real update attempt against the disposable
    # main-like ref. The proposed App must be denied a real main movement.
    attempt("protected-main-real-change-denied", [ref_update(MAIN, source, following)],
            (source, following, following), rejected=True)
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--confirm-disposable", action="store_true", required=True)
    args = parser.parse_args()
    require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+-nw57-sandbox", args.repository)),
            "repository must be a named disposable sandbox")
    token = os.environ.get("NW57_PROBE_TOKEN")
    require(bool(token), "provide the short-lived scoped App token through NW57_PROBE_TOKEN")
    probe(token, args.repository)
    print("Probe completed. This is sandbox service evidence only; protected real-main policy and public release readback remain separate.")


if __name__ == "__main__":
    main()
