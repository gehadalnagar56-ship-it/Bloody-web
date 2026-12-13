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

The Render Blueprint uses the free web-service plan and provides a stable
`onrender.com` URL after deployment. Free services can sleep when idle, and
their filesystem is temporary, so the SQLite database can be lost when the
service restarts or is redeployed. Use a paid service with a persistent disk
before storing data that must be retained.

To deploy, push this repository to GitHub, create a Render Blueprint from the
repository using `render.yaml`, and apply it. Production requires
`APP_ENV=production`, a random `BLOODNET_SECRET_KEY` (at least 32 characters),
and an `ADMIN_PASSWORD` of at least 12 characters; the Blueprint generates
these secrets. Retrieve the generated `ADMIN_PASSWORD` from the service's
environment settings and sign in as `admin`. A new production database
contains only the administrator and blood types, so register and approve the
real organizations after deployment. Verify that `/healthz` returns
`{"ok": true}` before sharing the service URL.
