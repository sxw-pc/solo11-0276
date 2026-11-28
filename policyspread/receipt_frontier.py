"""Sign domain decisions off the shortest honest prefix of the receipt reel.

The offline reel can only be read from the front, one receipt per UID, and
unread receipts stay unknown.  The signed count groups constrain the reel
jointly: a legal continuation is one shared installation fact that satisfies
every group at once, never an independent pick per group.  This desk reads
the smallest prefix after which all legal continuations of the suffix reach
the same main domain decision, grounds that decision in the real policy
court, and issues a cold-verifiable receipt.  A contradictory sign-off or a
read budget too small to settle the decision only earns a refusal.

Receipts are conditional on the signed count groups; the whole-reel entry
(``receipt_desk.complete``) remains the tail auditor that catches a reel
whose actual contents violate the groups.
"""
import hashlib
import itertools
import json

from .receipt_desk import court
from .receipt_manifest import Reel, validate_tail

MAX_UIDS = 48
MIN_BUNDLE_UIDS = 2
MAX_BUNDLE_UIDS = 6
CONTINUATION_CAP = 1024     # materialize at most this many legal continuations
REQUIRED_PATTERN_CAP = 12   # enumerate missing patterns while required <= this
COURT_CHECK_CAP = 256       # run the real court per continuation up to this
STEP_BUDGET = 1000000       # solver steps per query before "inconclusive"
LEASE_STARTS = 25           # mirrors the maintenance lease written by receipt_desk.court
LEASE_EXPIRES = 35


class Inconclusive(Exception):
    """The solver spent its step budget; the only safe answer is to refuse."""


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def journal_version(journal):
    """Version identity of the nodes, the signed count groups and the ordered reel."""
    body = {
        "at": journal["at"],
        "nodes": [[node["uid"], node["weight"]] for node in journal["nodes"]],
        "bundles": journal["bundles"],
        "receipts": [[piece["uid"], bool(piece["installed"])] for piece in journal["receipts"]],
    }
    return hashlib.sha256(_canon(body).encode("utf-8")).hexdigest()


def contract_version(contract):
    body = {
        "required": sorted(contract["required"]),
        "lease": bool(contract["lease"]),
        "limit": contract["limit"],
    }
    return hashlib.sha256(_canon(body).encode("utf-8")).hexdigest()


def _check_shape(journal, contract):
    if "at" not in journal:
        raise ValueError("journal carries no assessment time")
    nodes = journal["nodes"]
    if not nodes:
        raise ValueError("journal carries no nodes")
    if len(nodes) > MAX_UIDS:
        raise ValueError("frontier supports at most %d uids" % MAX_UIDS)
    uids = [node["uid"] for node in nodes]
    if len(set(uids)) != len(uids):
        raise ValueError("duplicate node uid")
    known = set(uids)
    for node in nodes:
        if not isinstance(node["weight"], int) or node["weight"] < 0:
            raise ValueError("node weight must be a non-negative integer")
    for bundle in journal["bundles"]:
        members = bundle["uids"]
        if not MIN_BUNDLE_UIDS <= len(members) <= MAX_BUNDLE_UIDS:
            raise ValueError("count groups must hold %d to %d uids"
                             % (MIN_BUNDLE_UIDS, MAX_BUNDLE_UIDS))
        if len(set(members)) != len(members):
            raise ValueError("count group repeats a uid")
        if not set(members) <= known:
            raise ValueError("count group names an unknown uid")
    seen = set()
    for piece in journal["receipts"]:
        if piece["uid"] not in known:
            raise ValueError("receipt names an unknown uid")
        if piece["uid"] in seen:
            raise ValueError("uid carries more than one receipt")
        seen.add(piece["uid"])
    if seen != known:
        raise ValueError("reel does not cover every uid")
    if not set(contract["required"]) <= known:
        raise ValueError("contract requires an unknown uid")
    if not isinstance(contract["limit"], int) or contract["limit"] < 0:
        raise ValueError("contract limit must be a non-negative integer")


class _Model:
    def __init__(self, journal, contract):
        self.order = [node["uid"] for node in journal["nodes"]]
        self.weights = {node["uid"]: node["weight"] for node in journal["nodes"]}
        self.total = sum(self.weights.values())
        required = set(contract["required"])
        self.required = [uid for uid in self.order if uid in required]
        self.lease_active = (bool(contract["lease"])
                             and LEASE_STARTS <= journal["at"] < LEASE_EXPIRES)
        self.bundles = journal["bundles"]

    def status(self, missing, covered):
        if not missing and 3 * covered >= 2 * self.total:
            return "domain_effective"
        return "domain_excepted" if self.lease_active else "domain_partial"


