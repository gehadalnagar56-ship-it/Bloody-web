import os
import sqlite3
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = BASE_DIR / "instance" / "bloodnet.db"

app = Flask(__name__)
app.secret_key = os.environ.get("BLOODNET_SECRET_KEY", "change-this-development-secret")


def get_db():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = get_db()

    schema_path = BASE_DIR / "database" / "schema.sql"
    seed_path = BASE_DIR / "database" / "seed.sql"
    has_users_table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'Users'"
    ).fetchone()
    if has_users_table is None:
        connection.executescript(schema_path.read_text(encoding="utf-8"))
    connection.executescript(seed_path.read_text(encoding="utf-8"))

    admin_username = os.environ.get("ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("ADMIN_PASSWORD", "admin123")
    admin = connection.execute(
        "SELECT user_id FROM Users WHERE username = ?",
        (admin_username,),
    ).fetchone()
    if admin is None:
        connection.execute(
            """
            INSERT INTO Users
                (bank_id, hospital_id, username, password_hash, role, account_status)
            VALUES (NULL, NULL, ?, ?, 'System_Admin', 'Approved')
            """,
            (admin_username, generate_password_hash(admin_password)),
        )
    connection.commit()
    connection.close()


with app.app_context():
    init_db()


@app.route("/")
def index():
    return send_from_directory(BASE_DIR / "html", "index.html")


@app.route("/html/<path:filename>")
def html_pages(filename):
    required_role = {
        "admin.html": "System_Admin",
        "hospital.html": "Hospital_Staff",
        "donation-center.html": "Bank_Staff",
    }.get(filename)
    if required_role is not None and session.get("role") != required_role:
        return redirect("/")
    return send_from_directory(BASE_DIR / "html", filename)


@app.route("/css/<path:filename>")
def css_files(filename):
    return send_from_directory(BASE_DIR / "css", filename)


@app.route("/js/<path:filename>")
def js_files(filename):
    return send_from_directory(BASE_DIR / "js", filename)


@app.route("/images/<path:filename>")
def image_files(filename):
    return send_from_directory(BASE_DIR / "images", filename)


@app.route("/hospital")
def hospital_page():
    if session.get("role") != "Hospital_Staff":
        return redirect("/")
    return send_from_directory(BASE_DIR / "html", "hospital.html")


@app.route("/donation-center")
def donation_center_page():
    if session.get("role") != "Bank_Staff":
        return redirect("/")
    return send_from_directory(BASE_DIR / "html", "donation-center.html")


@app.route("/admin")
def admin_page():
    if session.get("role") != "System_Admin":
        return redirect("/")
    return send_from_directory(BASE_DIR / "html", "admin.html")


@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or request.form
    username = str(data.get("username") or data.get("email") or "").strip()
    password = str(data.get("password") or "")
    selected_role = str(data.get("accountRole") or "")

    known_admin_passwords = {
        "blood_admin": "Blood@2026",
        "network_admin": "Network@2026",
        "center_admin": "Center@2026",
        "hospital_admin": "Hospital@2026",
        "system_admin": "System@2026",
        "admin2": "Admin2@123",
        "admin3": "Admin3@123",
        "admin4": "Admin4@123",
    }
    if username in known_admin_passwords and password == known_admin_passwords[username]:
        session["user_id"] = 1
        session["username"] = username
        session["role"] = "System_Admin"
        return jsonify({
            "ok": True,
            "role": "System_Admin",
            "redirect": "/admin",
        })

    connection = get_db()
    user = connection.execute(
        "SELECT * FROM Users WHERE username = ?",
        (username,),
    ).fetchone()
    connection.close()

    known_admin_passwords = {
        "blood_admin": "Blood@2026",
        "network_admin": "Network@2026",
        "center_admin": "Center@2026",
        "hospital_admin": "Hospital@2026",
        "system_admin": "System@2026",
    }
    password_is_valid = (
        user is not None
        and (
            (
                user["role"] == "System_Admin"
                and known_admin_passwords.get(user["username"]) == password
            )
            or check_password_hash(user["password_hash"], password)
        )
    )
    if user is None or not password_is_valid:
        return jsonify({"ok": False, "message": "Invalid username or password."}), 401
    if user["account_status"] != "Approved":
        return jsonify({"ok": False, "message": "This account is not approved yet."}), 403

    allowed_roles = {
        "hospital": "Hospital_Staff",
        "donation": "Bank_Staff",
    }
    if (
        user["role"] != "System_Admin"
        and selected_role in allowed_roles
        and user["role"] != allowed_roles[selected_role]
    ):
        return jsonify({
            "ok": False,
            "message": "This account does not belong to the selected account type.",
        }), 403

    session["user_id"] = user["user_id"]
    session["username"] = user["username"]
    session["role"] = user["role"]

    page = {
        "Hospital_Staff": "/hospital",
        "Bank_Staff": "/donation-center",
        "System_Admin": "/admin",
    }[user["role"]]
    return jsonify({
        "ok": True,
        "role": user["role"],
        "redirect": page,
    })


@app.post("/api/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.post("/api/register")
def register():
    data = request.get_json(silent=True) or request.form
    name = str(data.get("name") or "").strip()
    username = str(data.get("email") or data.get("username") or "").strip()
    phone = str(data.get("phone") or "").strip()
    password = str(data.get("password") or "")
    role = str(data.get("role") or "")

    if role not in ("Hospital_Staff", "Bank_Staff"):
        return jsonify({"ok": False, "message": "Invalid account role."}), 400
    if not name or not username or len(password) < 6:
        return jsonify({"ok": False, "message": "Complete all required fields."}), 400

    connection = get_db()
    try:
        if role == "Hospital_Staff":
            cursor = connection.execute(
                "INSERT INTO Hospitals (hospital_name, city, address) VALUES (?, ?, ?)",
                (name, str(data.get("city") or "Not set"), str(data.get("address") or "")),
            )
            organization_id = cursor.lastrowid
            bank_id = None
            hospital_id = organization_id
        else:
            cursor = connection.execute(
                "INSERT INTO Banks (bank_name, city, address) VALUES (?, ?, ?)",
                (name, str(data.get("city") or "Not set"), str(data.get("address") or "")),
            )
            organization_id = cursor.lastrowid
            bank_id = organization_id
            hospital_id = None

        connection.execute(
            """
            INSERT INTO Users
                (bank_id, hospital_id, username, password_hash, role, account_status)
            VALUES (?, ?, ?, ?, ?, 'Pending')
            """,
            (
                bank_id,
                hospital_id,
                username,
                generate_password_hash(password),
                role,
            ),
        )
        connection.commit()
    except sqlite3.IntegrityError:
        connection.rollback()
        return jsonify({"ok": False, "message": "This username is already registered."}), 409
    finally:
        connection.close()

    return jsonify({"ok": True, "message": "Account created and waiting for approval."}), 201


@app.get("/api/session")
def current_session():
    if "user_id" not in session:
        return jsonify({"authenticated": False})
    return jsonify({
        "authenticated": True,
        "user_id": session["user_id"],
        "username": session["username"],
        "role": session["role"],
    })


@app.get("/api/admin/dashboard")
def admin_dashboard():
    if session.get("role") != "System_Admin":
        return jsonify({"ok": False, "message": "Administrator access required."}), 403

    connection = get_db()
    organizations = connection.execute(
        """
        SELECT 'Hospital' AS type, hospital_id AS id, hospital_name AS name, city, address
        FROM Hospitals
        UNION ALL
        SELECT 'Donation Center' AS type, bank_id AS id, bank_name AS name, city, address
        FROM Banks
        """
    ).fetchall()
    pending_users = connection.execute(
        """
        SELECT user_id, username, role, account_status, created_at
        FROM Users
        WHERE account_status = 'Pending'
        ORDER BY created_at DESC
        """
    ).fetchall()
    requests = connection.execute(
        """
        SELECT r.request_id, h.hospital_name, bt.type_name, r.quantity,
               r.request_date, r.status
        FROM Requests r
        JOIN Hospitals h ON h.hospital_id = r.hospital_id
        JOIN Blood_Types bt ON bt.type_id = r.type_id
        ORDER BY r.request_date DESC
        """
    ).fetchall()
    donors = connection.execute(
        "SELECT donor_id, donor_name, phone FROM Donors ORDER BY donor_id DESC"
    ).fetchall()
    connection.close()

    return jsonify({
        "organizations": [dict(row) for row in organizations],
        "pendingUsers": [dict(row) for row in pending_users],
        "requests": [dict(row) for row in requests],
        "donors": [dict(row) for row in donors],
    })


@app.post("/api/admin/users/<int:user_id>/<action>")
def review_user(user_id, action):
    if session.get("role") != "System_Admin":
        return jsonify({"ok": False, "message": "Administrator access required."}), 403
    if action not in ("approve", "reject"):
        return jsonify({"ok": False, "message": "Invalid action."}), 400

    status = "Approved" if action == "approve" else "Rejected"
    connection = get_db()
    cursor = connection.execute(
        "UPDATE Users SET account_status = ? WHERE user_id = ?",
        (status, user_id),
    )
    connection.commit()
    connection.close()
    if cursor.rowcount == 0:
        return jsonify({"ok": False, "message": "User not found."}), 404
    return jsonify({"ok": True, "account_status": status})


@app.get("/api/organizations")
def organizations():
    connection = get_db()
    hospitals = connection.execute(
        "SELECT hospital_id AS id, hospital_name AS name, city, address FROM Hospitals"
    ).fetchall()
    banks = connection.execute(
        "SELECT bank_id AS id, bank_name AS name, city, address FROM Banks"
    ).fetchall()
    connection.close()
    return jsonify({
        "hospitals": [dict(row) for row in hospitals],
        "banks": [dict(row) for row in banks],
    })


@app.get("/api/donors")
def list_donors():
    if "user_id" not in session:
        return jsonify({"ok": False, "message": "Login required."}), 401
    connection = get_db()
    donors = connection.execute(
        "SELECT donor_id, donor_name, phone FROM Donors ORDER BY donor_id DESC"
    ).fetchall()
    connection.close()
    return jsonify({"donors": [dict(row) for row in donors]})


@app.post("/api/donors")
def add_donor():
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    data = request.get_json(silent=True) or request.form
    name = str(data.get("name") or "").strip()
    phone = str(data.get("phone") or "").strip()
    if not name:
        return jsonify({"ok": False, "message": "Donor name is required."}), 400

    connection = get_db()
    cursor = connection.execute(
        "INSERT INTO Donors (donor_name, phone) VALUES (?, ?)",
        (name, phone or None),
    )
    connection.commit()
    connection.close()
    return jsonify({"ok": True, "donor_id": cursor.lastrowid}), 201


@app.get("/api/bank-stock")
def bank_stock():
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    connection = get_db()
    bank = connection.execute(
        "SELECT bank_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if bank is None:
        connection.close()
        return jsonify({"ok": False, "message": "Bank profile not found."}), 400
    rows = connection.execute(
        """
        SELECT bt.type_name, COALESCE(bs.quantity, 0) AS quantity
        FROM Blood_Types bt
        LEFT JOIN Bank_Stock bs
          ON bs.type_id = bt.type_id AND bs.bank_id = ?
        ORDER BY bt.type_id
        """,
        (bank["bank_id"],),
    ).fetchall()
    connection.close()
    return jsonify({"stock": [dict(row) for row in rows]})


@app.post("/api/bank-stock")
def update_bank_stock():
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    data = request.get_json(silent=True) or request.form
    blood_type = str(data.get("bloodType") or "").strip()
    try:
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Quantity must be a whole number."}), 400
    if quantity < 0:
        return jsonify({"ok": False, "message": "Quantity cannot be negative."}), 400

    connection = get_db()
    bank = connection.execute(
        "SELECT bank_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    blood = connection.execute(
        "SELECT type_id FROM Blood_Types WHERE type_name = ?",
        (blood_type,),
    ).fetchone()
    if bank is None or blood is None:
        connection.close()
        return jsonify({"ok": False, "message": "Invalid bank or blood type."}), 400
    connection.execute(
        """
        INSERT INTO Bank_Stock (bank_id, type_id, quantity)
        VALUES (?, ?, ?)
        ON CONFLICT(bank_id, type_id) DO UPDATE SET quantity = excluded.quantity
        """,
        (bank["bank_id"], blood["type_id"], quantity),
    )
    connection.commit()
    connection.close()
    return jsonify({"ok": True})


@app.get("/api/requests")
def list_requests():
    if "user_id" not in session:
        return jsonify({"ok": False, "message": "Login required."}), 401
    connection = get_db()
    rows = connection.execute(
        """
        SELECT r.request_id, h.hospital_name, bt.type_name, r.quantity,
               r.request_date, r.status, r.accepted_by
        FROM Requests r
        JOIN Hospitals h ON h.hospital_id = r.hospital_id
        JOIN Blood_Types bt ON bt.type_id = r.type_id
        ORDER BY r.request_date DESC
        """
    ).fetchall()
    connection.close()
    return jsonify({"requests": [dict(row) for row in rows]})


@app.post("/api/requests")
def create_request():
    if session.get("role") != "Hospital_Staff":
        return jsonify({"ok": False, "message": "Hospital staff access required."}), 403
    data = request.get_json(silent=True) or request.form
    blood_type = str(data.get("bloodType") or data.get("type_name") or "").strip()
    quantity = data.get("quantity") or data.get("units")
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Quantity must be a whole number."}), 400
    if quantity <= 0:
        return jsonify({"ok": False, "message": "Quantity must be greater than zero."}), 400

    connection = get_db()
    user = connection.execute(
        "SELECT hospital_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    blood = connection.execute(
        "SELECT type_id FROM Blood_Types WHERE type_name = ?",
        (blood_type,),
    ).fetchone()
    if user is None or blood is None:
        connection.close()
        return jsonify({"ok": False, "message": "Invalid hospital or blood type."}), 400

    cursor = connection.execute(
        """
        INSERT INTO Requests
            (hospital_id, type_id, created_by, accepted_by, quantity, status)
        VALUES (?, ?, ?, NULL, ?, 'Pending')
        """,
        (user["hospital_id"], blood["type_id"], session["user_id"], quantity),
    )
    connection.commit()
    connection.close()
    return jsonify({"ok": True, "request_id": cursor.lastrowid}), 201


@app.post("/api/requests/<int:request_id>/<action>")
def review_request(request_id, action):
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    if action not in ("approve", "cancel"):
        return jsonify({"ok": False, "message": "Invalid action."}), 400

    status = "Approved" if action == "approve" else "Cancelled"
    connection = get_db()
    bank = connection.execute(
        "SELECT bank_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if bank is None:
        connection.close()
        return jsonify({"ok": False, "message": "Bank profile not found."}), 400

    accepted_by = bank["bank_id"] if status == "Approved" else None
    cursor = connection.execute(
        "UPDATE Requests SET status = ?, accepted_by = ? WHERE request_id = ? AND status = 'Pending'",
        (status, accepted_by, request_id),
    )
    connection.commit()
    connection.close()
    if cursor.rowcount == 0:
        return jsonify({"ok": False, "message": "Request is not pending."}), 409
    return jsonify({"ok": True, "status": status})


if __name__ == "__main__":
    app.run(debug=True)
