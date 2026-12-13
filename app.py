import hashlib
import hmac
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from flask import Flask, jsonify, redirect, request, send_from_directory, session
import psycopg
from psycopg.rows import dict_row
from werkzeug.security import check_password_hash, generate_password_hash


BASE_DIR = Path(__file__).resolve().parent
IS_VERCEL = bool(os.environ.get("VERCEL"))
DATABASE_URL = os.environ.get("DATABASE_URL")


def _should_use_postgres(database_url, is_vercel, vercel_env):
    return bool(database_url) and not (is_vercel and vercel_env == "preview")


IS_POSTGRES = _should_use_postgres(
    DATABASE_URL,
    IS_VERCEL,
    os.environ.get("VERCEL_ENV"),
)
DATABASE_PATH = Path(
    os.environ.get(
        "DATABASE_PATH",
        str(Path("/tmp/bloodnet.db") if IS_VERCEL else BASE_DIR / "instance" / "bloodnet.db"),
    )
)
APP_ENV = os.environ.get(
    "APP_ENV",
    "production" if IS_VERCEL and os.environ.get("VERCEL_ENV") == "production" else "development",
).strip().lower()
IS_PRODUCTION = APP_ENV == "production"
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin").strip()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
STAFF_PASSWORD = os.environ.get("STAFF_PASSWORD", "Blood@123")
SECRET_KEY = os.environ.get("BLOODNET_SECRET_KEY")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ADMIN_RECOVERY_EMAIL = os.environ.get("ADMIN_RECOVERY_EMAIL", "").strip().lower()
SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "").strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USERNAME).strip()
DEMO_ACCOUNTS = {
    "blood_admin": ("Blood@2026", "Bank_Staff"),
    "network_admin": ("Network@2026", "Bank_Staff"),
    "center_admin": ("Center@2026", "Bank_Staff"),
    "hospital_admin": ("Hospital@2026", "Hospital_Staff"),
    "system_admin": ("System@2026", "System_Admin"),
}
PRODUCTION_ADMIN_PASSWORD_ENV_VARS = {
    "blood_admin": "BLOOD_ADMIN_PASSWORD",
    "network_admin": "NETWORK_ADMIN_PASSWORD",
    "center_admin": "CENTER_ADMIN_PASSWORD",
    "hospital_admin": "HOSPITAL_ADMIN_PASSWORD",
    "system_admin": "SYSTEM_ADMIN_PASSWORD",
}
PRODUCTION_ADMIN_PASSWORDS = {
    username: os.environ.get(environment_variable, "")
    for username, environment_variable in PRODUCTION_ADMIN_PASSWORD_ENV_VARS.items()
}


def _validate_production_admin_passwords(passwords):
    configured_passwords = [password for password in passwords.values() if password]
    if not configured_passwords:
        return
    if len(configured_passwords) != len(passwords):
        raise RuntimeError(
            "Set passwords for all five additional admins before enabling them."
        )
    if any(len(password) < 16 for password in configured_passwords):
        raise RuntimeError(
            "Each additional admin password must be at least 16 characters."
        )
    if len(set(configured_passwords)) != len(configured_passwords):
        raise RuntimeError("Each additional admin must have a unique password.")


if not ADMIN_USERNAME:
    raise RuntimeError("ADMIN_USERNAME cannot be empty.")
if APP_ENV not in ("development", "production"):
    raise RuntimeError("APP_ENV must be either 'development' or 'production'.")
if ADMIN_RECOVERY_EMAIL and not EMAIL_PATTERN.fullmatch(ADMIN_RECOVERY_EMAIL):
    raise RuntimeError("ADMIN_RECOVERY_EMAIL must be a valid email address.")
if not 1 <= SMTP_PORT <= 65535:
    raise RuntimeError("SMTP_PORT must be between 1 and 65535.")
if IS_PRODUCTION:
    if not SECRET_KEY or len(SECRET_KEY) < 32:
        raise RuntimeError("Set BLOODNET_SECRET_KEY to a random value of at least 32 characters.")
    if IS_VERCEL and not DATABASE_URL:
        raise RuntimeError("Set DATABASE_URL to a persistent PostgreSQL database on Vercel.")
    if IS_POSTGRES:
        _validate_production_admin_passwords(PRODUCTION_ADMIN_PASSWORDS)

app = Flask(__name__)
app.secret_key = SECRET_KEY or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8),
)


class PostgresConnection:
    def __init__(self, connection):
        self._connection = connection

    def execute(self, query, parameters=None):
        query = query.replace("?", "%s")
        if parameters is None:
            return self._connection.execute(query)
        return self._connection.execute(query, parameters)

    def executemany(self, query, parameters):
        cursor = self._connection.cursor()
        cursor.executemany(query.replace("?", "%s"), parameters)
        return cursor

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


DATABASE_ERRORS = (sqlite3.Error, psycopg.Error)
DATABASE_INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)


def get_db():
    if IS_POSTGRES:
        connection = psycopg.connect(
            DATABASE_URL,
            row_factory=dict_row,
            connect_timeout=10,
        )
        return PostgresConnection(connection)

    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _execute_script(connection, script):
    if IS_POSTGRES:
        for statement in script.split(";"):
            if statement.strip():
                connection.execute(statement)
    else:
        connection.executescript(script)


def _insert_id(connection, query, parameters, id_column):
    if IS_POSTGRES:
        row = connection.execute(
            "{} RETURNING {}".format(query.rstrip().rstrip(";"), id_column),
            parameters,
        ).fetchone()
        return row[id_column]
    return connection.execute(query, parameters).lastrowid