class _Search:
    """Exact DFS over the signed count groups with cardinality propagation."""

    def __init__(self, model, evidence):
        self.model = model
        self.base = dict(evidence)
        self.cons = []
        for bundle in model.bundles:
            fixed = sum(self.base[uid] for uid in bundle["uids"] if uid in self.base)
            open_uids = tuple(uid for uid in bundle["uids"] if uid not in self.base)
            self.cons.append((bundle["installed"] - fixed, open_uids))
        self.degree = {}
        for _, uids in self.cons:
            for uid in uids:
                self.degree[uid] = self.degree.get(uid, 0) + 1
        self.steps = 0

    def _propagate(self, assign, trail):
        dirty = True
        while dirty:
            dirty = False
            for target, uids in self.cons:
                got = 0
                free = []
                for uid in uids:
                    value = assign.get(uid)
                    if value is None:
                        free.append(uid)
                    else:
                        got += value
                if got > target or got + len(free) < target:
                    return False
                if not free:
                    continue
                if got == target:
                    for uid in free:
                        assign[uid] = 0
                        trail.append(uid)
                    dirty = True
                elif got + len(free) == target:
                    for uid in free:
                        assign[uid] = 1
                        trail.append(uid)
                    dirty = True
        return True

    def _weight_bounds(self, assign):
        """Sound lower/upper bounds on the final installed weight."""
        low = high = sum(self.model.weights[uid] for uid, value in assign.items() if value)
        packed = set()
        mentioned = set()
        for target, uids in self.cons:
            got = 0
            free = []
            for uid in uids:
                value = assign.get(uid)
                if value is None:
                    free.append(uid)
                else:
                    got += value
            weights = sorted(self.model.weights[uid] for uid in free)
            need = min(max(target - got, 0), len(weights))
            if need:
                high += sum(weights[len(weights) - need:])
            if need and packed.isdisjoint(free):
                low += sum(weights[:need])
                packed.update(free)
            mentioned.update(free)
        for uid in self.model.order:
            if uid not in assign and uid not in mentioned:
                high += self.model.weights[uid]
        return low, high

    def weight_bounds(self):
        return self._weight_bounds(dict(self.base))

    def _pick(self, assign):
        best = None
        best_degree = 0
        for _, uids in self.cons:
            for uid in uids:
                if uid not in assign and self.degree[uid] > best_degree:
                    best = uid
                    best_degree = self.degree[uid]
        if best is not None:
            return best
        for uid in self.model.order:
            if uid not in assign:
                return uid
        return None

    def _run(self, visit, assumptions, weight_floor):
        assign = dict(self.base)
        for uid, value in (assumptions or {}).items():
            if uid in assign and assign[uid] != value:
                return "conflict"
            assign[uid] = value
        self.steps = 0
        state = {"stop": False, "overflow": False}

        def dfs():
            if self.steps >= STEP_BUDGET:
                state["overflow"] = True
                return
            self.steps += 1
            trail = []
            ok = self._propagate(assign, trail)
            if ok and weight_floor and 3 * self._weight_bounds(assign)[1] < 2 * self.model.total:
                ok = False
            if ok:
                uid = self._pick(assign)
                if uid is None:
                    if visit(assign):
                        state["stop"] = True
                else:
                    for value in (1, 0):
                        assign[uid] = value
                        dfs()
                        del assign[uid]
                        if state["stop"] or state["overflow"]:
                            break
            for uid in trail:
                del assign[uid]

        dfs()
        if state["overflow"]:
            raise Inconclusive
        return "done"

    def _snapshot(self, assign):
        return {uid: assign[uid] for uid in self.model.order if uid not in self.base}

    def first(self, assumptions=None, weight_floor=False, leaf=None):
        """One legal continuation honouring the assumptions, or None."""
        found = []

        def visit(assign):
            if leaf is None or leaf(assign):
                found.append(self._snapshot(assign))
                return True
            return False

        if self._run(visit, assumptions, weight_floor) == "conflict":
            return None
        return found[0] if found else None

    def enumerate(self, cap):
        """Up to ``cap`` legal continuations; truncated flag when cut short."""
        sols = []

        def visit(assign):
            sols.append(self._snapshot(assign))
            return len(sols) >= cap

        try:
            self._run(visit, None, False)
        except Inconclusive:
            return [], True
        return sols, len(sols) >= cap


