# Warehouse-system
# Warehouse Inventory System

A lightweight warehouse inventory web app using Python's standard library and SQLite. Products, locations, stock movements, and activity history are stored in `warehouse.db` beside `app.py`.

## Run

From this directory, start the server:

```powershell
.\.venv\Scripts\python.exe app.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The default `Main Warehouse` location is created automatically. Add products, then record receipts or dispatches to change stock. Dispatches that exceed available stock are rejected.

## Test

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
