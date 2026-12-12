(function () {
  "use strict";

  function readJSON(key, fallback) {
    try {
      var value = JSON.parse(localStorage.getItem(key) || "null");
      return value === null ? fallback : value;
    } catch (error) {
      console.error("Could not read " + key + ".", error);
      return fallback;
    }
  }

  function writeJSON(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
      return true;
    } catch (error) {
      console.error("Could not save " + key + ".", error);
      return false;
    }
  }

  function escapeText(value) {
    var element = document.createElement("span");
    element.textContent = value == null ? "" : value;
    return element.innerHTML;
  }

  function formatDate(value) {
    var date = new Date(value);
    return isNaN(date.getTime())
      ? "-"
      : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  }

  function showToast(message) {
    var toast = document.getElementById("adminToast");
    toast.textContent = message;
    toast.className = "toast-message alert alert-success shadow show";
    window.setTimeout(function () {
      toast.classList.remove("show");
    }, 2600);
  }

  function showTab(tabId) {
    var tab = document.getElementById(tabId);
    if (tab) {
      bootstrap.Tab.getOrCreateInstance(tab).show();
    }
  }

  function getAccounts() {
    var accounts = readJSON("pendingAccounts", []);
    return Array.isArray(accounts) ? accounts : [];
  }

  function getRequests() {
    var requests = readJSON("bloodRequests", []);
    return Array.isArray(requests) ? requests : [];
  }

  function getDonors() {
    var donors = readJSON("donorList", []);
    return Array.isArray(donors) ? donors : [];
  }

  function roleLabel(role) {
    if (role === "Hospital_Staff") {
      return "Hospital";
    }
    if (role === "Bank_Staff") {
      return "Donation Center";
    }
    return role || "Organization";
  }

  function renderAccounts() {
    var accounts = getAccounts();
    var pending = accounts.filter(function (account) {
      return account.status === "Pending";
    }).length;

    document.getElementById("pendingAccountCount").textContent = pending;
    document.getElementById("pendingAccountBadge").textContent = pending;

    var overviewBody = document.getElementById("overviewAccountRows");
    var accountBody = document.getElementById("accountRows");

    if (accounts.length === 0) {
      overviewBody.innerHTML = '<tr><td colspan="3" class="text-center text-secondary py-4">No account requests.</td></tr>';
      accountBody.innerHTML = '<tr><td colspan="6" class="text-center text-secondary py-4">No account requests.</td></tr>';
      return;
    }

    overviewBody.innerHTML = accounts.slice(0, 5).map(function (account) {
      return "<tr>" +
        "<td><strong>" + escapeText(account.name) + "</strong></td>" +
        "<td>" + escapeText(roleLabel(account.role)) + "</td>" +
        '<td><span class="account-status status-' + escapeText(account.status) + '">' +
        escapeText(account.status) + "</span></td></tr>";
    }).join("");

    accountBody.innerHTML = accounts.map(function (account) {
      var action = "-";
      if (account.status === "Pending") {
        action =
          '<button class="btn btn-success btn-sm me-1" type="button" data-account-action="Approved" data-account-id="' +
          escapeText(account.id) + '">Approve</button>' +
          '<button class="btn btn-outline-danger btn-sm" type="button" data-account-action="Rejected" data-account-id="' +
          escapeText(account.id) + '">Reject</button>';
      }
      return "<tr>" +
        "<td><strong>" + escapeText(account.name) + "</strong></td>" +
        "<td>" + escapeText(account.email) + "</td>" +
        "<td>" + escapeText(account.phone) + "</td>" +
        "<td>" + escapeText(roleLabel(account.role)) + "</td>" +
        '<td><span class="account-status status-' + escapeText(account.status) + '">' +
        escapeText(account.status) + "</span></td>" +
        "<td>" + action + "</td></tr>";
    }).join("");
  }

  function renderOrganizations() {
    var rows = [];
    var hospitalName = localStorage.getItem("hospitalName");
    var hospitalCity = localStorage.getItem("hospitalCity");
    var hospitalAddress = localStorage.getItem("hospitalAddress");
    if (hospitalName) {
      rows.push({
        name: hospitalName,
        type: "Hospital",
        city: hospitalCity || "Not set",
        address: hospitalAddress || "Not set"
      });
    }

    var centerName = localStorage.getItem("donationName");
    var centerCity = localStorage.getItem("donationCity");
    var centerAddress = localStorage.getItem("donationAddress");
    if (centerName) {
      rows.push({
        name: centerName,
        type: "Donation Center",
        city: centerCity || "Not set",
        address: centerAddress || "Not set"
      });
    }

    var accounts = getAccounts();
    accounts.filter(function (account) {
      return account.status === "Approved";
    }).forEach(function (account) {
      var alreadyListed = rows.some(function (row) {
        return row.name === account.name;
      });
      if (!alreadyListed) {
        rows.push({
          name: account.name,
          type: roleLabel(account.role),
          city: "Not set",
          address: "Not set"
        });
      }
    });

    document.getElementById("hospitalCount").textContent =
      rows.filter(function (row) { return row.type === "Hospital"; }).length;
    document.getElementById("centerCount").textContent =
      rows.filter(function (row) { return row.type === "Donation Center"; }).length;

    var body = document.getElementById("organizationRows");
    body.innerHTML = rows.length
      ? rows.map(function (row) {
          return "<tr>" +
            "<td><strong>" + escapeText(row.name) + "</strong></td>" +
            "<td>" + escapeText(row.type) + "</td>" +
            "<td>" + escapeText(row.city) + "</td>" +
            "<td>" + escapeText(row.address) + "</td></tr>";
        }).join("")
      : '<tr><td colspan="4" class="text-center text-secondary py-4">No organizations yet.</td></tr>';
  }

  function renderRequests() {
    var requests = getRequests().sort(function (a, b) {
      return new Date(b.createdAt) - new Date(a.createdAt);
    });

    var overviewBody = document.getElementById("overviewRequestRows");
    var requestBody = document.getElementById("adminRequestRows");

    if (requests.length === 0) {
      overviewBody.innerHTML = '<tr><td colspan="3" class="text-center text-secondary py-4">No blood requests.</td></tr>';
      requestBody.innerHTML = '<tr><td colspan="6" class="text-center text-secondary py-4">No blood requests.</td></tr>';
      return;
    }

    overviewBody.innerHTML = requests.slice(0, 5).map(function (request) {
      return "<tr>" +
        "<td>" + escapeText(request.hospitalName) + "</td>" +
        "<td><strong>" + escapeText(request.bloodType) + "</strong></td>" +
        '<td><span class="blood-status status-' + escapeText(request.status) + '">' +
        escapeText(request.status) + "</span></td></tr>";
    }).join("");

    requestBody.innerHTML = requests.map(function (request) {
      return "<tr>" +
        "<td><strong>" + escapeText(request.hospitalName) + "</strong></td>" +
        "<td>" + escapeText(request.bloodType) + "</td>" +
        "<td>" + escapeText(request.units) + "</td>" +
        "<td>" + escapeText(request.urgency) + "</td>" +
        "<td>" + formatDate(request.createdAt) + "</td>" +
        '<td><span class="blood-status status-' + escapeText(request.status) + '">' +
        escapeText(request.status) + "</span></td></tr>";
    }).join("");
  }

  function renderDonors() {
    var donors = getDonors();
    document.getElementById("donorCount").textContent = donors.length;
    var body = document.getElementById("adminDonorRows");
    body.innerHTML = donors.length
      ? donors.map(function (donor) {
          return "<tr>" +
            "<td>" + escapeText(donor.id) + "</td>" +
            "<td><strong>" + escapeText(donor.name) + "</strong></td>" +
            "<td>" + escapeText(donor.phone) + "</td></tr>";
        }).join("")
      : '<tr><td colspan="3" class="text-center text-secondary py-4">No registered donors.</td></tr>';
  }

  function renderAll() {
    fetch("/api/admin/dashboard")
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) {
            throw new Error(body.message || "Could not load admin data.");
          }
          return body;
        });
      })
      .then(function (data) {
        var pendingUsers = data.pendingUsers || [];
        var organizations = data.organizations || [];
        var requests = data.requests || [];
        var donors = data.donors || [];

        document.getElementById("pendingAccountCount").textContent = pendingUsers.length;
        document.getElementById("pendingAccountBadge").textContent = pendingUsers.length;
        document.getElementById("hospitalCount").textContent = organizations.filter(function (row) {
          return row.type === "Hospital";
        }).length;
        document.getElementById("centerCount").textContent = organizations.filter(function (row) {
          return row.type === "Donation Center";
        }).length;
        document.getElementById("donorCount").textContent = donors.length;

        document.getElementById("overviewAccountRows").innerHTML = pendingUsers.length
          ? pendingUsers.slice(0, 5).map(function (account) {
              return "<tr><td><strong>" + escapeText(account.username) + "</strong></td>" +
                "<td>" + escapeText(roleLabel(account.role)) + "</td>" +
                '<td><span class="account-status status-Pending">Pending</span></td></tr>';
            }).join("")
          : '<tr><td colspan="3" class="text-center text-secondary py-4">No account requests.</td></tr>';

        document.getElementById("accountRows").innerHTML = pendingUsers.length
          ? pendingUsers.map(function (account) {
              return "<tr><td><strong>" + escapeText(account.username) + "</strong></td>" +
                "<td>" + escapeText(account.username) + "</td><td>-</td>" +
                "<td>" + escapeText(roleLabel(account.role)) + "</td>" +
                '<td><span class="account-status status-Pending">Pending</span></td>' +
                '<td><button class="btn btn-success btn-sm me-1" type="button" data-account-action="Approved" data-account-id="' +
                escapeText(account.user_id) + '">Approve</button>' +
                '<button class="btn btn-outline-danger btn-sm" type="button" data-account-action="Rejected" data-account-id="' +
                escapeText(account.user_id) + '">Reject</button></td></tr>';
            }).join("")
          : '<tr><td colspan="6" class="text-center text-secondary py-4">No account requests.</td></tr>';

        document.getElementById("organizationRows").innerHTML = organizations.length
          ? organizations.map(function (row) {
              return "<tr><td><strong>" + escapeText(row.name) + "</strong></td>" +
                "<td>" + escapeText(row.type) + "</td>" +
                "<td>" + escapeText(row.city) + "</td>" +
                "<td>" + escapeText(row.address) + "</td></tr>";
            }).join("")
          : '<tr><td colspan="4" class="text-center text-secondary py-4">No organizations yet.</td></tr>';

        document.getElementById("overviewRequestRows").innerHTML = requests.length
          ? requests.slice(0, 5).map(function (row) {
              return "<tr><td>" + escapeText(row.hospital_name) + "</td>" +
                "<td><strong>" + escapeText(row.type_name) + "</strong></td>" +
                '<td><span class="blood-status status-' + escapeText(row.status) + '">' +
                escapeText(row.status) + "</span></td></tr>";
            }).join("")
          : '<tr><td colspan="3" class="text-center text-secondary py-4">No blood requests.</td></tr>';

        document.getElementById("adminRequestRows").innerHTML = requests.length
          ? requests.map(function (row) {
              return "<tr><td><strong>" + escapeText(row.hospital_name) + "</strong></td>" +
                "<td>" + escapeText(row.type_name) + "</td>" +
                "<td>" + escapeText(row.quantity) + "</td><td>-</td>" +
                "<td>" + formatDate(row.request_date) + "</td>" +
                '<td><span class="blood-status status-' + escapeText(row.status) + '">' +
                escapeText(row.status) + "</span></td></tr>";
            }).join("")
          : '<tr><td colspan="6" class="text-center text-secondary py-4">No blood requests.</td></tr>';

        document.getElementById("adminDonorRows").innerHTML = donors.length
          ? donors.map(function (row) {
              return "<tr><td>" + escapeText(row.donor_id) + "</td>" +
                "<td><strong>" + escapeText(row.donor_name) + "</strong></td>" +
                "<td>" + escapeText(row.phone) + "</td></tr>";
            }).join("")
          : '<tr><td colspan="3" class="text-center text-secondary py-4">No registered donors.</td></tr>';
      })
      .catch(function (error) {
        document.getElementById("accountMessage").textContent = error.message;
      });
  }

  document.getElementById("accountRows").addEventListener("click", function (event) {
    var button = event.target.closest("[data-account-action]");
    if (!button) {
      return;
    }

    var accountId = button.getAttribute("data-account-id");
    var status = button.getAttribute("data-account-action");
    var action = status === "Approved" ? "approve" : "reject";
    fetch("/api/admin/users/" + encodeURIComponent(accountId) + "/" + action, {
      method: "POST"
    })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) {
            throw new Error(body.message || "Could not update the account.");
          }
          return body;
        });
      })
      .then(function () {
        document.getElementById("accountMessage").textContent =
          "Account " + status.toLowerCase() + " successfully.";
        renderAll();
        showToast("Account " + status.toLowerCase() + ".");
      })
      .catch(function (error) {
        document.getElementById("accountMessage").textContent = error.message;
      });
  });

  document.getElementById("viewAccountsButton").addEventListener("click", function () {
    showTab("accounts-tab");
  });

  document.getElementById("heroViewAccountsButton").addEventListener("click", function () {
    showTab("accounts-tab");
  });

  document.getElementById("logoutLink").addEventListener("click", function (event) {
    event.preventDefault();
    fetch("/api/logout", { method: "POST" })
      .finally(function () {
        window.location.href = "/";
      });
  });

  window.addEventListener("storage", function () {
    renderAll();
  });

  renderAll();
})();
