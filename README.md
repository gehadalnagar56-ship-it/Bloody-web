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
`database/blood_bank_full.sql`. A fresh production database starts without demo
organizations or requests. The app applies additive SQLite migrations at
startup.

Run the API regression suite with:

```powershell
python -m unittest discover -s tests -v
```

## Deployment

## Live demo

- https://broker-enters-jelsoft-broken.trycloudflare.com
- `blood_admin` / `Blood@2026`
- `network_admin` / `Network@2026`
- `center_admin` / `Center@2026`
- `hospital_admin` / `Hospital@2026`
- `system_admin` / `System@2026`
- `admin` / `admin123`

The demo is served through an active Cloudflare Tunnel to the local production
database. Registered organizations and approved accounts are stored in SQLite.

The project includes `render.yaml`, `Procfile`, and `requirements.txt` for
Render deployment. Production requires `APP_ENV=production`, a random
`BLOODNET_SECRET_KEY` (at least 32 characters), and an `ADMIN_PASSWORD` of at
least 12 characters. The Render blueprint generates these secrets and uses a
paid `0.5c-512mb` web service because persistent disks are not available on
free services. SQLite on the attached disk is a single-instance setup; use a
managed database before scaling to multiple instances. Password reset email
delivery is not configured; users must contact the administrator.

To deploy, push the repository to GitHub, create a Render Blueprint from that
repository, and apply the `render.yaml` configuration. Retrieve the generated
`ADMIN_PASSWORD` from the service's environment settings and sign in as
`admin`. A new production database contains only the administrator and blood
types, so register and approve the real organizations after deployment.
Verify that `/healthz` returns `{"ok": true}` before sharing the service URL.
