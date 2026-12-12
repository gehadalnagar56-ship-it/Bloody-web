(function () {
  "use strict";

  var REQUESTS_KEY = "bloodRequests";
  var PROFILE_KEY = "hospitalProfile";

  var profile = {
    name: localStorage.getItem("hospitalName") || "Hospital",
    city: localStorage.getItem("hospitalCity") || "Not set",
    address: localStorage.getItem("hospitalAddress") || "Not set",
    phone: localStorage.getItem("hospitalPhone") || ""
  };

  var form = document.getElementById("bloodRequestForm");
  var bloodType = document.getElementById("bloodType");
  var units = document.getElementById("requestUnits");
  var urgency = document.getElementById("requestUrgency");
  var phone = document.getElementById("contactPhone");
  var notes = document.getElementById("requestNotes");
  var requestMessage = document.getElementById("requestMessage");

  function showTab(tabId) {
    var tab = document.getElementById(tabId);
    if (tab) {
      bootstrap.Tab.getOrCreateInstance(tab).show();
    }
  }

  function showToast(message, isError) {
    var toast = document.getElementById("toast");
    toast.textContent = message;
    toast.className = "toast-message alert shadow show " +
      (isError ? "alert-danger" : "alert-success");
    window.setTimeout(function () {
      toast.classList.remove("show");
    }, 2600);
  }

  function readRequests() {
    return [];
  }

  function writeRequests(requests) {
    try {
      localStorage.setItem(REQUESTS_KEY, JSON.stringify(requests));
      return true;
    } catch (error) {
      console.error("Could not save hospital request.", error);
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

  function statusBadge(status) {
    return '<span class="request-status-badge status-' + escapeText(status) + '">' +
      escapeText(status) + "</span>";
  }

  function getHospitalRequests() {
    return readRequests().filter(function (request) {
      return request.hospitalName === profile.name ||
        request.hospitalName == null;
    });
  }

  function normalizeRequestStatus(status) {
    if (status === "pending") return "Pending";
    if (status === "accepted") return "Approved";
    if (status === "rejected") return "Cancelled";
    return status || "Pending";
  }

  function renderTables() {
    fetch("/api/requests")
      .then(function (response) { return response.json(); })
      .then(function (data) {
        var requests = (data.requests || []).map(function (request) {
          return {
            id: request.request_id,
            hospitalName: request.hospital_name,
            bloodType: request.type_name,
            units: request.quantity,
            urgency: "routine",
            status: normalizeRequestStatus(request.status),
            createdAt: request.request_date
          };
        }).sort(function (a, b) {
          return new Date(b.createdAt) - new Date(a.createdAt);
        });
    var pending = requests.filter(function (request) {
      return normalizeRequestStatus(request.status) === "Pending";
    }).length;
    var accepted = requests.filter(function (request) {
      return normalizeRequestStatus(request.status) === "Approved";
    }).length;

    document.getElementById("allRequestCount").textContent = requests.length;
    document.getElementById("pendingRequestCount").textContent = pending;
    document.getElementById("acceptedRequestCount").textContent = accepted;

    var recentBody = document.getElementById("recentRequestRows");
    var requestBody = document.getElementById("requestRows");
    if (requests.length === 0) {
      recentBody.innerHTML = '<tr><td colspan="5" class="text-center text-secondary py-4">No requests yet.</td></tr>';
      requestBody.innerHTML = '<tr><td colspan="6" class="text-center text-secondary py-4">No requests yet.</td></tr>';
      return;
    }

    recentBody.innerHTML = requests.slice(0, 5).map(function (request) {
      return "<tr>" +
        "<td><strong>" + escapeText(request.bloodType) + "</strong></td>" +
        "<td>" + escapeText(request.units) + "</td>" +
        '<td class="request-urgency request-urgency-' + escapeText(request.urgency) + '">' +
        escapeText(request.urgency) + "</td>" +
        "<td>" + formatDate(request.createdAt) + "</td>" +
        "<td>" + statusBadge(request.status) + "</td></tr>";
    }).join("");

    requestBody.innerHTML = requests.map(function (request) {
      var action = "-";
      if (normalizeRequestStatus(request.status) === "Pending") {
        action = '<button class="btn btn-outline-danger btn-sm" type="button" data-cancel-request="' +
          escapeText(request.id) + '">Cancel</button>';
      }
      return "<tr>" +
        "<td><strong>" + escapeText(request.bloodType) + "</strong></td>" +
        "<td>" + escapeText(request.units) + "</td>" +
        '<td class="request-urgency request-urgency-' + escapeText(request.urgency) + '">' +
        escapeText(request.urgency) + "</td>" +
        "<td>" + formatDate(request.createdAt) + "</td>" +
        "<td>" + statusBadge(request.status) + "</td>" +
        "<td>" + action + "</td></tr>";
    }).join("");
      })
      .catch(function (error) {
        console.error("Could not load hospital requests.", error);
      });
  }

  function renderProfile() {
    document.querySelectorAll("[data-hospital-name]").forEach(function (element) {
      element.textContent = profile.name;
    });
    document.getElementById("hospitalName").value = profile.name;
    document.getElementById("hospitalCity").value =
      profile.city === "Not set" ? "" : profile.city;
    document.getElementById("hospitalAddress").value =
      profile.address === "Not set" ? "" : profile.address;
    phone.value = profile.phone;
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();

    var bloodTypeValue = bloodType.value;
    var unitsValue = Number(units.value);
    if (!bloodTypeValue || !Number.isInteger(unitsValue) || unitsValue < 1) {
      requestMessage.textContent = "Select a blood type and enter at least one unit.";
      requestMessage.className = "form-message error";
      return;
    }

    var requests = readRequests();
    var request = {
      id: "request-" + Date.now(),
      hospitalName: profile.name,
      contactPhone: phone.value.trim(),
      bloodType: bloodTypeValue,
      units: unitsValue,
      urgency: urgency.value,
      notes: notes.value.trim(),
      status: "Pending",
      createdAt: new Date().toISOString()
    };
    requests.push(request);
    fetch("/api/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        bloodType: bloodTypeValue,
        quantity: unitsValue
      })
    })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) {
            throw new Error(body.message || "Could not send the request.");
          }
          return body;
        });
      })
      .then(function () {
        fetch("/api/requests")
          .then(function (response) { return response.json(); })
          .then(function () { renderTables(); });
        form.reset();
        urgency.value = "routine";
        phone.value = profile.phone;
        requestMessage.textContent = "Request sent successfully.";
        requestMessage.className = "form-message success";
        renderTables();
        showToast("Blood request sent.");
      })
      .catch(function (error) {
        requestMessage.textContent = error.message;
        requestMessage.className = "form-message error";
      });
  });

  document.getElementById("requestRows").addEventListener("click", function (event) {
    var button = event.target.closest("[data-cancel-request]");
    if (!button) {
      return;
    }
    var requestId = button.getAttribute("data-cancel-request");
    var requests = readRequests();
    var request = requests.find(function (item) { return item.id === requestId; });
    if (!request || normalizeRequestStatus(request.status) !== "Pending") {
      return;
    }
    request.status = "Cancelled";
    request.reviewedAt = new Date().toISOString();
    if (writeRequests(requests)) {
      renderTables();
      showToast("Request cancelled.");
    }
  });

  document.getElementById("hospitalProfileForm").addEventListener("submit", function (event) {
    event.preventDefault();
    var name = document.getElementById("hospitalName").value.trim();
    var city = document.getElementById("hospitalCity").value.trim();
    var address = document.getElementById("hospitalAddress").value.trim();
    if (!name || !city) {
      document.getElementById("profileMessage").textContent = "Enter the hospital name and city.";
      document.getElementById("profileMessage").className = "form-message error";
      return;
    }
    profile.name = name;
    profile.city = city;
    profile.address = address || "Not set";
    profile.phone = phone.value.trim();
    localStorage.setItem("hospitalName", profile.name);
    localStorage.setItem("hospitalCity", profile.city);
    localStorage.setItem("hospitalAddress", profile.address);
    localStorage.setItem("hospitalPhone", profile.phone);
    renderProfile();
    document.getElementById("profileMessage").textContent = "Changes saved.";
    document.getElementById("profileMessage").className = "form-message success";
  });

  document.getElementById("profileButton").addEventListener("click", function () {
    showTab("profile-tab");
  });
  document.getElementById("newRequestButton").addEventListener("click", function () {
    showTab("request-tab");
  });
  document.getElementById("viewRequestsButton").addEventListener("click", function () {
    showTab("requests-tab");
  });
  document.getElementById("createRequestButton").addEventListener("click", function () {
    showTab("request-tab");
  });

  document.getElementById("logoutLink").addEventListener("click", function (event) {
    event.preventDefault();
    fetch("/api/logout", { method: "POST" })
      .finally(function () {
        window.location.href = "/";
      });
  });

  window.addEventListener("storage", function (event) {
    if (event.key === REQUESTS_KEY || event.key === null) {
      renderTables();
    }
  });

  renderProfile();
  renderTables();
})();
