"""Mount a synthetic installation-receipt codebook and decode its one-byte labels."""
from .store import rows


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
