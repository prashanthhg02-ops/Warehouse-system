const $ = (selector) => document.querySelector(selector);
let products = [];
let locations = [];
let toastTimer;

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}

function showToast(message, isError = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
}

function cell(row, text, className = "") {
  const element = document.createElement("td");
  element.textContent = text;
  if (className) element.className = className;
  row.append(element);
  return element;
}

function renderProducts() {
  const body = $("#products-body");
  const query = $("#search").value.trim().toLowerCase();
  body.replaceChildren();
  const visible = products.filter((product) =>
    `${product.name} ${product.sku} ${product.category}`.toLowerCase().includes(query)
  );
  for (const product of visible) {
    const row = document.createElement("tr");
    const name = cell(row, product.name, "product-name");
    if (product.category) {
      const category = document.createElement("small");
      category.className = "muted-cell";
      category.textContent = product.category;
      name.append(document.createElement("br"), category);
    }
    cell(row, product.sku, "sku");
    cell(row, product.location);
    const stock = cell(row, String(product.quantity));
    const badge = document.createElement("span");
    badge.className = `stock-badge${product.quantity <= product.min_stock ? " low" : ""}`;
    badge.textContent = product.quantity <= product.min_stock ? "Low" : "In stock";
    stock.append(document.createTextNode(" "), badge);
    cell(row, String(product.min_stock));
    const actions = cell(row, "");
    const edit = document.createElement("button");
    edit.className = "table-action";
    edit.type = "button";
    edit.textContent = "Edit";
    edit.addEventListener("click", () => editProduct(product));
    actions.append(edit);
    body.append(row);
  }
  $("#empty-products").style.display = visible.length ? "none" : "block";
  renderMovementOptions();
}

function renderLocations() {
  const list = $("#locations-list");
  const select = $("#product-location");
  list.replaceChildren();
  select.replaceChildren();
  for (const location of locations) {
    const item = document.createElement("li");
    item.textContent = location.name;
    list.append(item);
    const option = document.createElement("option");
    option.value = location.id;
    option.textContent = location.name;
    select.append(option);
  }
}

function renderMovementOptions() {
  const select = $("#movement-product");
  const selected = select.value;
  select.replaceChildren();
  for (const product of products) {
    const option = document.createElement("option");
    option.value = product.id;
    option.textContent = `${product.name} (${product.sku}) - ${product.quantity} in stock`;
    select.append(option);
  }
  if (products.some((product) => String(product.id) === selected)) select.value = selected;
  select.disabled = products.length === 0;
}

function renderMovements(movements) {
  const body = $("#movements-body");
  body.replaceChildren();
  for (const movement of movements) {
    const row = document.createElement("tr");
    cell(row, movement.product, "product-name");
    cell(row, movement.sku, "sku");
    const kind = cell(row, "");
    const badge = document.createElement("span");
    badge.className = `movement-badge ${movement.kind}`;
    badge.textContent = movement.kind === "receive" ? "Received" : "Dispatched";
    kind.append(badge);
    cell(row, String(movement.quantity));
    cell(row, movement.note || "—", "muted-cell");
    const date = new Date(`${movement.occurred_at.replace(" ", "T")}Z`);
    cell(row, Number.isNaN(date.getTime()) ? movement.occurred_at : date.toLocaleString(), "muted-cell");
    body.append(row);
  }
  $("#empty-movements").style.display = movements.length ? "none" : "block";
}

async function refresh() {
  const [summary, productData, locationData, movementData] = await Promise.all([
    request("/api/summary"),
    request("/api/products"),
    request("/api/locations"),
    request("/api/movements"),
  ]);
  products = productData;
  locations = locationData;
  $("#product-count").textContent = summary.product_count.toLocaleString();
  $("#units-count").textContent = summary.units_in_stock.toLocaleString();
  $("#low-stock-count").textContent = summary.low_stock_count.toLocaleString();
  renderLocations();
  renderProducts();
  renderMovements(movementData);
}

function editProduct(product) {
  $("#product-id").value = product.id;
  $("#product-name").value = product.name;
  $("#product-sku").value = product.sku;
  $("#product-category").value = product.category;
  $("#product-location").value = product.location_id;
  $("#product-min").value = product.min_stock;
  $("#product-form-title").textContent = "Edit product";
  $("#product-submit").textContent = "Save changes";
  $("#product-cancel").classList.remove("hidden");
  $("#product-name").focus();
}

function resetProductForm() {
  $("#product-form").reset();
  $("#product-id").value = "";
  $("#product-form-title").textContent = "Add a product";
  $("#product-submit").textContent = "Add product";
  $("#product-cancel").classList.add("hidden");
}

$("#product-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const id = $("#product-id").value;
  const button = $("#product-submit");
  button.disabled = true;
  try {
    await request(id ? `/api/products/${id}` : "/api/products", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify({
        name: $("#product-name").value,
        sku: $("#product-sku").value,
        category: $("#product-category").value,
        location_id: Number($("#product-location").value),
        min_stock: Number($("#product-min").value),
      }),
    });
    resetProductForm();
    await refresh();
    showToast(id ? "Product updated" : "Product added");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("#product-cancel").addEventListener("click", resetProductForm);
$("#search").addEventListener("input", renderProducts);

$("#movement-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true;
  try {
    await request("/api/movements", {
      method: "POST",
      body: JSON.stringify({
        product_id: Number($("#movement-product").value),
        kind: $("#movement-kind").value,
        quantity: Number($("#movement-quantity").value),
        note: $("#movement-note").value,
      }),
    });
    event.currentTarget.reset();
    await refresh();
    showToast("Stock movement recorded");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    button.disabled = false;
  }
});

$("#location-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await request("/api/locations", {
      method: "POST",
      body: JSON.stringify({ name: $("#location-name").value }),
    });
    event.currentTarget.reset();
    await refresh();
    showToast("Location added");
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#today").textContent = new Date().toLocaleDateString(undefined, {
  weekday: "short", year: "numeric", month: "short", day: "numeric",
});
refresh().catch((error) => showToast(`Could not load warehouse data: ${error.message}`, true));
