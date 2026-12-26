import tempfile
import unittest
from pathlib import Path

from billing import credit_wallet, get_balance, init_wallet, reserve_credits, settle_reservation


class WalletTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "wallet.sqlite3")
        init_wallet(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_credit_is_idempotent(self):
        self.assertEqual(credit_wallet(10, 100, "payment-1", db_path=self.db), 100)
        self.assertEqual(credit_wallet(10, 100, "payment-1", db_path=self.db), 100)
        self.assertEqual(get_balance(10, self.db), 100)

    def test_reserve_then_capture(self):
        credit_wallet(10, 100, "payment-1", db_path=self.db)
        reservation = reserve_credits(10, 30, self.db)
        self.assertEqual(get_balance(10, self.db), 70)
        self.assertEqual(settle_reservation(reservation, True, self.db), "captured")
        self.assertEqual(get_balance(10, self.db), 70)
        self.assertEqual(settle_reservation(reservation, True, self.db), "captured")

    def test_failure_refunds_once(self):
        credit_wallet(10, 100, "payment-1", db_path=self.db)
        reservation = reserve_credits(10, 30, self.db)
        self.assertEqual(settle_reservation(reservation, False, self.db), "refunded")
        self.assertEqual(settle_reservation(reservation, False, self.db), "refunded")
        self.assertEqual(get_balance(10, self.db), 100)

    def test_insufficient_balance(self):
        with self.assertRaisesRegex(ValueError, "insufficient credits"):
            reserve_credits(10, 1, self.db)


if __name__ == "__main__":
    unittest.main()
