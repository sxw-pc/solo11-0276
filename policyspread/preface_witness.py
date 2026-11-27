"""Read a small output of the real domain court, not a generic proof solver."""
import json
from .receipt_probe import load, probe


def acceptance_tape():
    fixture, _ = load()
    weights = {row["uid"]:row["weight"] for row in fixture["journal"]["nodes"]}
    result = probe()
    production = result["certified"]["production"]
    duty = result["certified"]["duty"]
    # The signed alternatives install either a alone, or all of b/c/d.
    assert weights == {"gate":4,"bridge":2,"a":6,"b":2,"c":2,"d":2}
    assert weights["a"] == sum(weights[uid] for uid in "bcd") == 6
    assert production == {"decision":"domain_effective","read":["gate","bridge"],
                          "missing_options":[()]}
    assert duty["decision"] == "domain_excepted" and duty["read"] == []
    assert len(duty["missing_options"]) == 4
    assert all(("a" in entry) != ("b" in entry) for entry in duty["missing_options"])
    assert result["ordinary_production"]["bounds"] == [6,18]
    assert result["ordinary_duty"]["bounds"] == [6,18]
    return {"weights":weights,"production":production,"duty":duty,
            "ordinary_production":result["ordinary_production"],
            "ordinary_duty":result["ordinary_duty"],"same_low_reel":result["same_low_reel"]}


if __name__ == "__main__":
    print(json.dumps(acceptance_tape(),sort_keys=True))
