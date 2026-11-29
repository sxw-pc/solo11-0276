"""Execute grounded maintenance interlocks from an actual effective receipt."""
import json
from itertools import combinations

from .store import one

MAX_ACTIONS = 16
MAX_RULES = 40


def triggered(rules, live):
    return {r["action"] for r in rules if set(r["needs"]) <= live and not set(r["blocks"]) & live}


def derive(rules, proposed, roots):
    surviving = [row for row in rules if not set(row["blocks"]) & proposed]
    live = set(roots)
    waves = []
    while True:
        next_wave = {row["action"] for row in surviving if set(row["needs"]) <= live} - live
        if not next_wave:
            return live - roots, waves
        waves.append(sorted(next_wave))
        live |= next_wave


def activate(db, case, contract, proposed, signed_id):
    root = one(db, "SELECT result FROM effective_receipts WHERE id=?", (case["root_receipt"],))
    if not root or root["result"] != "effective":
        return {"decision":"domain_not_effective", "actions":[]}
    roots = {"installed"}
    chosen = set(proposed)
    if not set(contract["must"]) <= chosen or set(contract["keep_off"]) & chosen:
        return {"decision":"authorization_mismatch", "actions":[]}
    if triggered(case["rules"], chosen|roots) != chosen:
        return {"decision":"inconsistent_interlocks", "actions":[]}
    grounded, waves = derive(case["rules"], chosen, roots)
    if grounded != chosen:
        return {"decision":"unfounded_actions", "unsupported":sorted(chosen-grounded), "actions":[]}
    body = {"decision":"actions_committed", "actions":sorted(chosen), "grounding":waves}
    db.execute("CREATE TABLE IF NOT EXISTS maintenance_commits (id TEXT PRIMARY KEY, body TEXT)")
    db.execute("INSERT INTO maintenance_commits VALUES(?,?)", (signed_id,json.dumps(body,sort_keys=True)))
    return body


def classical(case, contract):
    """Find the largest simultaneous Boolean solution before the physical grounding check."""
    signals = sorted({row["action"] for row in case["rules"]})
    for size in range(len(signals),-1,-1):
        for candidate in combinations(signals,size):
            chosen = set(candidate)
            if not set(contract["must"]) <= chosen or set(contract["keep_off"]) & chosen:
                continue
            if triggered(case["rules"],chosen|{"installed"}) == chosen:
                return candidate
    return ()


def issue(db, case, contract, signed_id):
    """Automatic entry: solve the largest legal interlock group and really submit it.

    The Boolean optimum from `classical` (maximal action count, ties broken by
    action-id sequence) is only a proposal. `activate` still derives every
    action wave-by-wave from the real installed root receipt, so a group held
    up only by a rootless cycle retreats and nothing is written; only a fully
    grounded group is committed under `signed_id` with its wave credentials.
    """
    signals = {row["action"] for row in case["rules"]}
    if len(signals) > MAX_ACTIONS or len(case["rules"]) > MAX_RULES:
        return {"decision":"case_too_large", "actions":[]}
    return activate(db, case, contract, classical(case, contract), signed_id)
