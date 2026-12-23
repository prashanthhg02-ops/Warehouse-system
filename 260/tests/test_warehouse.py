import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import WarehouseDB, WarehouseHandler


class WarehouseDBTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = WarehouseDB(Path(self.temp_dir.name) / "test.db")
        self.location_id = self.database.locations()[0]["id"]
        self.product_id = self.database.add_product(
            "SKU-1", "Sample item", "General", self.location_id, 2
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_receipt_and_dispatch_update_stock_and_history(self):
        self.database.add_movement(self.product_id, "receive", 5, "Purchase order")
        self.database.add_movement(self.product_id, "dispatch", 2, "Customer order")

        self.assertEqual(self.database.products()[0]["quantity"], 3)
        self.assertEqual(self.database.summary()["units_in_stock"], 3)
        self.assertEqual([row["kind"] for row in self.database.movements()], ["dispatch", "receive"])

    def test_dispatch_cannot_make_stock_negative_or_record_history(self):
        with self.assertRaisesRegex(ValueError, "exceeds available stock"):
            self.database.add_movement(self.product_id, "dispatch", 1, "")

        self.assertEqual(self.database.products()[0]["quantity"], 0)
        self.assertEqual(self.database.movements(), [])

    def test_duplicate_sku_is_rejected(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.database.add_product("SKU-1", "Another item", "", self.location_id, 0)

    def test_http_api_records_receipts_and_rejects_excess_dispatch(self):
        handler = type(
            "TestWarehouseHandler",
            (WarehouseHandler,),
            {"database": self.database},
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        try:
            request = Request(
                f"{base_url}/api/movements",
                data=json.dumps({
                    "product_id": self.product_id,
                    "kind": "receive",
                    "quantity": 4,
                    "note": "Test receipt",
                }).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request) as response:
                self.assertEqual(response.status, 201)

            request = Request(
                f"{base_url}/api/movements",
                data=json.dumps({
                    "product_id": self.product_id,
                    "kind": "dispatch",
                    "quantity": 99,
                }).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as error:
                urlopen(request)
            self.assertEqual(error.exception.code, 400)
            error_body = error.exception.read()
            error.exception.close()
            self.assertIn(b"exceeds available stock", error_body)
            self.assertEqual(self.database.products()[0]["quantity"], 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
