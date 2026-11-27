"""Issue installation audit receipts through the existing local policy court."""
from .receipt_manifest import Reel, validate_tail
from .store import connect, run


def court(commands, nodes, board, contract, observed):
    db = connect(":memory:")
    try:
        for item in commands:
            run(db, item["command"], item["input"])
        for node in nodes:
            uid = node["uid"]
            run(db,"delivery",{"event_id":"node-"+uid,"op":"node","id":uid,"uid":uid,
                               "domain":"A","weight":node["weight"],
                               "required":uid in contract["required"],"status":"online"})
            if observed.get(uid):
                delivery = "d-"+uid
                run(db,"delivery",{"event_id":delivery,"op":"deliver","id":delivery,"node":uid,
                                   "policy":"p1","generation":1})
                run(db,"delivery",{"event_id":"a-"+uid,"op":"ack","id":"a-"+uid,"delivery":delivery,
                                   "node_uid":uid,"generation":1,"policy":"p1","digest":"dg1", "at":20,"result":"installed"})
        if contract["lease"]:
            run(db,"effective",{"event_id":"lease","op":"exception","id":"lease","policy":"p1","domain":"A",
                                "actor":"maintenance-desk","starts":25,"expires":35})
        return run(db,"effective",{"event_id":"audit","op":"assess","id":"audit","policy":"p1",
                                   "domain":"A","at":board["at"],"receipt":"signed-audit"})
    finally:
        db.close()


def complete(journal, contract, commands):
    reel = Reel(journal)
    evidence = dict(reel.next() for _ in range(len(journal["nodes"])))
    if not validate_tail(journal, evidence):
        return {"decision":"invalid_manifest", "read":reel.read}
    result = court(commands, journal["nodes"], journal, contract, evidence)
    return {**result, "read":reel.read}


def individual_bound(journal, contract):
    reel = Reel(journal)
    evidence = {}
    weights = {node["uid"]:node["weight"] for node in journal["nodes"]}
    total = sum(weights.values())
    limit = contract["limit"]
    required = set(contract["required"])
    while True:
        # Known individual receipts are certain; every unread UID is treated independently.
        minimum = sum(weights[uid] for uid,value in evidence.items() if value)
        maximum = minimum + sum(weights[uid] for uid in weights.keys() - evidence.keys())
        if 3 * minimum >= 2 * total and all(evidence.get(uid) for uid in required):
            return {"decision":"domain_effective","read":reel.read,"bounds":[minimum,maximum]}
        if required & {uid for uid,value in evidence.items() if not value} or 3 * maximum < 2 * total:
            return {"decision":"domain_excepted" if contract["lease"] else "domain_partial",
                    "read":reel.read,"bounds":[minimum,maximum]}
        if len(reel.read) == limit:
            return {"decision":"reader_budget_exhausted","read":reel.read,"bounds":[minimum,maximum]}
        uid, accepted = reel.next()
        evidence[uid] = accepted
