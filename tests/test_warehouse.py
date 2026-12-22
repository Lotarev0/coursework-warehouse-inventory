import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from warehouse import Warehouse, quantity


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / 'warehouse.sqlite3'
        self.store = Warehouse(self.database)

    def tearDown(self):
        if self.store is not None:
            self.store.close()
        self.temp.cleanup()

    def add_product(self, unit='шт'):
        self.store.save_product('DEMO-001', 'Демонстрационный товар', unit)
        return self.store.products()[0][0]

    def test_receipt_issue_transfer_and_persistence(self):
        product = self.add_product()
        self.store.post('Приход', product, '10', destination=1)
        self.store.post('Расход', product, '3', source=1)
        self.store.post('Перемещение', product, '2', source=1, destination=2)

        self.assertEqual(self.store.balance(product, 1), 5000)
        self.assertEqual(self.store.balance(product, 2), 2000)
        self.assertEqual(len(self.store.journal()), 3)

        self.store.close()
        self.store = Warehouse(self.database)
        self.assertEqual(self.store.balance(product, 1), 5000)
        self.assertEqual(self.store.balance(product, 2), 2000)
        self.assertEqual(len(self.store.journal()), 3)

    def test_insufficient_stock_does_not_change_balance_or_journal(self):
        product = self.add_product()
        self.store.post('Приход', product, '1', destination=1)
        with self.assertRaises(ValueError):
            self.store.post('Расход', product, '2', source=1)
        self.assertEqual(self.store.balance(product, 1), 1000)
        self.assertEqual(len(self.store.journal()), 1)

    def test_quantity_precision_is_limited_to_thousandths(self):
        self.assertEqual(quantity('1,125'), 1125)
        with self.assertRaises(ValueError):
            quantity('0,0001')

    def test_piece_items_reject_fractional_amounts(self):
        product = self.add_product('шт')
        with self.assertRaises(ValueError):
            self.store.post('Приход', product, '1.5', destination=1)
        self.assertEqual(self.store.balance(product, 1), 0)


if __name__ == '__main__':
    unittest.main()
