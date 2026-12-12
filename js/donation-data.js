var centerName = localStorage.getItem("donationName") || "Donation Center";
var centerCity = localStorage.getItem("donationCity") || "Not set";
var centerAddress = localStorage.getItem("donationAddress") || "Not set";

function updateFields(selector, value) {
  var fields = document.querySelectorAll(selector);

  for (var i = 0; i < fields.length; i++) {
    fields[i].textContent = value;
  }
}

function updatePage() {
  updateFields("[data-center-name]", centerName);
  updateFields("[data-center-city]", centerCity);
  updateFields("[data-center-address]", centerAddress);
}

updatePage();

var bloodTypes = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];
var defaultUnits = [120, 90, 110, 80, 70, 60, 180, 45];
var totalInventory = 0;
var lowestBloodType = "";
var lowestUnits = null;

for (var i = 0; i < bloodTypes.length; i++) {
  var bloodType = bloodTypes[i];
  var savedUnits = localStorage.getItem("stock" + bloodType);
  var units = savedUnits === null ? defaultUnits[i] : Number(savedUnits);

  if (isNaN(units) || units < 0 || units % 1 !== 0) {
    console.error("Saved blood stock is invalid for " + bloodType + ".");
    units = defaultUnits[i];
  }

  totalInventory = totalInventory + units;

  if (units <= 50 && (lowestUnits === null || units < lowestUnits)) {
    lowestBloodType = bloodType;
    lowestUnits = units;
  }

  var dashboardCard = document.querySelector(
    '.inventory-item[data-blood-type="' + bloodType + '"]'
  );
  if (dashboardCard) {
    dashboardCard.querySelector("[data-units]").textContent = units;
  }

  var inventoryRow = document.querySelector(
    '.inventory-row[data-blood-type="' + bloodType + '"]'
  );
  if (inventoryRow) {
    inventoryRow.querySelector("[data-units]").textContent = units;
    var status = inventoryRow.querySelector("[data-status]");

    if (units <= 50) {
      status.className = "badge bg-danger";
      status.textContent = "Low stock";
    } else {
      status.className = "badge bg-success";
      status.textContent = "Available";
    }
  }
}

var inventoryTotal = document.getElementById("inventoryTotal");
if (inventoryTotal) {
  inventoryTotal.textContent = totalInventory;
}

var inventoryLow = document.getElementById("inventoryLow");
if (inventoryLow) {
  if (lowestBloodType === "") {
    inventoryLow.textContent = "No low stock";
  } else {
    inventoryLow.textContent = lowestBloodType + " (" + lowestUnits + " units)";
  }
}

var profileForm = document.getElementById("profileForm");

if (profileForm) {
  var bankName = document.getElementById("bankName");
  var bankCity = document.getElementById("bankCity");
  var bankAddress = document.getElementById("bankAddress");
  var saveMessage = document.getElementById("saveMessage");

  bankName.value = centerName;
  bankCity.value = centerCity;

  if (centerAddress !== "Not set") {
    bankAddress.value = centerAddress;
  }

  profileForm.onsubmit = function (event) {
    event.preventDefault();

    var newName = bankName.value.trim();
    var newCity = bankCity.value.trim();
    var newAddress = bankAddress.value.trim();

    if (newName === "" || newCity === "") {
      saveMessage.textContent = "Enter the center name and city.";
      saveMessage.className = "ms-2 text-danger";
      return;
    }

    if (newAddress === "") {
      newAddress = "Not set";
    }

    try {
      localStorage.setItem("donationName", newName);
      localStorage.setItem("donationCity", newCity);
      localStorage.setItem("donationAddress", newAddress);
    } catch (error) {
      console.error("Could not save donation center details.", error);
      saveMessage.textContent = "Could not save your changes.";
      saveMessage.className = "ms-2 text-danger";
      return;
    }

    centerName = newName;
    centerCity = newCity;
    centerAddress = newAddress;
    updatePage();

    saveMessage.textContent = "Changes saved.";
    saveMessage.className = "ms-2 text-success";
  };
}
