# Bloody Web

Blood donation network built with Flask, SQLite, HTML, CSS, JavaScript, and Bootstrap.

## Run locally

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

For a fresh local database, sign in as `admin` with password `admin123`.
Change these credentials before sharing a deployment. Existing staff seed
accounts use the `STAFF_PASSWORD` environment variable (default:
`Blood@123`); newly registered users choose their own passwords.

Local development loads the sample network from
`database/blood_bank_full.sql`. Production imports this bundled dataset into
PostgreSQL once, without replacing the existing system-admin account or
overwriting matching organizations, donors, or stock rows. Imported staff
accounts remain pending approval and use `STAFF_PASSWORD`. This is a one-time
seed import; it does not copy other records from a local SQLite database.
The app applies additive SQLite migrations at startup.

The Egyptian institution records are sourced from the public Kaggle dataset
`ahmedelamir/blood-donor-distribution`. Donor identities and phone numbers are
not imported; only donation-center and hospital organization names are used.

Run the API regression suite with:

```powershell
python -m unittest discover -s tests -v
```

## Deployment

Vercel detects the Flask application from `app.py` and `requirements.txt`.
Connect a Neon PostgreSQL database to the Vercel project using the Neon
Marketplace integration and select its free plan. The integration provides
`DATABASE_URL`, which the app requires for production on Vercel. Local
development continues to use SQLite.

Set these additional environment variables in the Vercel Production
environment:

- `APP_ENV=production`
- `BLOODNET_SECRET_KEY`: a random value of at least 32 characters
- `STAFF_PASSWORD`: a unique staff password

The legacy `admin` account is not created or renamed in Production. Use the
five explicit approved System_Admin accounts listed below. `ADMIN_USERNAME`
and `ADMIN_PASSWORD` are only used for local/development bootstrap and
Preview-style SQLite databases.

The additional `blood_admin`, `network_admin`, `center_admin`,
`hospital_admin`, and `system_admin` Production accounts are disabled unless
you set all five of these as unique Vercel Production Secrets:
`BLOOD_ADMIN_PASSWORD`, `NETWORK_ADMIN_PASSWORD`, `CENTER_ADMIN_PASSWORD`,
`HOSPITAL_ADMIN_PASSWORD`, and `SYSTEM_ADMIN_PASSWORD`. Use passwords of at
least 16 characters, then redeploy. These accounts are created as approved
`System_Admin` users, and password changes in the secrets are applied at
startup. The built-in demo passwords are for local development only.

To enable password recovery, add these environment variables to Vercel
Production and redeploy:

- `ADMIN_RECOVERY_EMAIL`: mailbox used for the system administrator's recovery
- `SMTP_HOST`, `SMTP_USERNAME`, and `SMTP_PASSWORD`: SMTP server credentials
- `SMTP_PORT`: usually `587` for STARTTLS or `465` for implicit TLS
- `SMTP_FROM`: optional sender address; defaults to `SMTP_USERNAME`

Keep SMTP credentials and recovery settings in Vercel Secrets, not in source
control. The reset flow emails a six-digit code that expires after 10 minutes,
allows up to five code attempts, and limits each account to three requests per
hour. Only a hash of each code is stored. Registered staff recover using their
account email; the configured recovery email is mapped to the system admin.
Password recovery returns an unavailable response until SMTP is configured.

Vercel Preview deployments intentionally use their own temporary SQLite
database, even if the Neon integration provides `DATABASE_URL` there. Preview
data is not persistent and cannot modify Production data. A new PostgreSQL
database starts with the admin account, blood types, and the bundled network
dataset. Existing SQLite records are not copied automatically. Neon persists
Production records across Vercel function restarts, while its free compute may
scale to zero when idle. After deployment, verify that `/healthz` returns
`{"ok": true}`.
