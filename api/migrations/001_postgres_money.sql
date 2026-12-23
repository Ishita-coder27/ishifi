-- Apply to an existing PostgreSQL database only after backup and review.
-- Risk tables are additive and created on application startup.
BEGIN;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM transactions WHERE abs(amount::numeric - round(amount::numeric, 2)) > 0.000001)
    OR EXISTS (SELECT 1 FROM goals WHERE abs(saved::numeric - round(saved::numeric, 2)) > 0.000001
                                OR abs(target::numeric - round(target::numeric, 2)) > 0.000001)
    OR EXISTS (SELECT 1 FROM budgets WHERE abs(amount::numeric - round(amount::numeric, 2)) > 0.000001)
    OR EXISTS (SELECT 1 FROM subscriptions WHERE abs(amount::numeric - round(amount::numeric, 2)) > 0.000001)
  THEN RAISE EXCEPTION 'Sub-cent values exist. Reconcile these before migration.';
  END IF;
END $$;
ALTER TABLE transactions ALTER COLUMN amount TYPE numeric(16,2) USING amount::numeric(16,2);
ALTER TABLE budgets ALTER COLUMN amount TYPE numeric(16,2) USING amount::numeric(16,2);
ALTER TABLE goals ALTER COLUMN target TYPE numeric(16,2) USING target::numeric(16,2),
                  ALTER COLUMN saved TYPE numeric(16,2) USING saved::numeric(16,2);
ALTER TABLE subscriptions ALTER COLUMN amount TYPE numeric(16,2) USING amount::numeric(16,2);
COMMIT;
