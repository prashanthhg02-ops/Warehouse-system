import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).parent
DATABASE = ROOT / "warehouse.db"
WEB_ROOT = ROOT / "web"


class WarehouseDB:
    def __init__(self, path=DATABASE):
        self.path = str(path)
        self.initialize()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS locations (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE
                );
                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY,
                    sku TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT '',
                    location_id INTEGER NOT NULL REFERENCES locations(id),
                    quantity INTEGER NOT NULL DEFAULT 0 CHECK (quantity >= 0),
                    min_stock INTEGER NOT NULL DEFAULT 0 CHECK (min_stock >= 0),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS movements (
                    id INTEGER PRIMARY KEY,
                    product_id INTEGER NOT NULL REFERENCES products(id),
                    kind TEXT NOT NULL CHECK (kind IN ('receive', 'dispatch')),
                    quantity INTEGER NOT NULL CHECK (quantity > 0),
                    note TEXT NOT NULL DEFAULT '',
                    occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO locations (name) VALUES (?)",
                ("Main Warehouse",),
            )

    def summary(self):
        with self.connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS product_count,
                       COALESCE(SUM(quantity), 0) AS units_in_stock,
                       COALESCE(SUM(CASE WHEN quantity <= min_stock THEN 1 ELSE 0 END), 0) AS low_stock_count
                FROM products
                """
            ).fetchone()
            return dict(row)

    def locations(self):
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT id, name FROM locations ORDER BY name"
            )]

    def products(self):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT p.id, p.sku, p.name, p.category, p.location_id,
                       l.name AS location, p.quantity, p.min_stock
                FROM products AS p
                JOIN locations AS l ON l.id = p.location_id
                ORDER BY p.name COLLATE NOCASE
                """
            )
            return [dict(row) for row in rows]

    def movements(self):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT m.id, m.kind, m.quantity, m.note, m.occurred_at,
                       p.sku, p.name AS product
                FROM movements AS m
                JOIN products AS p ON p.id = m.product_id
                ORDER BY m.id DESC
                LIMIT 100
                """
            )
            return [dict(row) for row in rows]

    def add_product(self, sku, name, category, location_id, min_stock):
        with self.connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO products (sku, name, category, location_id, min_stock)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sku, name, category, location_id, min_stock),
            )
            return cursor.lastrowid

    def update_product(self, product_id, sku, name, category, location_id, min_stock):
        with self.connect() as connection:
            cursor = connection.execute(
                """
                UPDATE products
                SET sku = ?, name = ?, category = ?, location_id = ?, min_stock = ?
                WHERE id = ?
                """,
                (sku, name, category, location_id, min_stock, product_id),
            )
            if cursor.rowcount == 0:
                raise LookupError("Product not found")

    def add_location(self, name):
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT INTO locations (name) VALUES (?)", (name,)
            )
            return cursor.lastrowid

    def add_movement(self, product_id, kind, quantity, note):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            product = connection.execute(
                "SELECT quantity FROM products WHERE id = ?", (product_id,)
            ).fetchone()
            if product is None:
                raise LookupError("Product not found")
            new_quantity = product["quantity"] + quantity if kind == "receive" else product["quantity"] - quantity
            if new_quantity < 0:
                raise ValueError("Dispatch quantity exceeds available stock")
            connection.execute(
                "UPDATE products SET quantity = ? WHERE id = ?",
                (new_quantity, product_id),
            )
            connection.execute(
                """
                INSERT INTO movements (product_id, kind, quantity, note)
                VALUES (?, ?, ?, ?)
                """,
                (product_id, kind, quantity, note),
            )


def required_text(value, field, maximum=120):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    value = value.strip()
    if len(value) > maximum:
        raise ValueError(f"{field} must be {maximum} characters or fewer")
    return value


def optional_text(value, field, maximum=120):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text")
    value = value.strip()
    if len(value) > maximum:
        raise ValueError(f"{field} must be {maximum} characters or fewer")
    return value


def non_negative_integer(value, field):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative whole number")
    return value


def positive_integer(value, field):
    number = non_negative_integer(value, field)
    if number == 0:
        raise ValueError(f"{field} must be greater than zero")
    return number


class WarehouseHandler(BaseHTTPRequestHandler):
    database = None

    def __init__(self, *args, **kwargs):
        if self.__class__.database is None:
            self.__class__.database = WarehouseDB()
        super().__init__(*args, **kwargs)

    def send_json(self, payload, status=200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Invalid request body length") from error
        if length <= 0 or length > 16_384:
            raise ValueError("Request body must be between 1 and 16384 bytes")
        try:
            payload = json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError("Request body must contain valid JSON") from error
        if not isinstance(payload, dict):
            raise ValueError("Request body must be a JSON object")
        return payload

    def do_GET(self):
        path = urlparse(self.path).path
        routes = {
            "/api/summary": self.database.summary,
            "/api/products": self.database.products,
            "/api/locations": self.database.locations,
            "/api/movements": self.database.movements,
        }
        if path in routes:
            self.send_json(routes[path]())
            return
        assets = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        }
        if path not in assets:
            self.send_json({"error": "Not found"}, 404)
            return
        filename, content_type = assets[path]
        body = (WEB_ROOT / filename).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            payload = self.read_json()
            if path == "/api/products":
                product_id = self.database.add_product(
                    required_text(payload.get("sku"), "SKU", 60),
                    required_text(payload.get("name"), "Product name"),
                    optional_text(payload.get("category", ""), "Category"),
                    positive_integer(payload.get("location_id"), "Location"),
                    non_negative_integer(payload.get("min_stock", 0), "Minimum stock"),
                )
                self.send_json({"id": product_id}, 201)
            elif path == "/api/locations":
                location_id = self.database.add_location(
                    required_text(payload.get("name"), "Location name")
                )
                self.send_json({"id": location_id}, 201)
            elif path == "/api/movements":
                kind = payload.get("kind")
                if kind not in ("receive", "dispatch"):
                    raise ValueError("Movement type must be receive or dispatch")
                note = payload.get("note", "")
                if not isinstance(note, str) or len(note) > 250:
                    raise ValueError("Note must be 250 characters or fewer")
                self.database.add_movement(
                    positive_integer(payload.get("product_id"), "Product"),
                    kind,
                    positive_integer(payload.get("quantity"), "Quantity"),
                    optional_text(note, "Note", 250),
                )
                self.send_json({"ok": True}, 201)
            else:
                self.send_json({"error": "Not found"}, 404)
        except ValueError as error:
            self.send_json({"error": str(error)}, 400)
        except LookupError as error:
            self.send_json({"error": str(error)}, 404)
        except sqlite3.IntegrityError:
            message = "SKU or location already exists, or the selected location is invalid"
            self.send_json({"error": message}, 409)

    def do_PUT(self):
        path = urlparse(self.path).path
        prefix = "/api/products/"
        if not path.startswith(prefix) or not path[len(prefix):].isdigit():
            self.send_json({"error": "Not found"}, 404)
            return
        try:
            payload = self.read_json()
            self.database.update_product(
                int(path[len(prefix):]),
                required_text(payload.get("sku"), "SKU", 60),
                required_text(payload.get("name"), "Product name"),
                optional_text(payload.get("category", ""), "Category"),
                positive_integer(payload.get("location_id"), "Location"),
                non_negative_integer(payload.get("min_stock", 0), "Minimum stock"),
            )
            self.send_json({"ok": True})
        except ValueError as error:
            self.send_json({"error": str(error)}, 400)
        except LookupError as error:
            self.send_json({"error": str(error)}, 404)
        except sqlite3.IntegrityError:
            self.send_json(
                {"error": "SKU already exists or the selected location is invalid"}, 409
            )

    def log_message(self, format_string, *args):
        print("%s - %s" % (self.address_string(), format_string % args))


if __name__ == "__main__":
    host = "127.0.0.1"
    port = 8000
    print(f"Warehouse system running at http://{host}:{port}")
    ThreadingHTTPServer((host, port), WarehouseHandler).serve_forever()
