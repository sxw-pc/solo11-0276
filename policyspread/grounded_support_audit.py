"""Prove whether the exact same action group has a reachable supporting rule."""
from copy import deepcopy
import json

from .grounded_actions import activate, classical, derive, triggered
from .grounded_actions_audit import FIXTURES, audit, install_evidence
from .store import connect, one


def support_transition():
    case = json.loads((FIXTURES/"grounded-actions.json").read_text())
    prod = case["authorizations"]["production"]
    db = connect(":memory:")
    try:
        assert install_evidence(db,"installed")["decision"] == "domain_effective"
        proposed = set(classical(case,prod))
        assert proposed == {"check","link","relay","rotate","water"}
        assert "balance" not in proposed and "seal" not in proposed
        assert triggered(case["rules"],proposed|{"installed"}) == proposed
        derived, original_waves = derive(case["rules"],proposed,{"installed"})
        assert derived == {"check","rotate","water"}
        assert original_waves == [["water"],["check"],["rotate"]]
        without = activate(db,case,prod,proposed,"without")
        assert without == {"decision":"unfounded_actions","unsupported":["link","relay"],"actions":[]}
        assert one(db,"SELECT name FROM sqlite_master WHERE name='maintenance_commits'") is None

        changed = deepcopy(case)
        rule = next(row for row in changed["rules"] if row["action"] == "link" and row["needs"] == ["balance"])
        rule["needs"] = ["rotate"]
        assert triggered(changed["rules"],proposed|{"installed"}) == proposed
        enabled, new_waves = derive(changed["rules"],proposed,{"installed"})
        assert enabled == proposed and new_waves == original_waves+[["link"],["relay"]]
        with_support = activate(db,changed,prod,proposed,"with")
        assert with_support == {"decision":"actions_committed","actions":sorted(proposed),"grounding":new_waves}
        assert json.loads(one(db,"SELECT body FROM maintenance_commits WHERE id='with'")["body"]) == with_support
        return {"proposed":sorted(proposed),"balance_present":False,"seal_present":False,
                "before":{"link_external_support":"balance","waves":original_waves,"receipt":without},
                "after":{"link_external_support":"rotate","waves":new_waves,"receipt":with_support}}
    finally:
        db.close()


if __name__ == "__main__":
    print(json.dumps({"contracts":audit(),"support":support_transition()},sort_keys=True))
