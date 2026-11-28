import json
from pathlib import Path
import unittest

from reference_replay import FIRST, LAST, RECIPIENTS, prepare_fixture


ROOT = Path(__file__).resolve().parent


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.recording = json.loads((ROOT / "testnet-fixture.json").read_text())
        self.evidence = json.loads((ROOT / "testnet-result.json").read_text())["evidence"]

    def test_saved_histories(self):
        addresses, transactions = prepare_fixture(self.recording, self.evidence)
        active, empty = RECIPIENTS.values()
        self.assertEqual(len(addresses[active]), LAST - FIRST + 1)
        self.assertEqual(addresses[empty], [])
        self.assertEqual(len(transactions), LAST - FIRST + 1)

    def test_interior_transaction_id_matches_body(self):
        self.recording["blocks"][12]["coinbase_txid"] = "00" * 32
        with self.assertRaisesRegex(ValueError, "transaction ID"):
            prepare_fixture(self.recording, self.evidence)

    def test_range_and_rpc_match_saved_evidence(self):
        for field in ("first_height", "last_height", "contiguous_linked_blocks", "method"):
            with self.subTest(field=field):
                changed = dict(self.evidence, **{field: None})
                with self.assertRaisesRegex(ValueError, "method and block range"):
                    prepare_fixture(self.recording, changed)

    def test_boundary_lookup_matches_history(self):
        self.recording["boundary_lookups"][0]["hex"] = ""
        with self.assertRaisesRegex(ValueError, "boundary"):
            prepare_fixture(self.recording, self.evidence)

    def test_all_four_evidence_rows_are_present(self):
        self.evidence["cases"][1] = self.evidence["cases"][0]
        with self.assertRaisesRegex(ValueError, "four address and range pairs"):
            prepare_fixture(self.recording, self.evidence)