def _ineffective(model, assign):
    if any(not assign[uid] for uid in model.required):
        return True
    covered = sum(model.weights[uid] for uid, value in assign.items() if value)
    return 3 * covered < 2 * model.total


def _missing_options(search, model):
    if len(model.required) > REQUIRED_PATTERN_CAP:
        return None
    options = []
    for bits in itertools.product((0, 1), repeat=len(model.required)):
        if search.first(assumptions=dict(zip(model.required, bits))) is not None:
            options.append([uid for uid, bit in zip(model.required, bits) if not bit])
    return sorted(options)


def summarize(journal, contract, evidence):
    """Exact frontier summary of every legal continuation of the unread suffix.

    The summary only ever consults the signed count groups, the node weights
    and the already-read evidence; unread receipts are never peeked at.
    """
    model = _Model(journal, contract)
    search = _Search(model, evidence)
    sols, truncated = search.enumerate(CONTINUATION_CAP)
    summary = {
        "satisfiable": None, "stable": False, "conclusive": True, "decision": None,
        "truncated": truncated, "continuations": None, "decisions": None,
        "effective_possible": None, "ineffective_possible": None,
        "weight_range": None, "missing_options": None,
        "witness": None, "sols": None,
    }
    if not truncated:
        summary["satisfiable"] = bool(sols)
        summary["continuations"] = len(sols)
        summary["sols"] = sols
        if sols:
            histogram = {}
            options = set()
            low = high = None
            for sol in sols:
                full = {**evidence, **sol}
                covered = sum(model.weights[uid] for uid, value in full.items() if value)
                missing = [uid for uid in model.required if not full[uid]]
                decision = model.status(missing, covered)
                histogram[decision] = histogram.get(decision, 0) + 1
                options.add(tuple(missing))
                low = covered if low is None else min(low, covered)
                high = covered if high is None else max(high, covered)
            summary["decisions"] = histogram
            summary["weight_range"] = [low, high]
            summary["missing_options"] = [list(option) for option in sorted(options)]
            summary["effective_possible"] = "domain_effective" in histogram
            summary["ineffective_possible"] = any(decision != "domain_effective"
                                                  for decision in histogram)
            summary["witness"] = sols[0]
    else:
        try:
            witness = search.first()
            if witness is None:
                summary["satisfiable"] = False
            else:
                summary["satisfiable"] = True
                summary["witness"] = witness
                effective = search.first(assumptions={uid: 1 for uid in model.required},
                                         weight_floor=True)
                ineffective = search.first(leaf=lambda assign: _ineffective(model, assign))
                summary["effective_possible"] = effective is not None
                summary["ineffective_possible"] = ineffective is not None
                summary["weight_range"] = list(search.weight_bounds())
                summary["missing_options"] = _missing_options(search, model)
        except Inconclusive:
            summary["conclusive"] = False
            return summary
    if summary["satisfiable"]:
        effective = summary["effective_possible"]
        ineffective = summary["ineffective_possible"]
        summary["stable"] = effective != ineffective
        if effective and not ineffective:
            summary["decision"] = "domain_effective"
        elif ineffective and not effective:
            summary["decision"] = "domain_excepted" if model.lease_active else "domain_partial"
    return summary


def _seen_missing(journal, contract, evidence):
    model = _Model(journal, contract)
    return [uid for uid in model.required if evidence.get(uid) is False]


def _identity(journal, contract):
    return {
        "nodes": [[node["uid"], node["weight"]] for node in journal["nodes"]],
        "bundles": journal["bundles"],
        "version": {"journal": journal_version(journal), "contract": contract_version(contract)},
    }


