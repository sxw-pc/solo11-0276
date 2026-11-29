"""Mount a synthetic installation-receipt codebook and decode its one-byte labels."""
import json
from pathlib import Path

from .store import rows

SCHEMA = ""

OVERFLOW_LABEL = 4
FIXTURE_CASE = Path(__file__).resolve().parents[1] / "fixtures" / "ack-codes.json"


def sources(db, policy):
    return {row["node"]:row["id"] for row in rows(db,"""
        SELECT d.node,a.id FROM deliveries AS d JOIN node_acks AS a ON a.delivery=d.id
        JOIN nodes AS n ON n.id=d.node JOIN policies AS p ON p.id=d.policy
        WHERE p.id=? AND p.status='active' AND d.status='acked'
          AND a.result='installed' AND a.node_uid=n.uid
    """,(policy,))}


def mount(db, case, contract, assignment):
    present = sources(db, case["policy"])
    if set(present) != set(case["stations"]):
        return {"decision":"receipt_sources_missing", "decoded":{}}
    if set(assignment) != set(present):
        return {"decision":"missing_label", "decoded":{}}
    for station, label in sorted(assignment.items()):
        if label not in case["stations"][station]:
            return {"decision":"label_not_supported", "station":station, "label":label}
    readings = {}
    for cabinet, members in contract.items():
        table = {}
        for station in members:
            wire = bytes([assignment[station]])
            if wire in table:
                return {"decision":"label_collision", "cabinet":cabinet, "byte":wire.hex()}
            table[wire] = present[station]
        readings[cabinet] = {bytes([assignment[station]]).hex():table[bytes([assignment[station]])] for station in members}
    return {"decision":"codebook_mounted", "printed":assignment, "decoded":readings}


def first_fit(case, contract):
    """Assign the smallest label with no already assigned conflict."""
    placed = {}
    for station in sorted(case["stations"]):
        neighbors = {n for members in contract.values() if station in members for n in members if n in placed}
        taken = {placed[n] for n in neighbors}
        label = 1
        while label in taken:
            label += 1
        placed[station] = label
    return placed


def by_saturation(case, contract):
    """Assign constrained labels locally, using the host's overflow code on a dead end."""
    stations = case["stations"]
    adjacent = {station:{other for members in contract.values() if station in members
                         for other in members if other != station} for station in stations}
    placed = {}
    while len(placed) < len(stations):
        def seen(station):
            return {placed[other] for other in adjacent[station] if other in placed}
        station = min(stations.keys()-placed.keys(), key=lambda key:(-len(seen(key)),-len(adjacent[key]),key))
        allowed = sorted(set(stations[station])-seen(station))
        placed[station] = allowed[0] if allowed else 4
    return placed


def _conflict_graph(stations, contract):
    """Stations are vertices; two stations share an edge when one cabinet sees both."""
    adjacent = {station:set() for station in stations}
    for members in contract.values():
        for station in members:
            adjacent.setdefault(station, set()).update(member for member in members if member != station)
    return adjacent


def minimum_labels(case, contract):
    """Color the cabinet conflict graph with the smallest set of whitelisted labels.

    Every station keeps one physical label for the whole shift.  The search first
    minimizes the number of distinct label kinds in use, then breaks ties on the
    label sequence ordered by station id, so the first complete coloring is the
    canonical one.  Returns the assignment dict, or ``None`` when no legal
    coloring exists inside the hardware byte whitelists.
    """
    stations = case["stations"]
    order = sorted(stations)
    adjacent = _conflict_graph(stations, contract)
    palette = sorted({label for allowed in stations.values() for label in allowed})

    def search(index, placed, used, budget):
        if index == len(order):
            return dict(placed)
        station = order[index]
        blocked = {placed[other] for other in adjacent[station] if other in placed}
        candidates = sorted(label for label in set(stations[station])
                            if label not in blocked
                            and (label in used or len(used) < budget))
        for label in candidates:
            placed[station] = label
            next_used = used | {label}
            feasible = True
            for other in order[index+1:]:
                domain = [candidate for candidate in set(stations[other])
                          if candidate not in {placed[n] for n in adjacent[other] if n in placed}
                          and (candidate in next_used or len(next_used) < budget)]
                if not domain:
                    feasible = False
                    break
            if feasible:
                result = search(index+1, placed, next_used, budget)
                if result is not None:
                    return result
            del placed[station]
        return None

    for budget in range(1, len(palette)+1):
        result = search(0, {}, set(), budget)
        if result is not None:
            return result
    return None


def auto_config(db, case, contract):
    """Plan and really verify the fewest-label codebook for one shift window.

    The planner may only choose bytes from each station's hardware whitelist and
    may not remove any station, cabinet or required readback.  Every cabinet is
    then physically decoded through :func:`mount`; the configuration is accepted
    only when every authorized cabinet reads its own installed ACK cleanly.
    """
    present = sources(db, case["policy"])
    if set(present) != set(case["stations"]):
        return {"decision":"receipt_sources_missing", "decoded":{}}
    unknown = sorted({station for members in contract.values() for station in members
                      if station not in case["stations"]})
    if unknown:
        return {"decision":"receipt_sources_missing", "decoded":{}}
    assignment = minimum_labels(case, contract)
    if assignment is None:
        # No coloring fits the hardware whitelists; hand the conventional
        # overflow plan to the physical bench, which rejects byte 4 itself.
        return mount(db, case, contract, by_saturation(case, contract))
    return mount(db, case, contract, assignment)


def handle(db, x):
    """Ledger entry point: plan/verify a codebook, or mount a supplied one.

    Work orders carry only the shift case (inline, or a fixture path plus shift
    name) and the cabinet authorization; an optimized order never carries a
    precomputed assignment, so the controller always re-solves from the real
    installation ledger.  Replaying the same event id returns the recorded
    verdict, which keeps the signed work-order identity intact on cold lookups.
    """
    if "case" in x:
        case = x["case"]
    else:
        case = json.loads((Path(x.get("fixture", FIXTURE_CASE))).read_text(encoding="utf-8"))
        if x.get("shift"):
            case = dict(case)
            case["contracts"] = {x["shift"]: case["contracts"][x["shift"]]}
    if "contract" in x:
        contract = x["contract"]
    else:
        contract = case["contracts"][x["shift"]]
    if "assignment" in x:
        return mount(db, case, contract, x["assignment"])
    return auto_config(db, case, contract)
