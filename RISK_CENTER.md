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

- The original ishifi-api.onrender.com portfolio host retains temporary demo storage and seeding by default if no external database is configured. Set SEED_DEMO_ON_BOOT=0 when switching to real records. Production requires distinct persistent JWT secrets, the allowed frontend origin and a durable `DATABASE_URL`. The Render blueprint expects an externally configured database. Standard PostgreSQL URLs use the psycopg driver. The new database tables are additive. For an existing PostgreSQL deployment, take a verified backup and review `api/migrations/001_postgres_money.sql` before applying. An existing SQLite file is not copied into PostgreSQL by this update. Reconcile record counts, account balances and precision during any migration.
- Keep `SEED_DEMO_ON_BOOT=0` for real data. `ALLOW_DEMO_SQLITE=1` is a deliberate exception only for disposable demos. Production verification and password recovery still need an email adapter. Private API results are not served from the offline cache. Hard refresh existing installations to update the service worker.
- The in-process scheduler checks enabled workflows every 30 seconds while running. Calendar schedules use UTC and trigger once on the selected day. Salary and import triggers process the latest new event. Budget, refund and anomaly checks suppress repeat reports within a day. Paused workflows can still be run manually. If hosting sleeps, calendar runs can be missed. For an always-on job, disable the embedded scheduler with `ENABLE_WORKFLOWS=0` and invoke `python -m app.workflows` periodically from `api` against the initialized database.
- Treat the public demo as a sandbox. Before onboarding real customers, test the target database and backups, protect the authenticator secret with managed key storage, define retention for uploaded evidence, and complete the hosting and privacy review. The audit events are application records, not an immutable external audit service.
