import { useState, useEffect } from "react";
import { api } from "../../lib/api";
import { Panel, Btn, Input, Metric, Check, Badge, Checks, pct, cash } from "./ui";

function Alerts({ run, data }) {
  const [list, setList] = useState(null),
    [err, setErr] = useState("");
  useEffect(() => {
    let active = true;
    api
      .get("/api/risk/alerts")
      .then((v) => {
        if (active) setList(v);
      })
      .catch((e) => setErr(e.message));
    return () => {
      active = false;
    };
  }, [data]);
  return (
    <Panel
      title="Transaction review"
      sub="The model ranks unusual spending. Rules check repeated charges, recurring increases and unresolved debits. Review each alert before drawing conclusions."
    >
      {err && <p role="alert">{err}</p>}
      {!list && !err && <p>Checking recent activity…</p>}
      {list && !list.length && (
        <p>No review items. The anomaly model needs at least 10 expenses in 90 days.</p>
      )}
      {list?.map((a) => (
        <div key={a.key} className="r-inset r-stack">
          <div className="r-row r-spread">
            <div>
              <b>
                {a.kind} · {cash(a.amount)}
              </b>
              <p>{a.reference}</p>
            </div>
            <Badge state={a.decision || "Review"} />
          </div>
          <p>{a.reason}</p>
          <div className="r-row">
            {(a.decision ? ["reopen"] : ["expected", "investigate"]).map((v) => (
              <Btn key={v} onClick={() => run("/reviews/" + a.key + "/" + v, {}, "Decision recorded")}>
                {v === "expected"
                  ? "Looks right"
                  : v === "investigate"
                    ? "Needs investigation"
                    : "Reopen"}
              </Btn>
            ))}
          </div>
        </div>
      ))}
    </Panel>
  );
}

function WorkflowBuilder({ data, run, busy }) {
  const [text, setText] = useState(
    "Every Friday check unusual expenses, pending refunds, cash flow and budget limits",
  );
  const [name, setName] = useState("Weekly financial review");
  const [trigger, setTrigger] = useState("friday");
  const [tasks, setTasks] = useState(["alerts", "refunds", "cash", "budgets"]);
  const labels = {
    reconcile: "Reconcile statements",
    alerts: "Flag unusual spending",
    refunds: "Draft refund follow-ups",
    cash: "Check cash and bills",
    budgets: "Review budgets",
    controls: "Run technical controls",
  };
  async function interpret() {
    const result = await run("/interpret", { text }, "Review suggested actions");
    if (result) {
      setTrigger(result.trigger);
      setTasks(result.tasks);
    }
  }
  return (
    <div className="r-stack">
      <div className="r-pair">
        <Panel
          title="Create a workflow"
          sub="Describe a routine. A local text classifier suggests a schedule and actions. Review them before saving."
        >
          <textarea
            aria-label="Workflow description"
            rows={3}
            className="input"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <Btn disabled={busy || text.length < 3} onClick={interpret}>
            Suggest steps
          </Btn>
          <div className="r-grid">
            <Input label="Workflow name" type="text" value={name} onChange={setName} />
            <Input label="Trigger" value={trigger} options={data.triggers} onChange={setTrigger} />
          </div>
          <div className="r-grid">
            {data.tasks.map((k) => (
              <Check
                key={k}
                value={tasks.includes(k)}
                onChange={(v) => setTasks(v ? [...tasks, k] : tasks.filter((t) => t !== k))}
              >
                {labels[k]}
              </Check>
            ))}
          </div>
          <Btn
            primary
            disabled={!tasks.length || busy || !name.trim()}
            onClick={() => run("/flows", { name, trigger, tasks }, "Workflow created")}
          >
            Save workflow
          </Btn>
          <p>Reports stay in IshiFi. No payments or external messages are sent.</p>
        </Panel>
        <Panel
          title="Your workflows"
          sub="An hourly check runs even when the web server sleeps. The server also checks every 30 seconds while awake. Schedules use UTC and can be delayed. Refresh to see new reports."
        >
          {!data.flows.length && (
            <p>No workflows yet. Save a routine to schedule it or run it manually.</p>
          )}
          {data.flows.map((f) => (
            <div key={f.id} className="r-inset r-stack">
              <div>
                <b>{f.name}</b>
                <p>
                  {f.enabled ? f.trigger : "Paused"} · {f.tasks.join(", ")}
                </p>
              </div>
              <div className="r-row">
                {["run", "toggle", "delete"].map((action) => (
                  <Btn
                    key={action}
                    disabled={busy}
                    onClick={() => {
                      if (
                        action !== "delete" ||
                        window.confirm("Delete this workflow and retain past reports?")
                      )
                        run(
                          "/flows/" + f.id + "/" + action,
                          {},
                          action === "run" ? "Report ready" : "Workflow updated",
                        );
                    }}
                  >
                    {action === "run"
                      ? "Run now"
                      : action === "toggle"
                        ? f.enabled
                          ? "Pause"
                          : "Resume"
                        : "Delete"}
                  </Btn>
                ))}
              </div>
            </div>
          ))}
        </Panel>
      </div>
      <Panel title="Report inbox" sub="The latest 30 runs. Verify any draft against your records.">
        {!data.runs.length && <p>Run a workflow to see its report here.</p>}
        {data.runs.map((r, i) => (
          <details key={r.id} open={i === 0}>
            <summary>
              {r.title} · {r.at.slice(0, 16).replace("T", " ")} UTC
              {r.runner && " · " + ({ independent: "GitHub scheduler", timer: "Neon scheduler", web: "Web scheduler", manual: "Manual" }[r.runner] || r.runner)}
            </summary>
            {r.sections.map((section, k) => (
              <div key={k} className="r-entry">
                <b>{labels[r.tasks[k]]}</b>
                <p>{section}</p>
              </div>
            ))}
            <Btn onClick={() => window.print()}>Print or save PDF</Btn>
          </details>
        ))}
      </Panel>
    </div>
  );
}