def _sign(journal, contract, commands, reel, evidence, summary, limit):
    decision = summary["decision"]
    full = {**evidence, **summary["witness"]}
    if not validate_tail(journal, full):
        raise AssertionError("solver witness violates the signed count groups")
    grounding = court(commands, journal["nodes"], journal, contract, full)
    if grounding["decision"] != decision:
        raise AssertionError("frontier mirror disagrees with the domain court")
    sols = summary["sols"]
    if sols is not None and len(sols) <= COURT_CHECK_CAP:
        checked = {}
        for sol in sols:
            result = court(commands, journal["nodes"], journal, contract, {**evidence, **sol})
            checked[result["decision"]] = checked.get(result["decision"], 0) + 1
        if checked != summary["decisions"]:
            raise AssertionError("domain court disagrees with the frontier mirror")
        court_checked = "all"
    else:
        court_checked = "witness"
    return {
        "kind": "frontier_receipt",
        "decision": decision,
        "read": list(reel.read),
        "evidence": {uid: evidence[uid] for uid in reel.read},
        "limit": limit,
        **_identity(journal, contract),
        "missing_seen": _seen_missing(journal, contract, evidence),
        "missing_options": summary["missing_options"],
        "proof": {
            "continuations": summary["continuations"],
            "truncated": summary["truncated"],
            "decisions": summary["decisions"],
            "effective_possible": summary["effective_possible"],
            "ineffective_possible": summary["ineffective_possible"],
            "weight_range": summary["weight_range"],
            "lease_active": _Model(journal, contract).lease_active,
            "court_checked": court_checked,
            "court": grounding,
        },
    }


def _refusal(reason, journal, contract, reel, evidence, summary, limit):
    return {
        "kind": "frontier_refusal",
        "decision": reason,
        "read": list(reel.read),
        "evidence": {uid: evidence[uid] for uid in reel.read},
        "limit": limit,
        **_identity(journal, contract),
        "missing_seen": _seen_missing(journal, contract, evidence),
        "proof": {
            "satisfiable": summary["satisfiable"],
            "conclusive": summary["conclusive"],
            "stable": summary["stable"],
            "effective_possible": summary["effective_possible"],
            "ineffective_possible": summary["ineffective_possible"],
            "limit": limit,
        },
    }


def frontier(journal, contract, commands, limit=None):
    """Read the shortest prefix that settles the domain decision, then sign it.

    Only a proven-stable decision is signed: at least one legal continuation
    must exist and every legal continuation must reach the same main domain
    decision.  Otherwise the desk reads on, and past the read limit it only
    issues a refusal.
    """
    _check_shape(journal, contract)
    if limit is None:
        limit = contract["limit"]
    if not isinstance(limit, int) or limit < 0:
        raise ValueError("read limit must be a non-negative integer")
    reel = Reel(journal)
    evidence = {}
    while True:
        summary = summarize(journal, contract, evidence)
        if summary["satisfiable"] is False:
            return _refusal("invalid_manifest", journal, contract, reel, evidence, summary, limit)
        if summary["stable"]:
            return _sign(journal, contract, commands, reel, evidence, summary, limit)
        if len(reel.read) >= limit:
            return _refusal("reader_budget_exhausted", journal, contract, reel, evidence,
                            summary, limit)
        uid, installed = reel.next()
        evidence[uid] = installed


