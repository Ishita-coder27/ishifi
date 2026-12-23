import { useState, useEffect } from "react";
import { api } from "../../lib/api";
import { Panel, Input, Btn, Check, Metric, cash, pct, displayDate } from "./ui";

const demo = (today) => ({
  as_of: today,
  opening: 25000,
  cushion: 5000,
  salary: 75000,
  payday: 1,
  daily: 500,
  payments: [
    { label: "Rent", amount: 15000, day: 2, kind: "bill", repeats: true },
    {
      label: "Index fund SIP",
      amount: 8000,
      day: 5,
      kind: "investment",
      flexible: true,
      repeats: true,
    },
  ],
  debts: [],
  delay: 7,
  cut: 0,
  shock: 0,
  shock_day: 4,
  defer: 0,
  rate_shock: 0,
  extra: 0,
  horizon: 30,
  volatility: 25,
  salary_variation: 0,
  goal: 60000,
  confirmed: false,
});

function BalanceChart({ days }) {
  const [point, setPoint] = useState(null);
  const vals = days.flatMap((d) => [d.base, d.cash, ...d.range]);
  const top = Math.max(100, ...vals),
    bottom = Math.min(0, ...vals);
  const x = (i) => (i * 650) / (days.length - 1) + 5,
    y = (v) => 12 + (166 * (top - v)) / (top - bottom);
  const coords = (f) => days.map((d, i) => x(i) + "," + y(f(d)));
  const worst = days.reduce((a, d, i) => (d.cash < days[a].cash ? i : a), 0);
  const i = point == null ? worst : Math.min(point, days.length - 1),
    d = days[i];
  return (
    <div>
      <div className="r-legend">
        <span>Scenario</span>
        <span>Original plan</span>
        <span>5th–95th percentile</span>
      </div>
      <div className="r-chart">
        <div className="r-scale">
          <span>{cash(top)}</span>
          <span>{cash(bottom)}</span>
        </div>
        <svg
          viewBox="0 0 660 190"
          preserveAspectRatio="none"
          role="img"
          aria-label="Daily account balances and simulated range"
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            setPoint(Math.max(0, Math.round(((e.clientX - box.left) / box.width) * (days.length - 1))));
          }}
        >
          {[12, 54, 96, 138, 178].map((h) => (
            <path key={h} d={"M5 " + h + " h650"} stroke="var(--border)" />
          ))}
          <polygon
            points={coords((d) => d.range[0])
              .concat(coords((d) => d.range[2]).reverse())
              .join(" ")}
            fill="var(--primary)"
            opacity=".14"
          />
          <path d={"M5 " + y(0) + " h650"} stroke="var(--danger)" strokeDasharray="4 4" />
          <polyline
            points={coords((d) => d.base).join(" ")}
            stroke="var(--text-2)"
            strokeDasharray="5 4"
            strokeWidth="2"
            fill="none"
          />
          <polyline
            points={coords((d) => d.cash).join(" ")}
            stroke="var(--primary-2)"
            fill="none"
            strokeWidth="3"
            strokeLinejoin="round"
          />
          <path d={"M" + x(i) + " 8 V182"} stroke="var(--text-2)" strokeDasharray="2 4" />
          <circle
            cx={x(i)}
            cy={y(d.cash)}
            fill={d.cash < 0 ? "var(--danger)" : "var(--primary-2)"}
            r="5"
          />
        </svg>
      </div>
      <div className="r-row r-spread">
        <small>{displayDate(days[0].date)}</small>
        <small>{displayDate(days.at(-1).date)}</small>
      </div>
      <input
        type="range"
        aria-label="Inspect day"
        min="0"
        max={days.length - 1}
        value={i}
        onChange={(e) => setPoint(+e.target.value)}
        style={{ width: "100%" }}
      />
      <div className="r-inset">
        <b>
          {displayDate(d.date)} · {cash(d.cash)}
        </b>{" "}
        vs {cash(d.base)} planned
        <p>
          {d.events.map((e) => e.name + " " + cash(e.amount)).join(" · ") || "Routine spending only"} ·
          Simulated median {cash(d.range[1])}
        </p>
      </div>
    </div>
  );
}