def _sync_production_admin_accounts(connection, accounts):
    for username, password in accounts.items():
        if username == ADMIN_USERNAME:
            raise RuntimeError(
                "An additional admin username cannot match ADMIN_USERNAME."
            )

        password_hash = generate_password_hash(password)
        existing = connection.execute(
            "SELECT user_id FROM Users WHERE username = ?",
            (username,),
        ).fetchone()
        if existing is None:
            _insert_id(
                connection,
                """
                INSERT INTO Users
                    (bank_id, hospital_id, username, password_hash,
                     role, account_status)
                VALUES (NULL, NULL, ?, ?, 'System_Admin', 'Approved')
                """,
                (username, password_hash),
                "user_id",
            )
        else:
            connection.execute(
                """
                UPDATE Users
                SET bank_id = NULL, hospital_id = NULL, password_hash = ?,
                    role = 'System_Admin', account_status = 'Approved'
                WHERE user_id = ?
                """,
                (password_hash, existing["user_id"]),
            )


def _is_valid_phone(value):
    allowed_punctuation = set("+-.() ")
    digits = [character for character in value if character.isdigit()]
    return (
        7 <= len(digits) <= 15
        and all(character.isdigit() or character in allowed_punctuation for character in value)
    )


def _ensure_app_migrations_table(connection):
    timestamp_default = (
        "CURRENT_TIMESTAMP::text" if IS_POSTGRES else "CURRENT_TIMESTAMP"
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS App_Migrations (
            migration_key TEXT PRIMARY KEY,
            applied_at TEXT NOT NULL DEFAULT {}
        )
        """.format(timestamp_default)
    )


def _migrate_database(connection):
    for table in ("Hospitals", "Banks"):
        if IS_POSTGRES:
            columns = {
                row["column_name"]
                for row in connection.execute(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = current_schema() AND table_name = ?",
                    (table.lower(),),
                )
            }
        else:
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info({})".format(table))
            }
        if "phone" not in columns:
            connection.execute("ALTER TABLE {} ADD COLUMN phone TEXT".format(table))

    if IS_POSTGRES:
        columns = {
            row["column_name"]
            for row in connection.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = ?",
                ("requests",),
            )
        }
    else:
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(Requests)")
        }
    request_columns = {
        "urgency": "TEXT NOT NULL DEFAULT 'routine'",
        "contact_phone": "TEXT",
        "notes": "TEXT",
    }
    for name, definition in request_columns.items():
        if name not in columns:
            connection.execute(
                "ALTER TABLE Requests ADD COLUMN {} {}".format(name, definition)
            )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_requests_hospital_date "
        "ON Requests (hospital_id, request_date)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_requests_status_date "
        "ON Requests (status, request_date)"
    )
    if IS_POSTGRES:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS Password_Reset_Codes (
                reset_id SERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES Users(user_id) ON DELETE CASCADE,
                code_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                used INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    else:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS Password_Reset_Codes (
                reset_id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES Users(user_id) ON DELETE CASCADE,
                code_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                used INTEGER NOT NULL DEFAULT 0
            )
            """
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_password_reset_user_created "
        "ON Password_Reset_Codes (user_id, created_at)"
    )
    _ensure_app_migrations_table(connection)
    if IS_POSTGRES:
        transfer_status_migration = connection.execute(
            "SELECT migration_key FROM App_Migrations "
            "WHERE migration_key = ?",
            ("transfers_allow_seed_statuses_v1",),
        ).fetchone()
        if transfer_status_migration is None:
            status_constraints = connection.execute(
                """
                SELECT conname
                FROM pg_constraint
                WHERE conrelid = 'transfers'::regclass
                  AND contype = 'c'
                  AND pg_get_constraintdef(oid) ILIKE '%status%'
                """
            )
            for constraint in status_constraints:
                constraint_name = constraint["conname"].replace('"', '""')
                connection.execute(
                    'ALTER TABLE Transfers DROP CONSTRAINT "{}"'.format(
                        constraint_name
                    )
                )
            connection.execute(
                """
                ALTER TABLE Transfers
                ADD CONSTRAINT transfers_status_check
                CHECK (status IN (
                    'Pending', 'Approved', 'Completed', 'Cancelled', 'Rejected'
                ))
                """
            )
            connection.execute(
                "INSERT INTO App_Migrations (migration_key) VALUES (?)",
                ("transfers_allow_seed_statuses_v1",),
            )


def _remove_registered_personal_organizations(connection):
    bank_names = (
        "حبيبة السيد محمد حسان",
        "habiba elsayed mohamed",
        "test center 2026",
        "zero center test",
    )
    personal_name_patterns = ("%hosam%", "%محمد%", "%yo%")

    for hospital in connection.execute(
        "SELECT hospital_id FROM Hospitals "
        "WHERE LOWER(hospital_name) IN (?, ?, ?, ?, ?) "
        "OR LOWER(hospital_name) LIKE ? OR LOWER(hospital_name) LIKE ? "
        "OR LOWER(hospital_name) LIKE ?",
        (
            "habiba fawzy",
            "حبيبة فوزي",
            "habeba fawzy",
            "habiba",
            "habeba",
            *personal_name_patterns,
        ),
    ).fetchall():
        hospital_id = hospital["hospital_id"]
        connection.execute(
            "DELETE FROM Transfers WHERE to_hospital = ?", (hospital_id,)
        )
        connection.execute(
            "DELETE FROM Requests WHERE hospital_id = ?", (hospital_id,)
        )
        connection.execute(
            "DELETE FROM Hospital_Stock WHERE hospital_id = ?", (hospital_id,)
        )
        connection.execute(
            "DELETE FROM Users WHERE hospital_id = ?", (hospital_id,)
        )
        connection.execute(
            "DELETE FROM Hospitals WHERE hospital_id = ?", (hospital_id,)
        )

    for bank in connection.execute(
        "SELECT bank_id FROM Banks "
        "WHERE LOWER(bank_name) IN (?, ?, ?, ?) "
        "OR LOWER(bank_name) LIKE ? OR LOWER(bank_name) LIKE ? "
        "OR LOWER(bank_name) LIKE ?",
        (*bank_names, *personal_name_patterns),
    ).fetchall():
        bank_id = bank["bank_id"]
        connection.execute(
            "DELETE FROM Transfers WHERE from_bank = ? OR to_bank = ?",
            (bank_id, bank_id),
        )
        connection.execute(
            "DELETE FROM Requests WHERE accepted_by = ?", (bank_id,)
        )
        connection.execute(
            "DELETE FROM Bank_Stock WHERE bank_id = ?", (bank_id,)
        )
        connection.execute(
            "DELETE FROM Users WHERE bank_id = ?", (bank_id,)
        )
        connection.execute(
            "DELETE FROM Banks WHERE bank_id = ?", (bank_id,)
        )