def verify(receipt, journal, contract, commands):
    """Cold-check a frontier receipt against the same ordered reel and sign-off.

    A discrepancy anywhere -- foreign reel, foreign sign-off, tampered
    evidence, unstable or unjustified decision -- means the receipt must not
    be reused: the report comes back unverified and carries no decision.
    """
    try:
        _check_shape(journal, contract)
    except ValueError as exc:
        return {"verified": False, "decision": None, "reasons": ["shape:" + str(exc)]}
    reasons = []
    if receipt.get("version") != {"journal": journal_version(journal),
                                  "contract": contract_version(contract)}:
        reasons.append("version_mismatch")
    identity = _identity(journal, contract)
    if receipt.get("nodes") != identity["nodes"]:
        reasons.append("nodes_mismatch")
    if receipt.get("bundles") != identity["bundles"]:
        reasons.append("bundles_mismatch")
    read = receipt.get("read")
    evidence = {}
    reel = Reel(journal)
    if not isinstance(read, list) or len(read) > len(journal["receipts"]):
        reasons.append("read_mismatch")
        read = None
    else:
        for _ in range(len(read)):
            uid, installed = reel.next()
            evidence[uid] = installed
        if reel.read != read:
            reasons.append("read_mismatch")
        if evidence != receipt.get("evidence"):
            reasons.append("evidence_mismatch")
    if reasons:
        return {"verified": False, "decision": None, "reasons": reasons}
    model = _Model(journal, contract)
    limit = receipt.get("limit", contract["limit"])
    summary = summarize(journal, contract, evidence)
    kind = receipt.get("kind")
    proof = receipt.get("proof", {})
    if kind == "frontier_receipt":
        if not isinstance(limit, int) or len(read) > limit:
            reasons.append("limit_mismatch")
        if summary["satisfiable"] is not True:
            reasons.append("manifest_unsatisfiable")
        if not summary["stable"]:
            reasons.append("decision_unstable")
        if summary["decision"] != receipt.get("decision"):
            reasons.append("decision_mismatch")
        expected = {
            "continuations": summary["continuations"],
            "truncated": summary["truncated"],
            "decisions": summary["decisions"],
            "effective_possible": summary["effective_possible"],
            "ineffective_possible": summary["ineffective_possible"],
            "weight_range": summary["weight_range"],
            "lease_active": model.lease_active,
        }
        for key, value in expected.items():
            if proof.get(key) != value:
                reasons.append("proof_mismatch:" + key)
        if receipt.get("missing_options") != summary["missing_options"]:
            reasons.append("proof_mismatch:missing_options")
        if receipt.get("missing_seen") != _seen_missing(journal, contract, evidence):
            reasons.append("proof_mismatch:missing_seen")
        if summary["satisfiable"] and summary["stable"]:
            sols = summary["sols"]
            if sols is not None and len(sols) <= COURT_CHECK_CAP:
                checked = {}
                for sol in sols:
                    result = court(commands, journal["nodes"], journal, contract,
                                   {**evidence, **sol})
                    checked[result["decision"]] = checked.get(result["decision"], 0) + 1
                if checked != proof.get("decisions"):
                    reasons.append("court_mismatch")
                court_checked = "all"
            else:
                court_checked = "witness"
            if proof.get("court_checked") != court_checked:
                reasons.append("proof_mismatch:court_checked")
            grounding = court(commands, journal["nodes"], journal, contract,
                              {**evidence, **summary["witness"]})
            if grounding != proof.get("court") or grounding["decision"] != receipt.get("decision"):
                reasons.append("court_mismatch")
    elif kind == "frontier_refusal":
        decision = receipt.get("decision")
        for key in ("satisfiable", "conclusive", "stable",
                    "effective_possible", "ineffective_possible"):
            if proof.get(key) != summary[key]:
                reasons.append("proof_mismatch:" + key)
        if decision == "invalid_manifest":
            if summary["satisfiable"] is not False:
                reasons.append("refusal_unjustified")
        elif decision == "reader_budget_exhausted":
            if summary["satisfiable"] is False or summary["stable"]:
                reasons.append("refusal_unjustified")
            if len(read) != limit:
                reasons.append("limit_mismatch")
        else:
            reasons.append("unknown_decision")
    else:
        reasons.append("unknown_kind")
    verified = not reasons
    return {"verified": verified,
            "decision": receipt.get("decision") if verified else None,
            "reasons": reasons}


def demo():
    from .receipt_desk import complete, individual_bound
    from .receipt_probe import load

    fixture, commands = load()
    journal = fixture["journal"]
    production = fixture["production"]
    duty = fixture["duty"]
    production_receipt = frontier(journal, production, commands)
    duty_receipt = frontier(journal, duty, commands)
    dropped = {**journal, "bundles": journal["bundles"][:-1]}
    low = {"gate": True, "bridge": True, "a": False, "b": True, "c": True, "d": False}
    low_reel = {**journal, "receipts": [{"uid": uid, "installed": installed}
                                        for uid, installed in low.items()]}
    low_without = {**low_reel, "bundles": journal["bundles"][:-1]}
    return {
        "production": {**production_receipt,
                       "verify": verify(production_receipt, journal, production, commands)},
        "duty": {**duty_receipt,
                 "verify": verify(duty_receipt, journal, duty, commands)},
        "ordinary_production": individual_bound(journal, production),
        "ordinary_duty": individual_bound(journal, duty),
        "dropped_last_rule": frontier(dropped, production, commands),
        "same_low_reel": {
            "with_all_rules": complete(low_reel, production, commands),
            "without_last_rule": complete(low_without, production, commands),
        },
    }


if __name__ == "__main__":
    print(json.dumps(demo(), sort_keys=True))
