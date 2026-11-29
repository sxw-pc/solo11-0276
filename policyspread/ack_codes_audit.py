"""Run original ACK creation, both real decoder boards and the exhausted codebook."""
import json
from pathlib import Path
from itertools import product

from .ack_codes import by_saturation, minimum_labels, mount, auto_config
from .store import connect, run


def audit():
    fixtures = Path(__file__).resolve().parents[1] / "fixtures"
    case = json.loads((fixtures/"ack-codes.json").read_text())
    day, night = (case["contracts"][mode] for mode in ("day","night"))
    db = connect(":memory:")
    try:
        for event in json.loads((fixtures/"policy_normal.json").read_text()):
            run(db,"policy",event)
        for station in case["stations"]:
            uid = "uid-"+station
            assert run(db,"delivery",{"event_id":"node-"+station,"op":"node","id":station,"uid":uid,
                                      "domain":"A","required":True,"status":"online"})["decision"] == "node_registered"
            assert run(db,"delivery",{"event_id":"send-"+station,"op":"deliver","id":"send-"+station,
                                      "node":station,"policy":"p1","generation":1})["decision"] == "delivery_sent"
            assert run(db,"delivery",{"event_id":"ack-"+station,"op":"ack","id":"ack-"+station,"delivery":"send-"+station,
                                      "node_uid":uid,"digest":"dg1","generation":1,"at":30,"result":"installed"})["decision"] == "node_acked"
        first_day = dict(zip("abcdefgh", (1,1,1,2,2,2,3,2), strict=True))
        first_night = dict(zip("abcdefgh", (1,1,1,3,2,2,1,2), strict=True))
        true_outputs, local, legal, auto_outputs = {}, {}, {}, {}
        for mode, contract, selected in (("day",day,first_day),("night",night,first_night)):
            signed = mount(db,case,contract,selected)
            assert signed["decision"] == "codebook_mounted"
            assert signed["printed"] == selected
            for cabinet, members in contract.items():
                assert signed["decoded"][cabinet] == {bytes([selected[k]]).hex():"ack-"+k for k in members}
            assert signed["decoded"]["ad"] == {
                "day":{"01":"ack-a","02":"ack-d"},"night":{"01":"ack-a","03":"ack-d"}
            }[mode]
            true_outputs[mode] = signed
            planned = minimum_labels(case,contract)
            assert planned == selected
            auto = auto_config(db,case,contract)
            assert auto["decision"] == "codebook_mounted"
            assert auto["printed"] == selected
            assert auto["decoded"] == signed["decoded"]
            for cabinet, members in contract.items():
                assert auto["decoded"][cabinet] == {bytes([selected[k]]).hex():"ack-"+k for k in members}
            auto_outputs[mode] = auto
            ordinary = by_saturation(case,contract)
            result = mount(db,case,contract,ordinary)
            assert list(ordinary) == {"day":list("gbdafceh"),"night":list("deahbgcf")}[mode]
            assert result == {"decision":"label_not_supported","station":{"day":"a","night":"b"}[mode],"label":4}
            local[mode] = {"assignment":ordinary,"order":list(ordinary),"mount":result}
            legal[mode] = [list(values) for values in product(*case["stations"].values())
                           if mount(db,case,contract,dict(zip("abcdefgh",values,strict=True)))["decision"] == "codebook_mounted"]
            minimum_kinds = min(len(set(values)) for values in legal[mode])
            assert len(set(auto["printed"].values())) == minimum_kinds
        assert legal == {"day":[[1,1,1,2,2,2,3,2]],"night":[[1,1,1,3,2,2,1,2],[1,1,3,3,2,2,1,2]]}
        cross = mount(db,case,night,first_day)
        assert cross == {"decision":"label_collision","cabinet":"dh","byte":"02"}
        assert run(db,"policy",{"event_id":"revoke","op":"revoke","id":"revoke","policy":"p1"})["decision"] == "policy_revoked"
        revoked = mount(db,case,day,first_day)
        assert revoked == {"decision":"receipt_sources_missing","decoded":{}}
        assert auto_config(db,case,day) == {"decision":"receipt_sources_missing","decoded":{}}
        return {"signed":true_outputs,"local":local,"all_legal":legal,"auto":auto_outputs,
                "cross":cross,"revoked":revoked}
    finally:
        db.close()


if __name__ == "__main__":
    print(json.dumps(audit(),sort_keys=True))
