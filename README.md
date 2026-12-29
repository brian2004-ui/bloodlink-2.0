# BloodLink 2.0

Coordinate red cell donation requests between verified hospitals and volunteers. Use synthetic data until the clinical, privacy and operational reviews in [the release report](REPORT.md) are complete.

## Run locally

Use Python 3.12 and pip. From the repository root on Linux or macOS run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed
python manage.py createsuperuser
python manage.py runserver
```

Visit http://127.0.0.1:8000/. On Windows use PowerShell with `.venv\Scripts\Activate.ps1`. Seed is optional and requires an empty development database. It creates synthetic Nairobi records with unusable passwords. Register new donor and hospital accounts through the homepage. Use a lowercase admin identifier. No credentials ship with the project.

[Environment options](.env.example) are read from process variables. Export them before starting the service. Development defaults to SQLite, an ignored local signing key, and password recovery emails written to the private .mail directory. Never expose the repository root through a web server.

## Operating the network

1. An administrator signs in at /accounts/login/ and opens /dashboard/. Independently validate hospital credentials, address and phone before approving. Use /admin/ for account changes, suspension, verification, assessment records, notifications and audit events. Pausing verification cancels current requests. Staff with narrower permissions can use Django administration.
2. A verified hospital chooses **New request**, enters the recipient group, number of units, priority, instructions and deadline in UTC. Never enter patient identifiers. Drafts remain Pending until publication. Active requests accept responses until expiry or cancellation.
3. An available donor sees compatible requests on their dashboard. Interest releases only name and phone for coordination. Withdrawal removes the contact from the hospital view. Hospitals receive counts for unconsented matches. Donors can change preferences, review history and read alerts. Verified hospital identity changes and corrections to previously matched blood groups require administrator assistance.
4. Only record a unit after professional screening, compatibility testing and collection. Each confirmation records one unit today (UTC), creates a donation, withdraws other open responses and places invitations on hold. A request becomes Partial or Fulfilled. Cancellation and expiry preserve existing records.
5. Under Assessments, authorized staff add a new review after qualified clinical review. Hold blocks invitations even after a review date passes. Clear hold only on a new authorized assessment. A future date blocks invitations until then. REVIEW_DAYS sets a suggested follow-up date after collection. Zero leaves it unset. No interval is clinically endorsed by this software.

## Verification

```sh
python manage.py test
python manage.py makemigrations --check
python manage.py check
```

Tests create a separate database. For PostgreSQL testing, use a disposable cluster and a test account allowed to create databases. For optional browser QA install Playwright and Chromium, then run `python qa/browser.py` from the project root. The script uses a temporary SQLite database, generated test secrets and local connections. Set APP_PYTHON to the Django interpreter if it differs from .venv/bin/python.

## Deployment runbook

- Provision an isolated PostgreSQL database and a least-privileged service account. Set PGDATABASE, PGUSER, PGHOST, PGPASSWORD, PGPORT and trusted CA settings for libpq. Use verified TLS. Store secrets in a secret manager. Enable encrypted backups and test restoration.
- Set PRODUCTION=1, a unique high-entropy SECRET_KEY and HOSTS containing the exact comma-separated domains. Use a dedicated HTTPS domain with HTTPS on all subdomains before enabling the production HSTS policy. Run behind a trusted TLS proxy that replaces forwarded headers, passes the original Host and sets X-Forwarded-Proto to https. Bind Gunicorn to localhost so its default trusted proxy handling applies. Enforce shared rate limits at the edge. The application also throttles by remote address per process.
- Install the locked dependencies, back up the database, run migrate, collectstatic --noinput and check --deploy with production settings. Bootstrap a superuser securely. Start `gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3` under a process manager. WhiteNoise serves collected static assets. Keep database, mail, logs and signing keys outside public paths.
- Schedule `python manage.py dispatch` every minute with the same environment. It expires overdue requests and processes up to 100 queued deliveries per invocation. Monitor queue depth and failures under Deliveries. Confirm provider account limits before scheduling. Interrupted calls may cause duplicate submissions. Jobs retry exceptions up to three attempts. Accepted means the provider took the request. Unconfigured, Unverified and Skipped jobs are terminal.
- Configure STARTTLS SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD and FROM_EMAIL for recovery and optional alerts. Without SMTP, production account recovery cannot deliver mail. For SMS configure TWILIO_SID, TWILIO_TOKEN and TWILIO_FROM. After independent number verification use the Profiles action to confirm the phone. Changed numbers must match the verified value. Both channels require opt-in for alerts. Alert messages direct recipients to sign in without sending blood group or patient information.
- Before rollout, validate recovery links, access controls, alerts, expiry and backups in staging. Protect admin routes with MFA at the identity gateway. Set retention and incident procedures. Review log redaction including token-bearing password reset URLs. Roll back application releases using a tested compatible database snapshot and matching source revision.
