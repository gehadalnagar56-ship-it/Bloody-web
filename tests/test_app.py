import os
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock


class BloodNetApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_directory = tempfile.TemporaryDirectory(prefix="bloodnet-tests-")
        os.environ["APP_ENV"] = "development"
        os.environ["DATABASE_PATH"] = str(Path(cls.temp_directory.name) / "bootstrap.db")
        os.environ["ADMIN_USERNAME"] = "test-admin"
        os.environ["ADMIN_PASSWORD"] = "test-admin-password"
        os.environ["STAFF_PASSWORD"] = "test-staff-password"

        import app

        cls.application = app
        cls.application.app.config["TESTING"] = True

    @classmethod
    def tearDownClass(cls):
        cls.temp_directory.cleanup()

    def setUp(self):
        self.application.DATABASE_PATH = Path(
            self.temp_directory.name,
            "{}.db".format(uuid.uuid4().hex),
        )
        self.application.init_db()
        self.client = self.application.app.test_client()
        response = self.client.post(
            "/api/login",
            json={
                "username": "test-admin",
                "password": "test-admin-password",
            },
        )
        self.assertEqual(response.status_code, 200)

    def register_and_approve(self, email, name, role, phone):
        response = self.client.post(
            "/api/register",
            json={
                "email": email,
                "name": name,
                "password": "test-password-8",
                "phone": phone,
                "role": role,
            },
        )
        self.assertEqual(response.status_code, 201, response.get_json())

        pending_users = self.client.get("/api/admin/dashboard").get_json()[
            "pendingUsers"
        ]
        user = next(user for user in pending_users if user["username"] == email)
        self.assertEqual(user["organization_name"], name)
        self.assertEqual(user["phone"], phone)
        response = self.client.post(
            "/api/admin/users/{}/approve".format(user["user_id"])
        )
        self.assertEqual(response.status_code, 200)

    def test_cleanup_removes_personal_named_organizations(self):
        connection = self.application.get_db()
        hospital_id = self.application._insert_id(
            connection,
            "INSERT INTO Hospitals (hospital_name, city) VALUES (?, ?)",
            ("Hosam Test Hospital", "Not set"),
            "hospital_id",
        )
        bank_id = self.application._insert_id(
            connection,
            "INSERT INTO Banks (bank_name, city) VALUES (?, ?)",
            ("Yo Donation Center", "Not set"),
            "bank_id",
        )
        connection.commit()

        self.application._remove_registered_personal_organizations(connection)
        connection.commit()

        self.assertIsNone(
            connection.execute(
                "SELECT hospital_id FROM Hospitals WHERE hospital_id = ?",
                (hospital_id,),
            ).fetchone()
        )
        self.assertIsNone(
            connection.execute(
                "SELECT bank_id FROM Banks WHERE bank_id = ?",
                (bank_id,),
            ).fetchone()
        )
        connection.close()

    def login(self, email, role):
        self.client.post("/api/logout")
        response = self.client.post(
            "/api/login",
            json={
                "username": email,
                "password": "test-password-8",
                "accountRole": role,
            },
        )
        self.assertEqual(response.status_code, 200, response.get_json())

    def test_demo_admin_accepts_unicode_wrong_password_without_server_error(self):
        guest = self.application.app.test_client()
        response = guest.post(
            "/api/login",
            json={"username": "system_admin", "password": "كلمة١"},
        )
        self.assertEqual(response.status_code, 401)
        valid = guest.post(
            "/api/login",
            json={"username": "system_admin", "password": "System@2026"},
        )
        self.assertEqual(valid.status_code, 200)

    def test_new_hospital_and_bank_start_with_zero_stock(self):
        self.register_and_approve(
            "new-hospital@example.com",
            "New Hospital",
            "Hospital_Staff",
            "+1 202 555 0190",
        )
        self.register_and_approve(
            "new-bank@example.com",
            "New Blood Center",
            "Bank_Staff",
            "+1 202 555 0191",
        )

        self.login("new-hospital@example.com", "hospital")
        hospital_stock = self.client.get("/api/hospital-stock").get_json()["stock"]
        self.assertTrue(hospital_stock)
        self.assertTrue(all(row["quantity"] == 0 for row in hospital_stock))

        self.login("new-bank@example.com", "donation")
        bank_stock = self.client.get("/api/bank-stock").get_json()["stock"]
        self.assertTrue(bank_stock)
        self.assertTrue(all(row["quantity"] == 0 for row in bank_stock))

    def test_normal_users_login_from_either_account_tab(self):
        for email, name, role, phone, selected_role, redirect in (
            ("auto-hospital@example.com", "Auto Hospital", "Hospital_Staff", "+1 202 555 0201", "donation", "/hospital"),
            ("auto-bank@example.com", "Auto Bank", "Bank_Staff", "+1 202 555 0202", "hospital", "/donation-center"),
        ):
            self.client.post("/api/logout")
            self.client.post(
                "/api/login",
                json={
                    "username": "test-admin",
                    "password": "test-admin-password",
                },
            )
            self.register_and_approve(email, name, role, phone)
            self.client.post("/api/logout")
            response = self.client.post(
                "/api/login",
                json={
                    "username": email,
                    "password": "test-password-8",
                    "accountRole": selected_role,
                },
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertEqual(response.get_json()["redirect"], redirect)
            self.client.post("/api/logout")

    def test_health_check_and_unauthenticated_access(self):
        guest = self.application.app.test_client()
        health = guest.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.get_json(), {"ok": True})
        self.assertEqual(guest.get("/api/profile").status_code, 401)
        self.assertEqual(guest.get("/api/admin/dashboard").status_code, 403)

    def test_password_reset_changes_password_and_consumes_code(self):
        sent_codes = []
        with (
            mock.patch.object(
                self.application,
                "ADMIN_RECOVERY_EMAIL",
                "admin-recovery@example.com",
            ),
            mock.patch.object(
                self.application,
                "_email_delivery_configured",
                return_value=True,
            ),
            mock.patch.object(
                self.application,
                "_send_password_reset_email",
                side_effect=lambda recipient, code: sent_codes.append((recipient, code)),
            ),
        ):
            request_response = self.client.post(
                "/api/password-reset/request",
                json={"email": "admin-recovery@example.com"},
            )
            self.assertEqual(request_response.status_code, 200)
            self.assertEqual(len(sent_codes), 1)
            self.assertEqual(sent_codes[0][0], "admin-recovery@example.com")

            confirmation = {
                "email": "admin-recovery@example.com",
                "code": sent_codes[0][1],
                "new_password": "updated-admin-password",
            }
            response = self.client.post(
                "/api/password-reset/confirm",
                json=confirmation,
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertEqual(
                self.client.post(
                    "/api/password-reset/confirm",
                    json=confirmation,
                ).status_code,
                400,
            )

        guest = self.application.app.test_client()
        old_password_response = guest.post(
            "/api/login",
            json={
                "username": "test-admin",
                "password": "test-admin-password",
            },
        )
        self.assertEqual(old_password_response.status_code, 401)
        new_password_response = guest.post(
            "/api/login",
            json={
                "username": "test-admin",
                "password": "updated-admin-password",
            },
        )
        self.assertEqual(new_password_response.status_code, 200)

    def test_password_reset_rejects_five_wrong_codes(self):
        sent_codes = []
        with (
            mock.patch.object(
                self.application,
                "ADMIN_RECOVERY_EMAIL",
                "admin-recovery@example.com",
            ),
            mock.patch.object(
                self.application,
                "_email_delivery_configured",
                return_value=True,
            ),
            mock.patch.object(
                self.application,
                "_send_password_reset_email",
                side_effect=lambda recipient, code: sent_codes.append(code),
            ),
        ):
            request_response = self.client.post(
                "/api/password-reset/request",
                json={"email": "admin-recovery@example.com"},
            )
            self.assertEqual(request_response.status_code, 200)
            wrong_code = "000000" if sent_codes[0] != "000000" else "000001"
            for attempt in range(5):
                response = self.client.post(
                    "/api/password-reset/confirm",
                    json={
                        "email": "admin-recovery@example.com",
                        "code": wrong_code,
                        "new_password": "updated-admin-password",
                    },
                )
                self.assertEqual(response.status_code, 400)

            correct_code_response = self.client.post(
                "/api/password-reset/confirm",
                json={
                    "email": "admin-recovery@example.com",
                    "code": sent_codes[0],
                    "new_password": "updated-admin-password",
                },
            )
            self.assertEqual(correct_code_response.status_code, 400)

    def test_password_reset_rejects_expired_code(self):
        sent_codes = []
        with (
            mock.patch.object(
                self.application,
                "ADMIN_RECOVERY_EMAIL",
                "admin-recovery@example.com",
            ),
            mock.patch.object(
                self.application,
                "_email_delivery_configured",
                return_value=True,
            ),
            mock.patch.object(
                self.application,
                "_send_password_reset_email",
                side_effect=lambda recipient, code: sent_codes.append(code),
            ),
        ):
            request_response = self.client.post(
                "/api/password-reset/request",
                json={"email": "admin-recovery@example.com"},
            )
            self.assertEqual(request_response.status_code, 200)

            connection = sqlite3.connect(self.application.DATABASE_PATH)
            try:
                connection.execute(
                    "UPDATE Password_Reset_Codes SET expires_at = ?",
                    ("2000-01-01T00:00:00+00:00",),
                )
                connection.commit()
            finally:
                connection.close()

            response = self.client.post(
                "/api/password-reset/confirm",
                json={
                    "email": "admin-recovery@example.com",
                    "code": sent_codes[0],
                    "new_password": "updated-admin-password",
                },
            )
        self.assertEqual(response.status_code, 400)

    def test_password_reset_hides_unknown_accounts_and_requires_email_config(self):
        guest = self.application.app.test_client()
        unavailable = guest.post(
            "/api/password-reset/request",
            json={"email": "admin-recovery@example.com"},
        )
        self.assertEqual(unavailable.status_code, 503)

        with (
            mock.patch.object(
                self.application,
                "_email_delivery_configured",
                return_value=True,
            ),
            mock.patch.object(
                self.application,
                "_send_password_reset_email",
            ) as send_email,
        ):
            response = guest.post(
                "/api/password-reset/request",
                json={"email": "not-registered@example.com"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json()["message"],
            "If an account exists for that email, a reset code has been sent.",
        )
        send_email.assert_not_called()

    def test_postgres_adapter_translates_placeholders_and_returns_ids(self):
        raw_connection = mock.Mock()
        raw_connection.execute.return_value.fetchone.return_value = {"donor_id": 42}
        connection = self.application.PostgresConnection(raw_connection)

        with mock.patch.object(self.application, "IS_POSTGRES", True):
            donor_id = self.application._insert_id(
                connection,
                "INSERT INTO Donors (donor_name) VALUES (?)",
                ("Test Donor",),
                "donor_id",
            )
        self.assertEqual(donor_id, 42)
        raw_connection.execute.assert_called_once_with(
            "INSERT INTO Donors (donor_name) VALUES (%s) RETURNING donor_id",
            ("Test Donor",),
        )

        connection.executemany(
            "INSERT INTO Hospital_Stock (hospital_id, type_id) VALUES (?, ?)",
            [(1, 1)],
        )
        raw_connection.cursor.return_value.executemany.assert_called_once_with(
            "INSERT INTO Hospital_Stock (hospital_id, type_id) VALUES (%s, %s)",
            [(1, 1)],
        )
        connection.execute(
            """
            INSERT INTO Hospital_Stock (hospital_id, type_id, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(hospital_id, type_id)
            DO UPDATE SET quantity = Hospital_Stock.quantity + excluded.quantity
            """,
            (1, 1, 2),
        )
        raw_connection.execute.assert_any_call(
            """
            INSERT INTO Hospital_Stock (hospital_id, type_id, quantity)
            VALUES (%s, %s, %s)
            ON CONFLICT(hospital_id, type_id)
            DO UPDATE SET quantity = Hospital_Stock.quantity + excluded.quantity
            """,
            (1, 1, 2),
        )

    def test_vercel_preview_uses_local_database_instead_of_production_postgres(self):
        should_use_postgres = self.application._should_use_postgres
        self.assertFalse(
            should_use_postgres("postgresql://example", True, "preview")
        )
        self.assertTrue(
            should_use_postgres("postgresql://example", True, "production")
        )
        self.assertTrue(should_use_postgres("postgresql://example", False, "preview"))

    def test_full_dataset_import_is_idempotent_and_preserves_admin(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            (self.application.BASE_DIR / "database" / "schema.sql").read_text(
                encoding="utf-8"
            )
        )
        admin_password_hash = self.application.generate_password_hash(
            "preserve-existing-admin"
        )
        connection.execute(
            """
            INSERT INTO Users
                (bank_id, hospital_id, username, password_hash, role, account_status)
            VALUES (NULL, NULL, 'admin', ?, 'System_Admin', 'Approved')
            """,
            (admin_password_hash,),
        )
        connection.commit()

        self.application._import_full_dataset(connection)
        self.application._import_full_dataset(connection)

        expected_counts = {
            "Banks": 36,
            "Hospitals": 38,
            "Blood_Types": 8,
            "Donors": 0,
            "Users": 29,
            "Bank_Stock": 96,
            "Hospital_Stock": 128,
            "Transfers": 12,
        }
        for table, expected_count in expected_counts.items():
            actual_count = connection.execute(
                "SELECT COUNT(*) FROM {}".format(table)
            ).fetchone()[0]
            self.assertEqual(actual_count, expected_count, table)

        admin = connection.execute(
            "SELECT password_hash FROM Users WHERE username = 'admin'"
        ).fetchone()
        self.assertEqual(admin["password_hash"], admin_password_hash)
        imported_staff = connection.execute(
            "SELECT password_hash, account_status FROM Users "
            "WHERE username = 'bank_nbtc'"
        ).fetchone()
        self.assertEqual(imported_staff["account_status"], "Pending")
        self.assertTrue(
            self.application.check_password_hash(
                imported_staff["password_hash"],
                "test-staff-password",
            )
        )
        connection.close()

    def test_production_admin_accounts_are_created_as_approved_admins(self):
        admin_passwords = {
            "blood_admin": "Unique-BloodAdmin-Password-2026",
            "network_admin": "Unique-NetworkAdmin-Password-2026",
            "center_admin": "Unique-CenterAdmin-Password-2026",
            "hospital_admin": "Unique-HospitalAdmin-Password-2026",
            "system_admin": "Unique-SystemAdmin-Password-2026",
        }
        with self.assertRaises(RuntimeError):
            self.application._validate_production_admin_passwords(
                {"blood_admin": admin_passwords["blood_admin"], "network_admin": ""}
            )
        with self.assertRaises(RuntimeError):
            self.application._validate_production_admin_passwords(
                {username: "same-password-for-all-2026" for username in admin_passwords}
            )
        with self.assertRaises(RuntimeError):
            self.application._validate_production_admin_passwords(
                {username: "short-password" for username in admin_passwords}
            )

        with self.application.app.app_context():
            connection = self.application.get_db()
            admin = connection.execute(
                "SELECT password_hash FROM Users WHERE username = 'test-admin'"
            ).fetchone()
            original_admin_password_hash = admin["password_hash"]
            connection.execute(
                """
                UPDATE Users
                SET role = 'Bank_Staff', account_status = 'Pending'
                WHERE username = 'blood_admin'
                """
            )

            self.application._sync_production_admin_accounts(
                connection, admin_passwords
            )
            self.application._sync_production_admin_accounts(
                connection, admin_passwords
            )
            connection.commit()

            for username, password in admin_passwords.items():
                user = connection.execute(
                    "SELECT password_hash, role, account_status FROM Users "
                    "WHERE username = ?",
                    (username,),
                ).fetchone()
                self.assertEqual(user["role"], "System_Admin")
                self.assertEqual(user["account_status"], "Approved")
                self.assertTrue(
                    self.application.check_password_hash(
                        user["password_hash"],
                        password,
                    )
                )
            remaining_admin = connection.execute(
                "SELECT password_hash FROM Users WHERE username = 'test-admin'"
            ).fetchone()
            self.assertEqual(
                remaining_admin["password_hash"],
                original_admin_password_hash,
            )
            connection.close()

        guest = self.application.app.test_client()
        for username, password in admin_passwords.items():
            response = guest.post(
                "/api/login",
                json={"username": username, "password": password},
            )
            self.assertEqual(response.status_code, 200, response.get_json())
            self.assertEqual(guest.get("/api/admin/dashboard").status_code, 200)
            guest.post("/api/logout")
            rejected_legacy_password = guest.post(
                "/api/login",
                json={
                    "username": username,
                    "password": self.application.DEMO_ACCOUNTS[username][0],
                },
            )
            self.assertEqual(rejected_legacy_password.status_code, 401)

    def test_request_lifecycle_and_donor_management(self):
        self.register_and_approve(
            "hospital1@example.com",
            "Hospital One",
            "Hospital_Staff",
            "+1 202 555 0100",
        )
        self.register_and_approve(
            "hospital2@example.com",
            "Hospital Two",
            "Hospital_Staff",
            "+1 202 555 0101",
        )
        self.register_and_approve(
            "bank@example.com",
            "Blood Center",
            "Bank_Staff",
            "+1 202 555 0102",
        )

        self.login("bank@example.com", "donation")
        response = self.client.post(
            "/api/bank-stock",
            json={"bloodType": "A+", "quantity": 5},
        )
        self.assertEqual(response.status_code, 200)

        donor = self.client.post(
            "/api/donors",
            json={"name": "Test Donor", "phone": "+1 202 555 0103"},
        ).get_json()
        response = self.client.delete("/api/donors/{}".format(donor["donor_id"]))
        self.assertEqual(response.status_code, 200)

        self.login("hospital1@example.com", "hospital")
        profile = self.client.get("/api/profile").get_json()["profile"]
        self.assertEqual(profile["phone"], "+1 202 555 0100")
        self.assertGreater(profile["id"], 0)
        request = self.client.post(
            "/api/requests",
            json={
                "bloodType": "A+",
                "quantity": 2,
                "urgency": "critical",
                "contactPhone": "+1 202 555 0199",
                "notes": "Need urgent delivery",
            },
        )
        self.assertEqual(request.status_code, 201, request.get_json())
        request_id = request.get_json()["request_id"]
        request_row = next(
            row
            for row in self.client.get("/api/requests").get_json()["requests"]
            if row["request_id"] == request_id
        )
        self.assertEqual(request_row["urgency"], "critical")
        self.assertEqual(request_row["contact_phone"], "+1 202 555 0199")
        self.assertEqual(request_row["notes"], "Need urgent delivery")
        self.assertEqual(self.client.get("/api/donors").status_code, 403)

        self.login("bank@example.com", "donation")
        response = self.client.post("/api/requests/{}/approve".format(request_id))
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(
            self.client.get("/api/bank-stock").get_json()["stock"][0]["quantity"],
            3,
        )

    def test_cancellation_is_limited_to_request_owner(self):
        self.register_and_approve(
            "hospital1@example.com",
            "Hospital One",
            "Hospital_Staff",
            "+1 202 555 0100",
        )
        self.register_and_approve(
            "hospital2@example.com",
            "Hospital Two",
            "Hospital_Staff",
            "+1 202 555 0101",
        )
        self.login("hospital1@example.com", "hospital")
        request = self.client.post(
            "/api/requests",
            json={"bloodType": "O-", "quantity": 1},
        ).get_json()

        self.login("hospital2@example.com", "hospital")
        response = self.client.post(
            "/api/hospital/requests/{}/cancel".format(request["request_id"])
        )
        self.assertEqual(response.status_code, 409)

        self.login("hospital1@example.com", "hospital")
        response = self.client.post(
            "/api/hospital/requests/{}/cancel".format(request["request_id"])
        )
        self.assertEqual(response.status_code, 200)

    def test_registration_rejects_invalid_contact_data(self):
        response = self.client.post(
            "/api/register",
            json={
                "email": "not-an-email",
                "name": "Hospital",
                "password": "short",
                "phone": "123",
                "role": "Hospital_Staff",
            },
        )
        self.assertEqual(response.status_code, 400)

    def test_production_bootstrap_does_not_seed_demo_organizations(self):
        original_path = self.application.DATABASE_PATH
        original_production_setting = self.application.IS_PRODUCTION
        production_path = Path(self.temp_directory.name, "production.db")
        try:
            self.application.DATABASE_PATH = production_path
            self.application.IS_PRODUCTION = True
            self.application.init_db()
            connection = sqlite3.connect(production_path)
            try:
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM Banks").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM Hospitals").fetchone()[0],
                    0,
                )
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM Blood_Types").fetchone()[0],
                    8,
                )
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM Users WHERE username = 'admin'"
                    ).fetchone()[0],
                    0,
                )
            finally:
                connection.close()
        finally:
            self.application.DATABASE_PATH = original_path
            self.application.IS_PRODUCTION = original_production_setting


if __name__ == "__main__":
    unittest.main()