function ControlView({ data, run, busy }) {
  const [results, setResults] = useState([]);
  return (
    <div className="r-stack">
      <div className="r-pair">
        <Panel
          title="Account controls"
          sub="Checks on your stored data. Unknown means evidence is missing."
        >
          <Checks items={data.controls} />
        </Panel>
        <Panel
          title="Failure simulator"
          sub="Run seven tests against a disposable database. Live data and production backups are untouched."
          action={
            <Btn
              primary
              disabled={busy}
              onClick={async () => setResults((await run("/drill", {}, "Drills completed")) || [])}
            >
              Run drills
            </Btn>
          }
        >
          {results.length ? (
            <Checks items={results} />
          ) : (
            <div className="r-inset">
              <b>Recovery & isolation</b>
              <p>
                Interrupt an import, replay a duplicate, check a second account, allocate a partial
                credit, reject an inconsistent receipt, simulate a model timeout and restore a backup.
              </p>
            </div>
          )}
        </Panel>
      </div>
      <Panel title="Decision history" sub="Last 50 risk events · UTC">
        {!data.events.length && (
          <p>Actions such as imports, workflow runs and reviews will appear here.</p>
        )}
        {data.events.map((e) => (
          <div key={e.id} className="r-entry">
            <div>
              <b>{e.action}</b>
              <p>
                {Object.entries(e.detail)
                  .map(([k, v]) => k + " " + (v ?? "—"))
                  .join(" · ")}
              </p>
            </div>
            <small>{e.at.slice(0, 16).replace("T", " ")}</small>
          </div>
        ))}
      </Panel>
    </div>
  );
}

function Models({ data }) {
  const p = data.performance;
  return (
    <div className="r-stack">
      <Panel
        title="Forecast backtest"
        sub={p.version + " · rolling one-month evaluation on recorded history"}
      >
        <div className="r-metrics">
          <Metric
            label="Mean absolute error"
            value={cash(p.mae)}
            note={p.tests.length + " test months"}
          />
          <Metric label="Last-month baseline" value={cash(p.naive)} note="Mean absolute error" />
          <Metric label="Expense shift" value={pct(p.shift)} note="Last 3 observed months vs prior 3" />
        </div>
        {p.mae == null ? (
          <p>
            Record at least four consecutive completed months of expenses. Blank periods are excluded.
          </p>
        ) : (
          <div className="r-inset">
            {p.mae > p.naive
              ? "Last month's total was more accurate. Review the forecast."
              : "The trend model matched or beat last month's baseline."}
            <p>
              {p.worsening == null
                ? "Six test months are needed for deterioration monitoring."
                : p.worsening
                  ? "Average error rose over the last three tests."
                  : "Average error held steady or improved."}
            </p>
          </div>
        )}
        {p.tests.map((r) => (
          <div className="r-entry" key={r.month}>
            <b>{r.month}</b>
            <span>Estimate {cash(r.estimate)}</span>
            <span>Actual {cash(r.actual)}</span>
            <span>Error {cash(r.error)}</span>
          </div>
        ))}
        <p>
          Each test uses only earlier months, up to six. Late imports and edits can change historical
          results. Expense shift is a change in observed spending, not proof of model failure.
        </p>
      </Panel>
      <Panel
        title="Alert feedback"
        sub="Reviewed items only. Dismissal rate is a proxy for noisy alerts."
      >
        <div className="r-metrics">
          <Metric label="Reviewed" value={p.reviewed} />
          <Metric label="Marked expected" value={pct(p.dismissed)} />
        </div>
        <p>
          Isolation Forest compares amount, weekday and category. Alert review is separate from fraud
          verification.
        </p>
      </Panel>
    </div>
  );
}
export default function Operations(ctx) {
  if (ctx.tab === "Alerts") return <Alerts {...ctx} />;
  if (ctx.tab === "Workflows") return <WorkflowBuilder {...ctx} />;
  if (ctx.tab === "Controls") return <ControlView {...ctx} />;
  return <Models {...ctx} />;
}