export default function Liquidity({ data, run, tab, go, busy }) {
  const [plan, setPlan] = useState(() => data.plan || demo(data.today));
  const [sample, setSample] = useState(!data.plan);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const update = (change) => setPlan((prev) => ({ ...prev, ...change }));
  const change = (list, i, entry) =>
    update({ [list]: plan[list].map((v, j) => (i === j ? { ...v, ...entry } : v)) });
  const remove = (list, i) => update({ [list]: plan[list].filter((_, j) => j !== i) });
  const input = (name, label, props = {}) => (
    <Input
      label={label}
      value={plan[name]}
      onChange={(v) => update({ [name]: name === "horizon" ? +v : v })}
      {...props}
    />
  );
  useEffect(() => {
    let active = true;
    setPending(true);
    setError("");
    const timer = setTimeout(async () => {
      try {
        const res = await api.post("/api/risk/scenarios", plan);
        if (active) {
          setResult(res);
          setError("");
        }
      } catch (e) {
        if (active) {
          setError(e.message);
          setResult(null);
        }
      } finally {
        if (active) setPending(false);
      }
    }, 260);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [plan]);
  const save = async () => {
    if (
      sample &&
      !window.confirm("Save these example values as your cash plan? They will replace any saved plan.")
    )
      return;
    if (await run("/plan", plan, "Cash plan saved", "put")) setSample(false);
  };
  const debt = result?.debt;
  const header = (
    <div className="r-row r-spread">
      <p>
        {sample ? "Illustrative values · edit or start fresh" : "Your planning assumptions"} · Day 1 is
        the day after the balance date.
      </p>
      <div className="r-row">
        <Btn
          onClick={() => {
            setPlan(demo(data.today));
            setSample(true);
          }}
        >
          Example
        </Btn>
        <Btn
          onClick={() => {
            setPlan({
              ...demo(data.today),
              payments: [],
              opening: 0,
              daily: 0,
              salary: 0,
              delay: 0,
              cushion: 0,
              goal: 0,
            });
            setSample(false);
          }}
        >
          Start fresh
        </Btn>
        {data.history && (
          <Btn
            onClick={() => {
              if (
                window.confirm(
                  "Replace the form with estimated salary, typical daily spend and recurring bills from completed months? Enter your current balance and review all estimates.",
                )
              ) {
                setPlan({
                  ...demo(data.today),
                  ...data.history,
                  delay: 0,
                  opening: 0,
                  cushion: 0,
                  goal: 0,
                  debts: plan.debts,
                });
                setSample(false);
              }
            }}
          >
            Estimate from history
          </Btn>
        )}
        <Btn primary disabled={busy || pending || !result} onClick={save}>
          Save plan
        </Btn>
      </div>
    </div>
  );
  if (tab === "Debt")
    return (
      <div className="r-stack">
        {header}
        <Panel
          title="Credit & debt"
          sub="Monthly payments feed into cash flow. A term above zero calculates the instalment from the rate."
          action={
            <Btn
              primary
              onClick={() =>
                update({
                  debts: [
                    ...plan.debts,
                    {
                      label: "Loan",
                      principal: 100000,
                      apr: 12,
                      payment: 5000,
                      day: 5,
                      limit: 0,
                      months: 0,
                      variable: false,
                    },
                  ],
                })
              }
            >
              Add debt
            </Btn>
          }
        >
          {!plan.debts.length && <p>Add a loan or credit card to compare repayment strategies.</p>}
          {plan.debts.map((d, i) => (
            <div key={i} className="r-inset r-stack">
              <div className="r-grid">
                {Object.entries({
                  label: "Name",
                  principal: "Balance",
                  apr: "Annual interest %",
                  payment: "Monthly payment",
                  day: "First due day",
                  limit: "Card limit · 0 for loan",
                  months: "Remaining term · months",
                }).map(([k, label]) => (
                  <Input
                    label={label}
                    key={k}
                    type={k === "label" ? "text" : "number"}
                    disabled={k === "payment" && +d.months > 0}
                    value={d[k]}
                    onChange={(v) => change("debts", i, { [k]: v })}
                  />
                ))}
              </div>
              <div className="r-row r-spread">
                <Check value={d.variable} onChange={(v) => change("debts", i, { variable: v })}>
                  Variable interest
                </Check>
                <Btn onClick={() => remove("debts", i)}>Remove</Btn>
              </div>
            </div>
          ))}
          <div className="r-grid">
            {input("salary", "Monthly take-home")}
            {input("cut", "Income cut %")}
            {input("rate_shock", "Rate rise · percentage points")}
            {input("extra", "Extra monthly payoff")}
          </div>
          {error && <p role="alert">{error}</p>}
          {debt && (
            <div className="r-metrics">
              <Metric label="Monthly instalments" value={cash(debt.payment)} />
              <Metric label="Payment / take-home" value={pct(debt.ratio)} />
              <Metric label="Card utilization" value={pct(debt.utilization)} />
            </div>
          )}
        </Panel>
        {debt && !!plan.debts.length && (
          <Panel
            title="Payoff comparison"
            sub="Fixed total payment budget, monthly interest and no new purchases. Extra payments apply only to this comparison."
          >
            {["avalanche", "snowball"].map((k) => (
              <div className="r-entry" key={k}>
                <b>
                  {k === "avalanche"
                    ? "Avalanche · highest APR first"
                    : "Snowball · smallest balance first"}
                </b>
                <span>
                  {debt[k].months == null
                    ? "Beyond 50 years or payment too small"
                    : debt[k].months + " months · " + cash(debt[k].interest) + " interest"}
                </span>
              </div>
            ))}
            <Btn onClick={() => go("Cash flow")}>See impact on cash</Btn>
          </Panel>
        )}
      </div>
    );
  const sim = result?.simulation;
  return (
    <div className="r-stack">
      {header}
      <div className="r-split" aria-busy={pending}>
        <Panel
          title="Daily closing balance"
          sub="Compare the original plan with a shock or timing change."
        >
          {error && <p role="alert">{error}</p>}
          {result ? (
            <>
              <div className="r-metrics">
                <Metric
                  label="Lowest close"
                  value={cash(result.low)}
                  note={displayDate(result.days[result.lowestDay - 1].date)}
                  bad={result.low < 0}
                />
                <Metric
                  label="First shortfall"
                  value={result.first ? displayDate(result.days[result.first - 1].date) : "None"}
                  note={
                    result.bufferGap
                      ? cash(result.bufferGap) + " to protect cushion"
                      : "Cushion preserved"
                  }
                  bad={!!result.first}
                />
                <Metric label="Ending cash" value={cash(result.end)} note={plan.horizon + " days"} />
              </div>
              <BalanceChart days={result.days} />
              <p>
                {result.stale
                  ? "Balance is stale. Update it before using this estimate."
                  : result.spendable == null
                    ? "Confirm the balance and schedule below to see available cash."
                    : "Extra cash beyond cushion today · " + cash(result.spendable)}
              </p>
            </>
          ) : (
            <div className="skeleton" style={{ height: 320 }} />
          )}
        </Panel>
        <Panel title="Stress test" sub="Changes here only simulate payments.">
          {[
            ["delay", "Next pay delay", 90, " days"],
            ["cut", "Income cut", 100, "%"],
            ["defer", "Shift flexible bills", 30, " days"],
          ].map(([k, l, max, unit]) => (
            <label key={k} className="r-field">
              <span className="r-row r-spread">
                {l}
                <b>
                  {plan[k]}
                  {unit}
                </b>
              </span>
              <input
                type="range"
                min="0"
                max={max}
                value={plan[k]}
                onChange={(e) => update({ [k]: +e.target.value })}
              />
            </label>
          ))}
          <div className="r-grid">
            {input("shock", "One-off cost")}
            {input("shock_day", "On day")}
            {input("horizon", "Horizon · days", { options: [30, 60, 90] })}
            {input("cushion", "Cash cushion")}
          </div>
          <Btn onClick={() => update({ delay: 0, cut: 0, defer: 0, shock: 0, rate_shock: 0 })}>
            Clear shocks
          </Btn>
        </Panel>
      </div>
      <Panel
        title="Balance & payment calendar"
        sub="Use current available cash, excluding promised refunds. Routine daily spending should exclude listed payments."
        action={<Btn onClick={() => go("Debt")}>Manage debt ({plan.debts.length})</Btn>}
      >
        <div className="r-grid">
          {input("as_of", "Balance date", { type: "date" })}
          {input("opening", "Opening cash")}
          {input("salary", "Monthly take-home")}
          {input("payday", "First salary day")}
          {input("daily", "Routine daily cost")}
        </div>
        {plan.payments.map((item, i) => (
          <div key={i} className="r-entry">
            <div className="r-grid r-grow">
              {["label", "amount", "day", "kind"].map((k, j) => (
                <Input
                  key={k}
                  label={["Name", "Amount", "First day", "Type"][j]}
                  value={item[k]}
                  type={k === "label" ? "text" : "number"}
                  options={k === "kind" ? ["bill", "investment", "income", "transfer"] : undefined}
                  onChange={(v) => change("payments", i, { [k]: v })}
                />
              ))}
            </div>
            <div className="r-row">
              {["repeats", "flexible", "paid"].map((k, j) => (
                <Check key={k} value={item[k]} onChange={(v) => change("payments", i, { [k]: v })}>
                  {["Monthly", "Flexible", "First paid"][j]}
                </Check>
              ))}
              <Btn onClick={() => remove("payments", i)}>Remove</Btn>
            </div>
          </div>
        ))}
        <div className="r-row">
          <Btn
            onClick={() =>
              update({
                payments: [...plan.payments, { label: "Bill", amount: 0, day: 1, kind: "bill" }],
              })
            }
          >
            Add payment
          </Btn>
          {!!data.subs.length && (
            <Btn
              disabled={plan.as_of !== data.today}
              onClick={() =>
                update({
                  payments: [
                    ...plan.payments,
                    ...data.subs
                      .filter((s) => !plan.payments.some((p) => p.label === s.label))
                      .map((s) => ({ ...s, kind: "bill" })),
                  ],
                })
              }
            >
              Add upcoming subscriptions
            </Btn>
          )}
          <Check value={plan.confirmed} onChange={(v) => update({ confirmed: v })}>
            I checked the balance and upcoming payments
          </Check>
        </div>
      </Panel>
      <div className="r-pair">
        <Panel title="Reverse stress test" sub="How long could you go without pay?">
          {result && (
            <div className="r-metrics">
              <Metric
                label="Max delay · original plan"
                value={result.delayLimit == null ? "—" : result.delayLimit + " days"}
                note="Next salary only, within horizon"
              />
              <Metric
                label="Essential runway"
                value={result.runway + " days"}
                note="Daily costs, bills and debt only"
              />
            </div>
          )}
          <p>
            Day-end estimates assume same-day credits arrive in time. A dash indicates no applicable
            payday or an existing deficit.
          </p>
        </Panel>
        <Panel
          title="Monte Carlo simulation"
          sub="3,000 repeatable paths · illustrative scenarios, not calibrated predictions"
        >
          <div className="r-grid">
            {input("volatility", "Daily cost variation %")}
            {input("salary_variation", "Salary variation %")}
            {input("goal", "Target closing cash")}
          </div>
          {sim && (
            <div className="r-metrics">
              <Metric label="Any deficit" value={pct(sim.below)} />
              <Metric label="5% tail gap" value={cash(sim.downside)} />
              <Metric label="Target met" value={pct(sim.goal)} />
            </div>
          )}
          <p>
            Independent gamma-distributed costs and a shared salary shock across paydays. The tail gap
            uses the fifth percentile of minimum balances.
          </p>
        </Panel>
      </div>
      {result && (
        <details className="card card-pad">
          <summary>Daily breakdown · {result.days.length} days</summary>
          {result.days.map((d) => (
            <div key={d.date} className="r-entry">
              <b>{displayDate(d.date)}</b>
              <span>
                {d.events.map((e) => e.name + " " + cash(e.amount)).join(" · ") || "Routine spend"}
              </span>
              <b>{cash(d.cash)}</b>
            </div>
          ))}
        </details>
      )}
    </div>
  );
}
