"""Execute the individual and complete policy court flows on named fixture reels."""
import json
from pathlib import Path
from .receipt_desk import complete, court, individual_bound
from .receipt_manifest import Reel, validate_tail

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "receipt-frontier.json"


def load():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    commands = json.loads(FIXTURE.with_name("path.json").read_text(encoding="utf-8"))[:4]
    return fixture, commands


def named_receipts(journal, production, duty, commands):
    """Rehearse the two hand-verified tail vectors from the six-node fixture."""
    expected = [{"uids":["a", other],"installed":1} for other in ("b","c","d")]
    if journal["bundles"] != expected:
        raise ValueError("named certificate only covers the registered manifest")
    reel = Reel(journal)
    prefix = dict(reel.next() for _ in range(2))
    tails = [{"a":a,"b":not a,"c":not a,"d":not a} for a in (False,True)]
    production_reads = []
    duty_reads = []
    for tail in tails:
        readable = {**prefix,**tail}
        if not validate_tail(journal, readable):
            raise ValueError("witness does not fulfill manifest")
        production_reads.append(court(commands,journal["nodes"],journal,production,readable))
        for gate in (False,True):
            for bridge in (False,True):
                duty_reads.append(court(commands,journal["nodes"],journal,duty,
                                  {"gate":gate,"bridge":bridge,**tail}))
    def signed(receipts, read):
        decisions = {receipt["decision"] for receipt in receipts}
        missing_options = sorted({tuple(receipt["missing"]) for receipt in receipts})
        if len(decisions) != 1:
            raise ValueError("named authorization changes across possible tails")
        return {"decision":decisions.pop(),"read":read,"missing_options":missing_options}
    return {"production":signed(production_reads,reel.read),"duty":signed(duty_reads,[])}


def probe():
    fixture, commands = load()
    source = fixture["journal"]
    production, duty = fixture["production"],fixture["duty"]
    cases = {"all_production": complete(source, production, commands),
             "all_duty": complete(source, duty, commands),
             "ordinary_production":individual_bound(source, production),
             "ordinary_duty": individual_bound(source, duty),
             "certified": named_receipts(source, production, duty, commands)}
    low = {"gate":True,"bridge":True,"a":False,"b":True,"c":True,"d":False}
    low_reel = {**source, "receipts": [{"uid":uid,"installed":installed} for uid,installed in low.items()]}
    low_without_last_rule = {**low_reel, "bundles":source["bundles"][:-1]}
    cases["same_low_reel"] = {"installed": [uid for uid,installed in low.items() if installed],
                              "with_all_rules": complete(low_reel, production, commands),
                              "without_last_rule": complete(low_without_last_rule, production, commands)}
    return cases


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
