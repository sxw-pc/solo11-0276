import unittest
from policyspread.ack_codes_audit import audit


class AckCodeTests(unittest.TestCase):
    def test_mounted_labels_are_real_and_authorization_specific(self):
        proof = audit()
        self.assertEqual(proof["signed"]["day"]["decoded"]["ad"]["02"], "ack-d")
        self.assertEqual(proof["signed"]["night"]["decoded"]["ad"]["03"], "ack-d")
        self.assertEqual(proof["local"]["day"]["mount"]["label"], 4)
        self.assertEqual(proof["cross"]["cabinet"], "dh")
        self.assertEqual(proof["revoked"]["decoded"], {})
