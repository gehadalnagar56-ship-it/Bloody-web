// Same key the hospital page writes to, so both pages share one request list.
const REQUESTS_KEY = "hospitalRequests";
const STOCK_KEY = "donationStock";
const PROFILE_KEY = "donationProfile";
const TYPES = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];
const LOW_LEVEL = 5;

const DEFAULT_PROFILE = { name: "Donation Center", phone: "", city: "", address: "" };

const STATUS_CLASS = {
  Pending: "bg-warning text-dark",
  Approved: "bg-success",
  Rejected: "bg-danger",
  Cancelled: "bg-secondary"
};

/* ---------- Storage ---------- */
function readJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch (e) { return fallback; }
}
function writeJSON(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); return true; }
  catch (e) { return false; }
}
const getRequests = () => readJSON(REQUESTS_KEY, []);
const getProfile = () => ({ ...DEFAULT_PROFILE, ...readJSON(PROFILE_KEY, {}) });

function getStock() {
  const saved = readJSON(STOCK_KEY, {});
  const stock = {};
  TYPES.forEach((t) => (stock[t] = Number.isInteger(saved[t]) ? saved[t] : 0));
  return stock;
}

/* ---------- Utilities ---------- */
function escapeHTML(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[c]));
}
function formatDate(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "-"
    : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}
const statusBadge = (s) => `<span class="badge ${STATUS_CLASS[s] || "bg-secondary"}">${escapeHTML(s)}</span>`;
const priorityCell = (p) => `<span class="priority-${String(p).toLowerCase()}">${escapeHTML(p)}</span>`;

function showTab(id) {
  const el = document.getElementById(id);
  if (el) bootstrap.Tab.getOrCreateInstance(el).show();
}

let toastTimer;
function showToast(message, type = "success") {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.className = `toast-message alert alert-${type} shadow show`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
}

/* ---------- Rendering ---------- */
function renderProfile() {
  const p = getProfile();
  document.querySelectorAll("[data-center-name]").forEach((el) => (el.textContent = p.name));
  document.querySelectorAll("[data-center-city]").forEach((el) => (el.textContent = p.city || "Not set"));
  document.querySelectorAll("[data-center-phone]").forEach((el) => (el.textContent = p.phone || "Not set"));

  document.getElementById("centerName").value = p.name;
  document.getElementById("centerPhone").value = p.phone;
  document.getElementById("centerCity").value = p.city;
  document.getElementById("centerAddress").value = p.address;
}

function renderStock() {
  const stock = getStock();

  document.getElementById("stockOverview").innerHTML = TYPES.map((t) => {
    const n = stock[t];
    const level = n === 0 ? "empty" : n <= LOW_LEVEL ? "low" : "";
    return `<div class="col"><div class="stock-tile ${level}"><span>${t}</span><strong>${n}</strong><small>units</small></div></div>`;
  }).join("");

  document.getElementById("stockInputs").innerHTML = TYPES.map((t) => `
    <div class="col">
      <label class="form-label fw-semibold" for="stock-${t}">${t}</label>
      <input class="form-control" id="stock-${t}" data-stock="${t}" type="number" min="0" max="9999" step="1" value="${stock[t]}">
    </div>`).join("");
}

