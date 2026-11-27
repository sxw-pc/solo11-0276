"""Read a fixed-order synthetic installation reel with signed bundle counts."""


def validate_tail(journal, facts):
    return all(sum(facts[uid] for uid in rule["uids"]) == rule["installed"]
               for rule in journal["bundles"])


class Reel:
    def __init__(self, journal):
        self.journal = journal
        self.read = []

    def next(self):
        if len(self.read) == len(self.journal["receipts"]):
            raise StopIteration
        piece = self.journal["receipts"][len(self.read)]
        self.read.append(piece["uid"])
        return piece["uid"], piece["installed"]