def _import_full_dataset(connection):
    _ensure_app_migrations_table(connection)
    migration_key = "blood_bank_full_dataset_v2_kaggle_egypt"
    applied = connection.execute(
        "SELECT migration_key FROM App_Migrations WHERE migration_key = ?",
        (migration_key,),
    ).fetchone()
    if applied is not None:
        return

    source = sqlite3.connect(":memory:")
    source.row_factory = sqlite3.Row
    try:
        source.executescript(
            (BASE_DIR / "database" / "blood_bank_full.sql").read_text(
                encoding="utf-8"
            )
        )

        bank_ids = {}
        for bank in source.execute(
            "SELECT bank_id, bank_name, city, address, phone FROM Banks"
        ):
            existing = connection.execute(
                "SELECT bank_id FROM Banks WHERE bank_name = ? LIMIT 1",
                (bank["bank_name"],),
            ).fetchone()
            if existing is None:
                bank_id = _insert_id(
                    connection,
                    "INSERT INTO Banks (bank_name, city, address, phone) "
                    "VALUES (?, ?, ?, ?)",
                    (bank["bank_name"], bank["city"], bank["address"], bank["phone"]),
                    "bank_id",
                )
            else:
                bank_id = existing["bank_id"]
            bank_ids[bank["bank_id"]] = bank_id

        hospital_ids = {}
        for hospital in source.execute(
            "SELECT hospital_id, hospital_name, city, address, phone FROM Hospitals"
        ):
            existing = connection.execute(
                "SELECT hospital_id FROM Hospitals WHERE hospital_name = ? LIMIT 1",
                (hospital["hospital_name"],),
            ).fetchone()
            if existing is None:
                hospital_id = _insert_id(
                    connection,
                    "INSERT INTO Hospitals "
                    "(hospital_name, city, address, phone) VALUES (?, ?, ?, ?)",
                    (
                        hospital["hospital_name"],
                        hospital["city"],
                        hospital["address"],
                        hospital["phone"],
                    ),
                    "hospital_id",
                )
            else:
                hospital_id = existing["hospital_id"]
            hospital_ids[hospital["hospital_id"]] = hospital_id

        blood_type_ids = {}
        for blood_type in source.execute(
            "SELECT type_id, type_name FROM Blood_Types"
        ):
            existing = connection.execute(
                "SELECT type_id FROM Blood_Types WHERE type_name = ? LIMIT 1",
                (blood_type["type_name"],),
            ).fetchone()
            if existing is None:
                type_id = _insert_id(
                    connection,
                    "INSERT INTO Blood_Types (type_name) VALUES (?)",
                    (blood_type["type_name"],),
                    "type_id",
                )
            else:
                type_id = existing["type_id"]
            blood_type_ids[blood_type["type_id"]] = type_id

        system_admin = connection.execute(
            "SELECT user_id FROM Users WHERE role = 'System_Admin' "
            "ORDER BY user_id LIMIT 1"
        ).fetchone()
        if system_admin is None:
            raise RuntimeError(
                "Cannot import the production dataset without a system admin account."
            )

        user_ids = {}
        for user in source.execute(
            """
            SELECT user_id, bank_id, hospital_id, username, role,
                   account_status, created_at
            FROM Users
            """
        ):
            if user["role"] == "System_Admin":
                user_ids[user["user_id"]] = system_admin["user_id"]
                continue

            existing = connection.execute(
                "SELECT user_id FROM Users WHERE username = ? LIMIT 1",
                (user["username"],),
            ).fetchone()
            if existing is None:
                bank_id = bank_ids.get(user["bank_id"])
                hospital_id = hospital_ids.get(user["hospital_id"])
                if user["role"] == "Bank_Staff" and bank_id is None:
                    raise RuntimeError(
                        "A seeded bank account references a missing bank."
                    )
                if user["role"] == "Hospital_Staff" and hospital_id is None:
                    raise RuntimeError(
                        "A seeded hospital account references a missing hospital."
                    )
                user_id = _insert_id(
                    connection,
                    """
                    INSERT INTO Users
                        (bank_id, hospital_id, username, password_hash,
                         role, account_status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        bank_id,
                        hospital_id,
                        user["username"],
                        generate_password_hash(STAFF_PASSWORD),
                        user["role"],
                        user["account_status"],
                        user["created_at"],
                    ),
                    "user_id",
                )
            else:
                user_id = existing["user_id"]
            user_ids[user["user_id"]] = user_id

        for donor in source.execute(
            "SELECT donor_name, phone FROM Donors"
        ):
            if donor["phone"] is None:
                existing = connection.execute(
                    "SELECT donor_id FROM Donors "
                    "WHERE donor_name = ? AND phone IS NULL LIMIT 1",
                    (donor["donor_name"],),
                ).fetchone()
            else:
                existing = connection.execute(
                    "SELECT donor_id FROM Donors "
                    "WHERE donor_name = ? AND phone = ? LIMIT 1",
                    (donor["donor_name"], donor["phone"]),
                ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO Donors (donor_name, phone) VALUES (?, ?)",
                    (donor["donor_name"], donor["phone"]),
                )

        for stock in source.execute(
            "SELECT bank_id, type_id, quantity FROM Bank_Stock"
        ):
            connection.execute(
                """
                INSERT INTO Bank_Stock (bank_id, type_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT (bank_id, type_id) DO NOTHING
                """,
                (
                    bank_ids[stock["bank_id"]],
                    blood_type_ids[stock["type_id"]],
                    stock["quantity"],
                ),
            )

        for stock in source.execute(
            "SELECT hospital_id, type_id, quantity FROM Hospital_Stock"
        ):
            connection.execute(
                """
                INSERT INTO Hospital_Stock (hospital_id, type_id, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT (hospital_id, type_id) DO NOTHING
                """,
                (
                    hospital_ids[stock["hospital_id"]],
                    blood_type_ids[stock["type_id"]],
                    stock["quantity"],
                ),
            )

        for transfer in source.execute(
            """
            SELECT request_id, from_bank, to_bank, to_hospital, type_id,
                   created_by, quantity, status, created_at
            FROM Transfers
            """
        ):
            connection.execute(
                """
                INSERT INTO Transfers
                    (request_id, from_bank, to_bank, to_hospital, type_id,
                     created_by, quantity, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    transfer["request_id"],
                    bank_ids[transfer["from_bank"]],
                    bank_ids.get(transfer["to_bank"]),
                    hospital_ids.get(transfer["to_hospital"]),
                    blood_type_ids[transfer["type_id"]],
                    user_ids[transfer["created_by"]],
                    transfer["quantity"],
                    transfer["status"],
                    transfer["created_at"],
                ),
            )

        connection.execute(
            "INSERT INTO App_Migrations (migration_key) VALUES (?)",
            (migration_key,),
        )
    finally:
        source.close()


def _password_reset_code_hash(code):
    return hmac.new(
        str(app.secret_key).encode("utf-8"),
        code.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def _find_password_reset_user(connection, email):
    if ADMIN_RECOVERY_EMAIL and email == ADMIN_RECOVERY_EMAIL:
        admin = connection.execute(
            "SELECT user_id FROM Users WHERE role = 'System_Admin' "
            "ORDER BY user_id LIMIT 1"
        ).fetchone()
        if admin is not None:
            return admin
    return connection.execute(
        "SELECT user_id FROM Users WHERE LOWER(username) = ? LIMIT 1",
        (email,),
    ).fetchone()


def _email_delivery_configured():
    return all((SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, SMTP_FROM))


def _send_password_reset_email(recipient, code):
    if not _email_delivery_configured():
        raise RuntimeError("Password reset email delivery is not configured.")

    message = EmailMessage()
    message["Subject"] = "Your Bloody Web password reset code"
    message["From"] = SMTP_FROM
    message["To"] = recipient
    message.set_content(
        "Your Bloody Web password reset code is {}.\n"
        "It expires in 10 minutes. If you did not request this, ignore this email."
        .format(code)
    )

    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(
            SMTP_HOST,
            SMTP_PORT,
            timeout=10,
            context=ssl.create_default_context(),
        ) as server:
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(message)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls(context=ssl.create_default_context())
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(message)


def init_db():
    connection = get_db()
    try:
        schema_path = BASE_DIR / "database" / (
            "schema_postgres.sql" if IS_POSTGRES else "schema.sql"
        )
        full_sql_path = BASE_DIR / "database" / "blood_bank_full.sql"

        if IS_POSTGRES:
            connection.execute("SELECT pg_advisory_xact_lock(1539026741)")
            has_users_table = connection.execute(
                "SELECT to_regclass('users') AS table_name"
            ).fetchone()["table_name"]
        else:
            has_users_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'Users'"
            ).fetchone()
        is_new_database = has_users_table is None

        if is_new_database:
            if not IS_PRODUCTION and not IS_POSTGRES and full_sql_path.exists():
                _execute_script(
                    connection,
                    full_sql_path.read_text(encoding="utf-8"),
                )
            else:
                _execute_script(
                    connection,
                    schema_path.read_text(encoding="utf-8"),
                )
                seed_path = BASE_DIR / "database" / (
                    "seed_postgres.sql" if IS_POSTGRES else "seed.sql"
                )
                _execute_script(
                    connection,
                    seed_path.read_text(encoding="utf-8"),
                )

        if not IS_PRODUCTION:
            admin = connection.execute(
                "SELECT user_id, role FROM Users WHERE username = ?",
                (ADMIN_USERNAME,),
            ).fetchone()
            if admin is not None and admin["role"] != "System_Admin":
                raise RuntimeError(
                    "ADMIN_USERNAME is already assigned to a non-admin account."
                )
            if admin is None:
                admin = connection.execute(
                    "SELECT user_id, role FROM Users WHERE role = 'System_Admin' "
                    "ORDER BY user_id LIMIT 1"
                ).fetchone()
                if admin is not None:
                    connection.execute(
                        "UPDATE Users SET username = ? WHERE user_id = ?",
                        (ADMIN_USERNAME, admin["user_id"]),
                    )
                else:
                    admin_id = _insert_id(
                        connection,
                        """
                        INSERT INTO Users
                            (bank_id, hospital_id, username, password_hash, role, account_status)
                        VALUES (NULL, NULL, ?, ?, 'System_Admin', 'Approved')
                        """,
                        (ADMIN_USERNAME, generate_password_hash(ADMIN_PASSWORD)),
                        "user_id",
                    )
                    admin = {"user_id": admin_id}

            connection.execute(
                "UPDATE Users SET password_hash = ? WHERE user_id = ?",
                (generate_password_hash(ADMIN_PASSWORD), admin["user_id"]),
            )
        if (
            IS_POSTGRES
            and IS_PRODUCTION
            and any(PRODUCTION_ADMIN_PASSWORDS.values())
        ):
            _sync_production_admin_accounts(connection, PRODUCTION_ADMIN_PASSWORDS)
        connection.execute(
            "UPDATE Users SET password_hash = ? "
            "WHERE role IN ('Bank_Staff', 'Hospital_Staff') AND username NOT LIKE ?",
            (generate_password_hash(STAFF_PASSWORD), "%@%"),
        )

        if not IS_PRODUCTION and not IS_POSTGRES:
            first_bank = connection.execute(
                "SELECT bank_id FROM Banks ORDER BY bank_id LIMIT 1"
            ).fetchone()
            first_hospital = connection.execute(
                "SELECT hospital_id FROM Hospitals ORDER BY hospital_id LIMIT 1"
            ).fetchone()
            bank_id = first_bank["bank_id"] if first_bank is not None else None
            hospital_id = (
                first_hospital["hospital_id"] if first_hospital is not None else None
            )
            for username, (password, role) in DEMO_ACCOUNTS.items():
                user = connection.execute(
                    "SELECT user_id FROM Users WHERE username = ?",
                    (username,),
                ).fetchone()
                role_bank_id = bank_id if role == "Bank_Staff" else None
                role_hospital_id = hospital_id if role == "Hospital_Staff" else None
                if user is None:
                    connection.execute(
                        """
                        INSERT INTO Users
                            (bank_id, hospital_id, username, password_hash, role, account_status)
                        VALUES (?, ?, ?, ?, ?, 'Approved')
                        """,
                        (
                            role_bank_id,
                            role_hospital_id,
                            username,
                            generate_password_hash(password),
                            role,
                        ),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE Users
                        SET password_hash = ?, role = ?, bank_id = ?, hospital_id = ?,
                            account_status = 'Approved'
                        WHERE user_id = ?
                        """,
                        (
                            generate_password_hash(password),
                            role,
                            role_bank_id,
                            role_hospital_id,
                            user["user_id"],
                        ),
                    )

        _migrate_database(connection)
        _remove_registered_personal_organizations(connection)
        if IS_POSTGRES:
            _import_full_dataset(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


with app.app_context():
    init_db()


@app.route("/")
def index():
    return send_from_directory(BASE_DIR / "html", "index.html")


@app.route("/index.html")
def index_alias():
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


@app.route("/vendor/<path:filename>")
def vendor_files(filename):
    return send_from_directory(BASE_DIR / "vendor", filename)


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


@app.get("/healthz")
def health_check():
    connection = get_db()
    try:
        connection.execute("SELECT 1")
    except DATABASE_ERRORS:
        connection.close()
        return jsonify({"ok": False}), 503
    connection.close()
    return jsonify({"ok": True})


@app.post("/api/login")
def login():
    data = request.get_json(silent=True) or request.form
    username = str(
        data.get("username")
        or data.get("email")
        or ""
    ).strip()
    password = str(data.get("password") or "")
    selected_role = str(
        data.get("accountRole")
        or ""
    )

    connection = get_db()
    user = connection.execute(
        "SELECT * FROM Users WHERE username = ?",
        (username,),
    ).fetchone()
    connection.close()

    password_is_valid = user is not None and check_password_hash(
        user["password_hash"],
        password,
    )
    if user is None or not password_is_valid:
        return jsonify({"ok": False, "message": "Invalid username or password."}), 401
    if user["account_status"] != "Approved":
        return jsonify({"ok": False, "message": "This account is not approved yet."}), 403

    session.clear()
    session.permanent = True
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
    if not name or not username or len(username) > 50 or len(password) < 8:
        return jsonify({"ok": False, "message": "Complete all required fields. Passwords must be at least 8 characters."}), 400
    if not EMAIL_PATTERN.fullmatch(username):
        return jsonify({"ok": False, "message": "Enter a valid email address."}), 400
    if not _is_valid_phone(phone) or len(phone) > 40:
        return jsonify({"ok": False, "message": "Enter a valid phone number."}), 400

    connection = get_db()
    try:
        if role == "Hospital_Staff":
            hospital_id = _insert_id(
                connection,
                """
                INSERT INTO Hospitals (hospital_name, city, address, phone)
                VALUES (?, ?, ?, ?)
                """,
                (
                    name,
                    str(data.get("city") or "Not set"),
                    str(data.get("address") or ""),
                    phone,
                ),
                "hospital_id",
            )
            bank_id = None
            type_ids = connection.execute(
                "SELECT type_id FROM Blood_Types"
            ).fetchall()
            connection.executemany(
                """
                INSERT INTO Hospital_Stock (hospital_id, type_id, quantity)
                VALUES (?, ?, 0)
                """,
                [(hospital_id, blood_type["type_id"]) for blood_type in type_ids],
            )
        else:
            bank_id = _insert_id(
                connection,
                """
                INSERT INTO Banks (bank_name, city, address, phone)
                VALUES (?, ?, ?, ?)
                """,
                (
                    name,
                    str(data.get("city") or "Not set"),
                    str(data.get("address") or ""),
                    phone,
                ),
                "bank_id",
            )
            hospital_id = None
            type_ids = connection.execute(
                "SELECT type_id FROM Blood_Types"
            ).fetchall()
            connection.executemany(
                """
                INSERT INTO Bank_Stock (bank_id, type_id, quantity)
                VALUES (?, ?, 0)
                """,
                [(bank_id, blood_type["type_id"]) for blood_type in type_ids],
            )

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
    except DATABASE_INTEGRITY_ERRORS:
        connection.rollback()
        return jsonify({"ok": False, "message": "This username is already registered."}), 409
    finally:
        connection.close()

    return jsonify({"ok": True, "message": "Account created and waiting for approval."}), 201


@app.post("/api/password-reset/request")
def request_password_reset():
    if not _email_delivery_configured():
        return jsonify({
            "ok": False,
            "message": "Password recovery is not available until email delivery is configured.",
        }), 503

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form
    email = str(data.get("email") or "").strip().lower()
    if not EMAIL_PATTERN.fullmatch(email):
        return jsonify({"ok": False, "message": "Enter a valid email address."}), 400

    connection = get_db()
    try:
        user = _find_password_reset_user(connection, email)
        if user is None:
            return jsonify({
                "ok": True,
                "message": "If an account exists for that email, a reset code has been sent.",
            })

        now = datetime.now(timezone.utc)
        created_at = now.isoformat()
        expires_at = (now + timedelta(minutes=10)).isoformat()
        rate_limit_start = (now - timedelta(hours=1)).isoformat()
        recent_codes = connection.execute(
            "SELECT COUNT(*) AS code_count FROM Password_Reset_Codes "
            "WHERE user_id = ? AND created_at >= ?",
            (user["user_id"], rate_limit_start),
        ).fetchone()["code_count"]
        if recent_codes >= 3:
            return jsonify({
                "ok": True,
                "message": "If an account exists for that email, a reset code has been sent.",
            })

        code = "{:06d}".format(secrets.randbelow(1_000_000))
        connection.execute(
            "UPDATE Password_Reset_Codes SET used = 1 "
            "WHERE user_id = ? AND used = 0",
            (user["user_id"],),
        )
        reset_id = _insert_id(
            connection,
            """
            INSERT INTO Password_Reset_Codes
                (user_id, code_hash, created_at, expires_at, attempts, used)
            VALUES (?, ?, ?, ?, 0, 0)
            """,
            (
                user["user_id"],
                _password_reset_code_hash(code),
                created_at,
                expires_at,
            ),
            "reset_id",
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    try:
        _send_password_reset_email(email, code)
    except (OSError, smtplib.SMTPException):
        app.logger.exception(
            "Password reset email delivery failed for user_id=%s",
            user["user_id"],
        )
        connection = get_db()
        try:
            connection.execute(
                "UPDATE Password_Reset_Codes SET used = 1 WHERE reset_id = ?",
                (reset_id,),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()
        return jsonify({
            "ok": False,
            "message": "We could not send the reset code right now. Try again later.",
        }), 503

    return jsonify({
        "ok": True,
        "message": "If an account exists for that email, a reset code has been sent.",
    })


@app.post("/api/password-reset/confirm")
def confirm_password_reset():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        data = request.form
    email = str(data.get("email") or "").strip().lower()
    code = str(data.get("code") or "").strip()
    new_password = str(data.get("new_password") or "")
    if (
        not EMAIL_PATTERN.fullmatch(email)
        or not re.fullmatch(r"\d{6}", code)
        or len(new_password) < 8
        or len(new_password) > 128
    ):
        return jsonify({
            "ok": False,
            "message": "Enter a valid email, six-digit code, and password of at least 8 characters.",
        }), 400

    connection = get_db()
    try:
        user = _find_password_reset_user(connection, email)
        if user is None:
            return jsonify({
                "ok": False,
                "message": "The reset code is invalid or expired.",
            }), 400

        now = datetime.now(timezone.utc).isoformat()
        lock_clause = " FOR UPDATE" if IS_POSTGRES else ""
        reset = connection.execute(
            "SELECT reset_id, code_hash, attempts FROM Password_Reset_Codes "
            "WHERE user_id = ? AND used = 0 AND expires_at > ? "
            "ORDER BY created_at DESC, reset_id DESC LIMIT 1" + lock_clause,
            (user["user_id"], now),
        ).fetchone()
        if reset is None:
            return jsonify({
                "ok": False,
                "message": "The reset code is invalid or expired.",
            }), 400

        if not hmac.compare_digest(
            reset["code_hash"],
            _password_reset_code_hash(code),
        ):
            attempts = reset["attempts"] + 1
            connection.execute(
                "UPDATE Password_Reset_Codes SET attempts = ?, used = ? "
                "WHERE reset_id = ?",
                (attempts, 1 if attempts >= 5 else 0, reset["reset_id"]),
            )
            connection.commit()
            return jsonify({
                "ok": False,
                "message": "The reset code is invalid or expired.",
            }), 400

        connection.execute(
            "UPDATE Users SET password_hash = ? WHERE user_id = ?",
            (generate_password_hash(new_password), user["user_id"]),
        )
        connection.execute(
            "UPDATE Password_Reset_Codes SET used = 1 "
            "WHERE user_id = ? AND used = 0",
            (user["user_id"],),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    return jsonify({"ok": True, "message": "Password reset successfully."})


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


@app.route("/api/profile", methods=["GET", "PUT"])
def organization_profile():
    if "user_id" not in session:
        return jsonify({"ok": False, "message": "Login required."}), 401

    connection = get_db()
    user = connection.execute(
        "SELECT user_id, hospital_id, bank_id, username, role FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if user is None:
        connection.close()
        return jsonify({"ok": False, "message": "Account not found."}), 404

    if request.method == "GET":
        if user["role"] == "Hospital_Staff" and user["hospital_id"] is not None:
            profile = connection.execute(
                """
                SELECT hospital_id AS id, hospital_name AS name, city, address, phone
                FROM Hospitals WHERE hospital_id = ?
                """,
                (user["hospital_id"],),
            ).fetchone()
        elif user["role"] == "Bank_Staff" and user["bank_id"] is not None:
            profile = connection.execute(
                """
                SELECT bank_id AS id, bank_name AS name, city, address, phone
                FROM Banks WHERE bank_id = ?
                """,
                (user["bank_id"],),
            ).fetchone()
        else:
            profile = None
        connection.close()
        if profile is None:
            return jsonify({"ok": False, "message": "Organization profile not found."}), 404
        return jsonify({"ok": True, "profile": dict(profile), "role": user["role"]})

    data = request.get_json(silent=True) or request.form
    name = str(data.get("name") or "").strip()
    city = str(data.get("city") or "").strip()
    address = str(data.get("address") or "").strip()
    phone = str(data.get("phone") or "").strip()
    if not name or not city:
        connection.close()
        return jsonify({"ok": False, "message": "Name and city are required."}), 400
    if phone and (not _is_valid_phone(phone) or len(phone) > 40):
        connection.close()
        return jsonify({"ok": False, "message": "Enter a valid phone number."}), 400

    if user["role"] == "Hospital_Staff" and user["hospital_id"] is not None:
        connection.execute(
            """
            UPDATE Hospitals SET hospital_name = ?, city = ?, address = ?, phone = ?
            WHERE hospital_id = ?
            """,
            (name, city, address or None, phone or None, user["hospital_id"]),
        )
    elif user["role"] == "Bank_Staff" and user["bank_id"] is not None:
        connection.execute(
            """
            UPDATE Banks SET bank_name = ?, city = ?, address = ?, phone = ?
            WHERE bank_id = ?
            """,
            (name, city, address or None, phone or None, user["bank_id"]),
        )
    else:
        connection.close()
        return jsonify({"ok": False, "message": "Organization profile not found."}), 404
    connection.commit()
    connection.close()
    return jsonify({"ok": True})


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
        SELECT u.user_id, u.username, u.role, u.account_status, u.created_at,
               COALESCE(h.hospital_name, b.bank_name) AS organization_name,
               COALESCE(h.phone, b.phone) AS phone
        FROM Users u
        LEFT JOIN Hospitals h ON h.hospital_id = u.hospital_id
        LEFT JOIN Banks b ON b.bank_id = u.bank_id
        WHERE u.account_status = 'Pending'
        ORDER BY u.created_at DESC
        """
    ).fetchall()
    requests = connection.execute(
        """
        SELECT r.request_id, h.hospital_name, bt.type_name, r.quantity,
               r.urgency, r.request_date, r.status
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
        """
        UPDATE Users SET account_status = ?
        WHERE user_id = ? AND role IN ('Bank_Staff', 'Hospital_Staff')
          AND account_status = 'Pending'
        """,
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
    if session.get("role") not in ("Bank_Staff", "System_Admin"):
        return jsonify({"ok": False, "message": "Staff access required."}), 403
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
    donor_id = _insert_id(
        connection,
        "INSERT INTO Donors (donor_name, phone) VALUES (?, ?)",
        (name, phone or None),
        "donor_id",
    )
    connection.commit()
    connection.close()
    return jsonify({"ok": True, "donor_id": donor_id}), 201


@app.delete("/api/donors/<int:donor_id>")
def delete_donor(donor_id):
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403

    connection = get_db()
    cursor = connection.execute(
        "DELETE FROM Donors WHERE donor_id = ?",
        (donor_id,),
    )
    connection.commit()
    connection.close()
    if cursor.rowcount == 0:
        return jsonify({"ok": False, "message": "Donor not found."}), 404
    return jsonify({"ok": True})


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


@app.get("/api/hospital-stock")
def hospital_stock():
    if session.get("role") != "Hospital_Staff":
        return jsonify({"ok": False, "message": "Hospital staff access required."}), 403
    connection = get_db()
    hospital = connection.execute(
        "SELECT hospital_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if hospital is None:
        connection.close()
        return jsonify({"ok": False, "message": "Hospital profile not found."}), 400
    rows = connection.execute(
        """
        SELECT bt.type_name, COALESCE(hs.quantity, 0) AS quantity
        FROM Blood_Types bt
        LEFT JOIN Hospital_Stock hs
          ON hs.type_id = bt.type_id AND hs.hospital_id = ?
        ORDER BY bt.type_id
        """,
        (hospital["hospital_id"],),
    ).fetchall()
    connection.close()
    return jsonify({"stock": [dict(row) for row in rows]})


@app.post("/api/bank-stock")
def update_bank_stock():
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    data = request.get_json(silent=True) or request.form
    blood_type = str(data.get("bloodType") or "").strip()
    quantity_value = data.get("quantity")
    try:
        if isinstance(quantity_value, bool):
            raise ValueError
        quantity = int(quantity_value)
        if str(quantity_value).strip() != str(quantity):
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Quantity must be a whole number."}), 400
    if quantity < 0:
        return jsonify({"ok": False, "message": "Quantity cannot be negative."}), 400
    if quantity > 1000000:
        return jsonify({"ok": False, "message": "Quantity cannot exceed 1,000,000 units."}), 400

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
    user = connection.execute(
        "SELECT hospital_id, bank_id, role FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if user is None:
        connection.close()
        return jsonify({"ok": False, "message": "Account not found."}), 404

    where_clause = ""
    parameters = []
    if session.get("role") == "Hospital_Staff":
        where_clause = "WHERE r.hospital_id = ?"
        parameters.append(user["hospital_id"])
    elif session.get("role") == "Bank_Staff":
        where_clause = "WHERE r.status = 'Pending' OR r.accepted_by = ?"
        parameters.append(user["bank_id"])

    rows = connection.execute(
        """
        SELECT r.request_id, h.hospital_name, bt.type_name, r.quantity,
               r.urgency, r.contact_phone, r.notes,
               r.request_date, r.status, r.accepted_by
        FROM Requests r
        JOIN Hospitals h ON h.hospital_id = r.hospital_id
        JOIN Blood_Types bt ON bt.type_id = r.type_id
        """ + where_clause + """
        ORDER BY r.request_date DESC
        """,
        parameters,
    ).fetchall()
    connection.close()
    return jsonify({"requests": [dict(row) for row in rows]})


@app.post("/api/requests")
def create_request():
    if session.get("role") != "Hospital_Staff":
        return jsonify({"ok": False, "message": "Hospital staff access required."}), 403
    data = request.get_json(silent=True) or request.form
    blood_type = str(data.get("bloodType") or data.get("type_name") or "").strip()
    quantity_value = data.get("quantity") or data.get("units")
    try:
        if isinstance(quantity_value, bool):
            raise ValueError
        quantity = int(quantity_value)
        if str(quantity_value).strip() != str(quantity):
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Quantity must be a whole number."}), 400
    if quantity < 1 or quantity > 999:
        return jsonify({"ok": False, "message": "Quantity must be between 1 and 999."}), 400
    urgency = str(data.get("urgency") or "routine").strip().lower()
    contact_phone = str(data.get("contactPhone") or "").strip()
    notes = str(data.get("notes") or "").strip()
    if urgency not in ("routine", "urgent", "critical"):
        return jsonify({"ok": False, "message": "Select a valid request priority."}), 400
    if contact_phone and (
        not _is_valid_phone(contact_phone) or len(contact_phone) > 40
    ):
        return jsonify({"ok": False, "message": "Enter a valid contact phone number."}), 400
    if len(notes) > 1000:
        return jsonify({"ok": False, "message": "Notes cannot exceed 1000 characters."}), 400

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

    request_id = _insert_id(
        connection,
        """
        INSERT INTO Requests
            (hospital_id, type_id, created_by, accepted_by, quantity,
             urgency, contact_phone, notes, status)
        VALUES (?, ?, ?, NULL, ?, ?, ?, ?, 'Pending')
        """,
        (
            user["hospital_id"],
            blood["type_id"],
            session["user_id"],
            quantity,
            urgency,
            contact_phone or None,
            notes or None,
        ),
        "request_id",
    )
    connection.commit()
    connection.close()
    return jsonify({"ok": True, "request_id": request_id}), 201


@app.post("/api/hospital/requests/<int:request_id>/cancel")
def cancel_hospital_request(request_id):
    if session.get("role") != "Hospital_Staff":
        return jsonify({"ok": False, "message": "Hospital staff access required."}), 403

    connection = get_db()
    cursor = connection.execute(
        """
        UPDATE Requests
        SET status = 'Cancelled', accepted_by = NULL
        WHERE request_id = ? AND created_by = ? AND status = 'Pending'
        """,
        (request_id, session["user_id"]),
    )
    connection.commit()
    connection.close()
    if cursor.rowcount == 0:
        return jsonify({
            "ok": False,
            "message": "Request is not pending or does not belong to this hospital.",
        }), 409
    return jsonify({"ok": True, "status": "Cancelled"})


@app.post("/api/requests/<int:request_id>/<action>")
def review_request(request_id, action):
    if session.get("role") != "Bank_Staff":
        return jsonify({"ok": False, "message": "Bank staff access required."}), 403
    if action not in ("approve", "cancel"):
        return jsonify({"ok": False, "message": "Invalid action."}), 400

    connection = get_db()
    bank = connection.execute(
        "SELECT bank_id FROM Users WHERE user_id = ?",
        (session["user_id"],),
    ).fetchone()
    if bank is None:
        connection.close()
        return jsonify({"ok": False, "message": "Bank profile not found."}), 400

    if action == "cancel":
        cursor = connection.execute(
            "UPDATE Requests SET status = 'Cancelled', accepted_by = NULL "
            "WHERE request_id = ? AND status = 'Pending'",
            (request_id,),
        )
        connection.commit()
        connection.close()
        if cursor.rowcount == 0:
            return jsonify({"ok": False, "message": "Request is not pending."}), 409
        return jsonify({"ok": True, "status": "Cancelled"})

    pending_request = connection.execute(
        """
        SELECT request_id, hospital_id, type_id, quantity, status
        FROM Requests
        WHERE request_id = ? AND status = 'Pending'
        """,
        (request_id,),
    ).fetchone()
    if pending_request is None:
        connection.close()
        return jsonify({"ok": False, "message": "Request is not pending."}), 409

    stock = connection.execute(
        """
        SELECT quantity FROM Bank_Stock
        WHERE bank_id = ? AND type_id = ?
        """,
        (bank["bank_id"], pending_request["type_id"]),
    ).fetchone()
    available = stock["quantity"] if stock is not None else 0
    if available < pending_request["quantity"]:
        connection.close()
        return jsonify({
            "ok": False,
            "message": "Not enough blood in this bank's stock.",
            "available": available,
            "requested": pending_request["quantity"],
        }), 409

    try:
        stock_update = connection.execute(
            """
            UPDATE Bank_Stock
            SET quantity = quantity - ?
            WHERE bank_id = ? AND type_id = ? AND quantity >= ?
            """,
            (
                pending_request["quantity"],
                bank["bank_id"],
                pending_request["type_id"],
                pending_request["quantity"],
            ),
        )
        if stock_update.rowcount == 0:
            raise sqlite3.IntegrityError("Insufficient stock")
        cursor = connection.execute(
            """
            UPDATE Requests
            SET status = 'Approved', accepted_by = ?
            WHERE request_id = ? AND status = 'Pending'
            """,
            (bank["bank_id"], request_id),
        )
        if cursor.rowcount == 0:
            raise sqlite3.IntegrityError("Request is no longer pending")
        connection.execute(
            """
            INSERT INTO Hospital_Stock (hospital_id, type_id, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(hospital_id, type_id)
            DO UPDATE SET quantity = Hospital_Stock.quantity + excluded.quantity
            """,
            (
                pending_request["hospital_id"],
                pending_request["type_id"],
                pending_request["quantity"],
            ),
        )
        connection.execute(
            """
            INSERT INTO Transfers
                (request_id, from_bank, to_bank, to_hospital, type_id,
                 created_by, quantity, status)
            VALUES (?, ?, NULL, ?, ?, ?, ?, 'Completed')
            """,
            (
                request_id,
                bank["bank_id"],
                pending_request["hospital_id"],
                pending_request["type_id"],
                session["user_id"],
                pending_request["quantity"],
            ),
        )
        connection.commit()
    except DATABASE_INTEGRITY_ERRORS:
        connection.rollback()
        connection.close()
        return jsonify({"ok": False, "message": "Could not complete the transfer."}), 409
    connection.close()
    if cursor.rowcount == 0:
        return jsonify({"ok": False, "message": "Request is not pending."}), 409
    return jsonify({"ok": True, "status": "Approved", "transfer": "Completed"})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=False,
    )
