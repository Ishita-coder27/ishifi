# IshiFi Risk Center

A working extension to the React and FastAPI app. Open **Risk center** in the sidebar or visit `/app/risk` after signing in. The old standalone dashboard and Telegram bot are separate from these screens.

## Local preview

The source ZIP includes the built frontend. On the original review computer the dependencies are already available. From the repository root, run `python api/preview.py` and open [Risk Center](http://127.0.0.1:8173/app/risk). This process binds only to loopback and uses a separate SQLite file at `api/preview.db`. Sign in with `demo@aurum.app` and `demo1234`. Stop with Ctrl+C. The demo is for synthetic data only. Create a separate account for two-factor enrollment.

On a fresh computer with Python 3.13, use a virtual environment and install `python -m pip install -r api/requirements.txt`. For a Git checkout or after editing React, run `npm ci --prefix client` and `npm run build --prefix client` before preview. For hot reload, follow the two server instructions in the README.

## Five-minute demonstration

1. **Cash flow** opens with illustrative values unless you have saved a plan. With a seven-day pay delay, observe the lowest daily balance. Shift flexible payments by four days. Compare the first shortfall and month-end balance. Move the chart slider to inspect any day.
2. **Estimate from history** uses up to six completed months. It estimates typical salary, payday, routine spending and recurring rent, bills or investments. Enter the current balance, add upcoming subscriptions and verify the schedule. Saving explicitly replaces the previous plan. Future credits and promised refunds need independent confirmation.
3. **Debt** lets you add loans or card balances. Enter a fixed monthly payment or set a remaining term to calculate the payment. Apply an interest-rate increase to variable debt. Compare the total interest for the two payoff orders.
4. **Reconcile** has a Fill example button. Stage the sample statement, then switch to Receipt, fill the receipt and read it. Inspect the total and the arithmetic check. Submit the same statement again to demonstrate replay protection. A second example lives in `api/samples`. Its opening balance is ₹25,000 and closing balance is ₹84,084.
5. **Refunds** lets you select the Book Shop purchase and enter a promised date. Apply the ₹500 bank credit. ₹916 remains open. A new credit with the word “refund”, a matching merchant and one eligible case can be allocated automatically. Review or undo matches. A follow-up draft appears when a recent statement extends beyond the due date. Nothing is sent.
6. **Alerts** lists potential duplicates, price rises, unusual expenses and unmatched debits. Mark an item as expected or needing investigation. The decision history records changes. Alert amounts may overlap, so avoid summing them as losses.
7. **Workflows** interprets short English prompts such as “Every Friday check cash flow, pending refunds and unusual expenses”. Review and adjust the trigger and selected tasks, save and use Run now. Inspect the report inbox. The app never initiates bank transfers, changes loan instructions, submits disputes or contacts merchants.
8. **Controls** checks data quality and account safeguards. Run drills to test retries, rollback, account separation, partial credits, mismatched receipts, model unavailability and backup restoration. All drills run in a temporary in-memory SQLite database. They do not certify the deployed infrastructure.
9. **Models** compares the category spending forecast with a last-month baseline. Inspect error in currency units, changes in expenses, alert dismissals and error deterioration.

## Inputs and safeguards

- Bank statement CSV expects `Date,Description,Amount,Reference`. Negative amounts are debits. Alternatively use separate positive Debit and Credit columns. Reference is optional but strongly recommended, especially for overlapping files. Keep one account alias per source. Transactions without references in different files can require manual review. Each import supports up to 3,000 rows and 4 MB.
- Supported dates include YYYY-MM-DD and DD/MM/YYYY. Text PDF statements must have simple lines with date, description and signed amount, or CSV-style rows. Arbitrary bank layouts, scanned bank statements and password-protected PDFs require conversion. The web client reads receipt images locally with Tesseract.js and asks for text review before saving. Direct image submissions to the API require the Tesseract executable in the Docker image. Text receipts and text PDFs work without it.
- Use a single currency per user. Bank amounts and risk computations use integer minor units. The legacy ledger maps to two-decimal numeric columns for new databases. SQLite has different numeric storage semantics from PostgreSQL. No FX conversions are attempted.
- Uploads persist parsed fields and evidence snippets. Receipt totals are parsed with rules. A local character TF-IDF model ranks similar merchant text, and logistic regression suggests workflow tasks from a small set of example phrases. Trigger selection uses rules. Reconciliation uses explicit date, direction, amount and merchant checks. The user approves new ledger postings. No API key or external AI service is required.
- A statement balance mismatch blocks posting. Reopening a matched bank line retains the ledger entry. Reconcile deliberately before creating another one. A statement can be staged without balances, which leaves the control unverified. An unchecked statement date indicates the latest recorded activity, not verified coverage of all accounts.
- A scenario represents **one spending account**. Opening cash is a manual, dated snapshot. It is not a live bank feed. Do not double-count upcoming card payments, investments or transactions already reflected in the balance. Update the snapshot and schedule when money moves. Daily closing balances ignore same-day ordering. The dashboard reads the saved snapshot. The available cash estimate requires confirmation and a recent balance date.
- Cash-flow scenarios model 30, 60 or 90 days. The reverse test delays the next paycheck only. Runway counts complete days of routine costs, bills and required debt payments with no income. Debt calculations approximate monthly accrual, exclude fees and assume no new purchases. Extra repayment applies to the strategy comparison only. The burden ratio uses take-home income.
- Each simulation has 3,000 seeded paths with gamma daily costs and a shared, non-negative salary multiplier. The interval represents conditional scenario percentiles. The tail gap is the deficit at the fifth percentile of minimum daily balances. Neither simulations nor account grades are validated credit scores. The alert dismissal rate is not a measured fraud false-positive rate.

## Testing and evidence

Run from the repository root.

```sh
python -m unittest discover -s api/tests -v
python api/benchmark.py
npm run build --prefix client
```

The benchmark intentionally constructs 700 exact matches, 200 merchant aliases with same-price distractors and 100 missing purchases. In the local run, 700/1,000 auto-linked, all 700 corresponded to the seeded truth, 200/200 aliases ranked the intended candidate first and ten replays added zero bank rows. The mix is controlled, not representative of all banks. Use those denominators and call the data synthetic when describing the work. The browser review also covered all eight tabs, one partial refund, a workflow report and the recovery drills.

## Deployment notes

- Production verification and password recovery still need an email adapter. Private API results are not served from the offline cache. Hard refresh existing installations to update the service worker.
- Render checks enabled workflows every 30 seconds when awake. [Hourly financial workflows](https://github.com/Ishita-coder27/ishifi/actions/workflows/schedule.yml) runs independently at minute 25 UTC using the same Python code and a restricted direct Neon connection. Calendar schedules use UTC. Salary and statement checks process the latest event. Database uniqueness prevents duplicate reports for a given slot. A paused workflow can still run manually. A missed day is not backfilled.
- Treat the public demo as a sandbox. Before onboarding real customers, test the target database and backups, protect the authenticator secret with managed key storage, define retention for uploaded evidence, and complete the hosting and privacy review. The audit events are application records, not an immutable external audit service.

## PostgreSQL deployment

1. Provision a dedicated [Neon Free](https://neon.com/docs/introduction/plans) PostgreSQL project near the Render API. Save its pooled connection URI as the secret `DATABASE_URL` on the Render web service only. Do not put it in Vercel, the repository or browser code. The API verifies the server hostname and certificate using the certifi trust bundle and checks pooled connections before reuse.
2. Keep `ENV=production`, separate stable `JWT_ACCESS_SECRET` and `JWT_REFRESH_SECRET` values, and `CLIENT_ORIGIN=https://ishifi.vercel.app`. Only the public portfolio host defaults to a shared sample login. Set `SEED_DEMO_ON_BOOT=0` for private deployments. Seeding skips existing accounts. Sessions issued before the account binding update require a fresh login.
3. Apply the database setting before deploying this release. Startup refuses SQLite in production. A fresh database creates tables automatically. The disposable SQLite demo is not copied. For an existing PostgreSQL database, take a verified backup and review `api/migrations/001_postgres_money.sql` before changing the schema.
4. Check `/api/health` for `ok=true`, `database=postgresql`, `demoStorage=false` and the expected commit prefix. In a temporary personal account, save a uniquely identifiable sample purchase, plan and workflow. Restart the Render service, wait for it to become healthy, sign back in and compare those records. Check that a scheduled workflow runs once per slot. Remove only the test account.

CI runs the same test suite against SQLite and a fresh PostgreSQL service. To reproduce the PostgreSQL run, set `TEST_POSTGRES_URL` to a disposable `postgresql://` database named `ishifi_test` on `127.0.0.1` and run `python -m unittest discover -s api/tests -v`. The tests write synthetic data. Use a fresh database for each run. The restart test launches another API process with the same database and signing keys. It does not restart Render.

## Backups and operations

The primary clock is the Neon schedule `ishifi-hourly` in the separate Ohio backup project. It invokes `ishifitimer` at minute 15 UTC. The function checks the platform delivery with the Neon SDK, then sends a signed POST to the Render API. This can wake a sleeping instance. The app rejects missing signatures and timestamps older than five minutes. Job results use the same deduplication keys as the 30-second in-process worker and GitHub. A Render outage can delay reports until the next successful run.

The first successful timer call each UTC day saves a compressed SQL copy in `public.timer_archives`. It covers application tables, their data, indexes and primary-key sequences. It does not export database roles, credentials, custom views or provider configuration. The export uses a read-only repeatable-read snapshot. Only the encrypted CMS payload goes back to Neon. The vault checks the SHA-256 digest and rotates 14 day slots. Each file must fit in 4,000,000 bytes. Missing backups are retried on later hourly runs. Use the private recovery kit's `-TimerArchive` option and restore with psql into an empty isolated database. A timer backup is distinct from a GitHub pg_dump.

The existing GitHub schedules are secondary. They can run independently of Render, but automatic delivery has been unreliable. Verify actual timestamps in the vault and Neon trigger logs instead of relying on an enabled status. Both paths use the same public encryption certificate. Keep api/app/recipient.pem and ops/recipient.pem synchronized when rotating keys.

[Daily encrypted backup](https://github.com/Ishita-coder27/ishifi/actions/workflows/backup.yml) runs at 13:27 UTC. It exports the public schema from one read-only transaction snapshot, restores the dump in a network-isolated PostgreSQL 18 container and compares every table's row count. It encrypts the dump to the public certificate in ops/recipient.pem and checks the stored digest in the separate ishifi-backups project. No plaintext dump is published. Credentials, role grants and other infrastructure settings must be managed separately.

The vault rotates 14 UTC day slots. A successful same-day rerun replaces that day's entry. A failed job leaves the previous entry intact. Missed slots can retain older data. The per-archive cap is 25 MiB. Monitor Neon storage, compute and network usage. Both projects share a Neon account, so maintain a separate offline copy for account-level recovery.

Use the private recovery kit on the original Windows profile to inspect or decrypt a selected archive. Keep a password-protected offline copy of the private key. Restore to an isolated database first, verify balances and reapply permissions before switching production. Never put private keys, credentials or dumps in this repository.

Both jobs can be started from the Actions tab on main. The main-only environments are ishifi-worker (WORKER_DATABASE_URL) and ishifi-backup (BACKUP_DATABASE_URL and ARCHIVE_DATABASE_URL). Review failures in Actions. GitHub may delay scheduled jobs and can disable public repository schedules after 60 days of inactivity. Check the last successful runs regularly and re-enable schedules if necessary.