function renderRequests() {
  const all = getRequests().sort((a, b) => new Date(b.receivedAt) - new Date(a.receivedAt));
  const count = (s) => all.filter((r) => r.status === s).length;

  document.getElementById("totalRequests").textContent = all.length;
  document.getElementById("pendingRequests").textContent = count("Pending");
  document.getElementById("approvedRequests").textContent = count("Approved");
  document.getElementById("rejectedRequests").textContent = count("Rejected");
  document.getElementById("pendingBadge").textContent = count("Pending");

  document.getElementById("homeRequests").innerHTML = all.length
    ? all.slice(0, 5).map((r) => `
        <tr>
          <td>${escapeHTML(r.hospital)}</td>
          <td>${escapeHTML(r.bloodType)}</td>
          <td>${escapeHTML(r.units)}</td>
          <td>${statusBadge(r.status)}</td>
        </tr>`).join("")
    : '<tr><td colspan="4" class="text-center text-secondary py-4">No requests yet.</td></tr>';

  const filter = document.getElementById("statusFilter").value;
  const shown = filter === "All" ? all : all.filter((r) => r.status === filter);

  document.getElementById("requestRows").innerHTML = shown.length
    ? shown.map((r) => `
        <tr>
          <td>${formatDate(r.receivedAt)}</td>
          <td>${escapeHTML(r.hospital)}</td>
          <td>${escapeHTML(r.phone || "-")}</td>
          <td>${escapeHTML(r.bloodType)}</td>
          <td>${escapeHTML(r.units)}</td>
          <td>${priorityCell(r.priority)}</td>
          <td>${statusBadge(r.status)}</td>
          <td>${r.status === "Pending"
            ? `<div class="action-group">
                 <button class="btn btn-success btn-sm" data-approve="${escapeHTML(r.id)}" type="button">Approve</button>
                 <button class="btn btn-outline-danger btn-sm" data-reject="${escapeHTML(r.id)}" type="button">Reject</button>
               </div>`
            : "-"}</td>
        </tr>`).join("")
    : '<tr><td colspan="8" class="text-center text-secondary py-4">No requests to show.</td></tr>';
}

function renderAll() {
  renderProfile();
  renderStock();
  renderRequests();
}

/* ---------- Actions ---------- */
function updateStatus(id, status) {
  const requests = getRequests();
  const request = requests.find((r) => r.id === id);
  if (!request || request.status !== "Pending") return;

  if (status === "Approved") {
    const stock = getStock();
    if (stock[request.bloodType] < request.units) {
      showToast(`Not enough ${request.bloodType} in stock (${stock[request.bloodType]} available).`, "danger");
      return;
    }
    stock[request.bloodType] -= request.units;
    writeJSON(STOCK_KEY, stock);
  }

  request.status = status;
  request.reviewedAt = new Date().toISOString();
  writeJSON(REQUESTS_KEY, requests);
  renderAll();
  showToast(`Request ${status.toLowerCase()}.`);
}

/* ---------- Events ---------- */
document.getElementById("requestRows").addEventListener("click", (event) => {
  const approve = event.target.closest("[data-approve]");
  const reject = event.target.closest("[data-reject]");
  if (approve) updateStatus(approve.dataset.approve, "Approved");
  if (reject) updateStatus(reject.dataset.reject, "Rejected");
});

document.getElementById("stockForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const stock = {};
  let valid = true;
  document.querySelectorAll("[data-stock]").forEach((input) => {
    const n = Number(input.value);
    if (!Number.isInteger(n) || n < 0) valid = false;
    stock[input.dataset.stock] = n;
  });
  const message = document.getElementById("stockMessage");
  if (!valid) { message.textContent = "Use whole numbers of 0 or more."; return; }
  if (!writeJSON(STOCK_KEY, stock)) { message.textContent = "Could not save. Check that browser storage is allowed."; return; }
  message.textContent = "";
  renderAll();
  showToast("Stock saved.");
});

document.getElementById("profileForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const profile = {
    name: document.getElementById("centerName").value.trim(),
    phone: document.getElementById("centerPhone").value.trim(),
    city: document.getElementById("centerCity").value.trim(),
    address: document.getElementById("centerAddress").value.trim()
  };
  if (!writeJSON(PROFILE_KEY, profile)) {
    document.getElementById("saveMessage").textContent = "Could not save. Check that browser storage is allowed.";
    return;
  }
  renderProfile();
  document.getElementById("saveMessage").textContent = "Saved.";
  showToast("Center details saved.");
});

document.getElementById("statusFilter").addEventListener("change", renderRequests);
document.getElementById("manageStock").addEventListener("click", () => showTab("stock-tab"));
document.getElementById("viewAllRequests").addEventListener("click", () => showTab("incoming-tab"));
document.getElementById("profileButton").addEventListener("click", () => showTab("profile-tab"));
document.getElementById("refreshRequests").addEventListener("click", () => {
  renderAll();
  showToast("Requests refreshed.");
});

// Live updates when a hospital sends or cancels a request in another tab.
window.addEventListener("storage", (event) => {
  if ([REQUESTS_KEY, STOCK_KEY, PROFILE_KEY].includes(event.key)) renderAll();
});

renderAll();