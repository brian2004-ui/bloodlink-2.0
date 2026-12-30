# BloodLink 2.0 development report

## Scope and architecture

The new GitHub repository was empty before the initial README push. The earlier [BloodLink repository](https://github.com/brian2004-ui/bloodlink-) contained a README and design document. There was no PHP code, MySQL schema or existing patient data to migrate. The earlier repository was left untouched.

The application uses Django 5.2 with server-rendered HTML, CSS and JavaScript, Django authentication and administration, SQLite for development and PostgreSQL support for deployment. This keeps session management, validation, CSRF protection, migrations and access control in one application. The README includes setup, deployment and configuration instructions.

## Delivered workflows

- Donors register, recover passwords, edit preferences, browse local needs and ranked matches, respond or withdraw, and review alerts and donation history.
- Hospitals register for administrator verification, save drafts, publish and cancel requests, review matches, coordinate with volunteers and confirm one collected unit per response. Dashboard statistics track recorded units and completed requests.
- Administrators verify hospitals, manage users and requests, review audit events, monitor notifications, record assessments and inspect counts and charts by location, blood group and month.
- Notifications are recorded in-app. Optional SMTP and Twilio submissions have separate delivery records, provider acceptance states and bounded retries. No external messages were sent during QA.

## Data and matching

The schema lives in network/migrations. An auth user has one donor or hospital profile. A request belongs to a hospital. A unique request and donor pair represents a match with its response and score. A match permits one confirmed donation. Assessment history is append-only in the admin interface. Notices own channel delivery records. Events and Django admin logs record significant changes.

Red cell matching checks ABO and Rh compatibility, active accounts, hospital verification, expiry, donor availability and the latest review. Each confirmed donation creates a hold. Without a review, available volunteers may receive screening invitations. Only critical requests extend beyond the same city. Ranking assigns 100 points per urgency level, 50 for the same city and 20 for an exact group match. These are coordination priorities only. Final screening, testing and transfusion decisions belong to qualified professionals.

## Test results

| Check | Result |
| --- | --- |
| Django test suite on SQLite | 16 passed |
| Same suite on isolated PostgreSQL 16.2 | 16 passed |
| Chromium at 375, 768 and 1440 CSS pixels | Passed horizontal overflow checks on public, registration, recovery, request creation and all three dashboard views |
| Chromium workflows | Passed donor registration, interest and withdrawal, hospital login, publication and cancellation, administrator login and sign-out, hospital verification, two donor responses, partial and complete fulfilment, donation histories and final alerts |
| Django production check and migration consistency | No issues or missing migrations |

Coverage includes 64 red cell combinations, availability, location, review dates, verification, access denial, contact consent, draft publication, expiry, partial and complete fulfilment, duplicate confirmation, database constraints, CSRF, escaping, throttling, password reset, in-memory email and unverified SMS suppression. Browser QA uses synthetic data. Automated checks do not constitute a security audit or clinical validation.

## Release boundaries

This build is ready for local evaluation. No production deployment or live provider testing was performed. Configure SMTP for recovery, Twilio for SMS, scheduled dispatch, TLS, database credentials and operational monitoring before production. Provider submission does not prove delivery. Hospital and phone verification require independent manual checks. Donor email ownership is not verified during registration.

Location is city-based with no travel distance calculation. Donation tracking covers same-day confirmations through this application. It cannot detect donations elsewhere. Clinical staff must investigate external history and define local eligibility policy. Matching scans available profiles during publication and refreshes on dashboard access. Benchmark it before large deployments. Browser testing used Chromium emulation only. Independent security, accessibility, privacy, retention, load, disaster recovery and clinical reviews remain necessary before processing real donor records.
