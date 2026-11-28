"""Assert actual maintained interlocks, active receipts, and the false fixed point."""
import json
from pathlib import Path

from .grounded_actions import activate, classical
from .store import connect, one, run

FIXTURES = Path(__file__).resolve().parents[1]/"fixtures"
PRODUCTION = ["check","rotate","water"]
RESERVE = ["balance","link","park","relay","seal"]


def install_evidence(db, result):
    for event in json.loads((FIXTURES/"policy_normal.json").read_text()):
        run(db,"policy",event)
    for event in json.loads((FIXTURES/"delivery_normal.json").read_text()):
        run(db,"delivery",{**event,"result":result} if event["event_id"] == "a2" else event)
    return run(db,"effective",{"event_id":"assess-installed","op":"assess","id":"case-p1","policy":"p1",
                               "domain":"A","at":30,"receipt":"receipt-installed"})


def audit():
    case = json.loads((FIXTURES/"grounded-actions.json").read_text())
    prod,reserve = (case["authorizations"][key] for key in ("production","reserve"))
    db, changed = connect(":memory:"), connect(":memory:")
    try:
        assert install_evidence(db,"installed") == {"decision":"domain_effective","missing":[]}
        straight = activate(db,case,prod,PRODUCTION,"p")
        assert straight == {"decision":"actions_committed","actions":PRODUCTION,
                            "grounding":[["water"],["check"],["rotate"]]}
        backup = activate(db,case,reserve,RESERVE,"r")
        assert backup == {"decision":"actions_committed","actions":RESERVE,
                          "grounding":[["park"],["seal"],["balance"],["link"],["relay"]]}
        assert json.loads(one(db,"SELECT body FROM maintenance_commits WHERE id='p'")["body"]) == straight
        assert json.loads(one(db,"SELECT body FROM maintenance_commits WHERE id='r'")["body"]) == backup
        proposal = classical(case,prod)
        assert proposal == ("check","link","relay","rotate","water")
        refused = activate(db,case,prod,proposal,"no")
        assert refused == {"decision":"unfounded_actions","unsupported":["link","relay"],"actions":[]}
        assert one(db,"SELECT body FROM maintenance_commits WHERE id='no'") is None
        assert install_evidence(changed,"rejected") == {"decision":"domain_partial","missing":["n2"]}
        no_receipt = activate(changed,case,prod,PRODUCTION,"p")
        assert no_receipt == {"decision":"domain_not_effective","actions":[]}
        return {"production":straight,"reserve":backup,"classical":{"proposal":proposal,"rejected":refused},
                "changed_ack":no_receipt}
    finally:
        db.close()
        changed.close()


if __name__ == "__main__":
    print(json.dumps(audit(),sort_keys=True))
