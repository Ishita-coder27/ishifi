import { useState } from "react";
import { Panel, Input, Btn, Badge, Metric, cash } from "./ui";

function Upload({ run, data, busy }) {
  const [kind, setKind] = useState("statement");
  const [text, setText] = useState("");
  const [open, setOpen] = useState("");
  const [close, setClose] = useState("");
  const [account, setAccount] = useState("main");
  const [file, setFile] = useState(null);
  const [version, setVersion] = useState(0);
  const bank = kind === "statement";
  const [reading, setReading] = useState(false);
  const [message, setMessage] = useState("");
  const image = !bank && file && /\.(jpg|jpeg|png)$/i.test(file.name);
  function clear() {
    setMessage("");
    setFile(null);
    setVersion((v) => v + 1);
    setText("");
    setOpen("");
    setClose("");
  }
  async function submit() {
    if (image) {
      setReading(true);
      let worker;
      try {
        if (file.size > 4000000) throw new Error("Image too large");
        const { createWorker } = await import("tesseract.js");
        const dir = location.origin + "/assets/ocr";
        worker = await createWorker("eng", 1, {
          workerPath: dir + "/worker.min.js",
          corePath: dir + "/tesseract-core-lstm.wasm.js",
          langPath: dir, workerBlobURL: false,
        });
        const result = await worker.recognize(file);
        clear();
        setText(result.data.text.trim());
        setMessage("Review the extracted text, then select Read receipt to save it.");
      } catch {
        setMessage("Could not read this image. Use a clear image under 4 MB or paste the text.");
      } finally {
        setReading(false);
        if (worker) await worker.terminate();
      }
      return;
    }
    const body = new FormData();
    body.set("kind", kind);
    body.set("account", account);
    if (file) body.set("file", file);
    else body.set("text", text);
    if (bank) {
      body.set("opening", open);
      body.set("closing", close);
    }
    const result = await run("/upload", body, (res) =>
      bank
        ? res.replayed
          ? "Already imported"
          : res.created + " staged · " + res.matched + " matched · " + res.skipped + " skipped"
        : "Receipt processed",
    );
    if (result) clear();
  }
  return (
    <Panel
      title="Bring in records"
      sub="Uploads are private to this account. Use synthetic data on the shared demo."
    >
      <div className="r-row">
        {["statement", "receipt"].map((t) => (
          <Btn
            primary={kind === t}
            disabled={reading || busy}
            key={t}
            onClick={() => {
              setKind(t);
              clear();
            }}
          >
            {t === "statement" ? "Bank statement" : "Receipt"}
          </Btn>
        ))}
      </div>
      <p>
        {bank
          ? "CSV or text PDF · YYYY-MM-DD, description, signed amount. Use negative debits. Include a stable reference where possible."
          : "Text, PDF, PNG or JPEG. Images are read on this device. Check the text before saving."}
      </p>
      <input
        key={version}
        aria-label="Upload file"
        disabled={reading || busy}
        type="file"
        accept={bank ? ".csv,.pdf,.txt" : ".png,.jpg,.jpeg,.txt,.pdf"}
        onChange={(e) => setFile(e.target.files[0])}
      />
      {message && <p role="status">{message}</p>}
      <textarea
        aria-label="Paste records"
        className="input"
        rows={4}
        disabled={!!file || busy}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={bank ? "Date,Description,Amount,Reference" : "Paste merchant, date, tax and total"}
      />
      {bank && (
        <div className="r-grid">
          <Input label="Account alias" type="text" value={account} onChange={setAccount} />
          <Input label="Opening · optional" value={open} onChange={setOpen} />
          <Input label="Closing · optional" value={close} onChange={setClose} />
        </div>
      )}
      <div className="r-row r-spread">
        <Btn
          disabled={reading || busy}
          onClick={() => {
            clear();
            setText(
              bank
                ? "Date,Description,Amount,Reference\n" +
                    data.today +
                    ",Book Shop,-1416,SAMPLE1\n" +
                    data.today +
                    ",Book Shop refund,500,SAMPLE2"
                : "Book Shop\n" + data.today + "\nSubtotal 1200\nTax 216\nTotal 1416",
            );
            if (bank) {
              setOpen(2000);
              setClose(1084);
            }
          }}
        >
          Fill example
        </Btn>
        <Btn primary disabled={reading || busy || (!file && !text.trim())} onClick={submit}>
          {reading ? "Reading…" : image ? "Extract text" : bank ? "Stage statement" : "Read receipt"}
        </Btn>
      </div>
      <p>Staging saves evidence. Only an approved new posting adds a ledger entry. No money moves.</p>
    </Panel>
  );
}

function Batch({ batch: b, run }) {
  const [opening, setOpen] = useState(""),
    [closing, setClose] = useState("");
  return (
    <div className="r-stack">
      <div className="r-entry">
        <div>
          <b>
            Statement #{b.id} · {b.date}
          </b>
          <p>
            {b.created} new · {b.matched} auto-linked · {b.skipped} skipped
          </p>
        </div>
        <Badge
          state={
            b.difference == null
              ? "No balances"
              : b.difference === 0
                ? "Pass"
                : "Gap " + cash(b.difference)
          }
        />
      </div>
      {b.difference !== 0 && !b.skipped && (
        <details>
          <summary>Verify balances</summary>
          <div className="r-grid">
            <Input label="Opening" value={opening} onChange={setOpen} />
            <Input label="Closing" value={closing} onChange={setClose} />
          </div>
          <Btn
            disabled={!opening || !closing}
            onClick={() => run("/batches/" + b.id, { opening, closing }, "Balances verified")}
          >
            Check totals
          </Btn>
        </details>
      )}
    </div>
  );
}

function BankRow({ line: l, run, busy, data }) {
  const [category, setCategory] = useState("other");
  const [id, setId] = useState("");
  const decide = (action, transaction) =>
    run("/lines/" + l.id, { action, transaction, category, revision: l.revision }, "Review saved");
  return (
    <div className="r-inset r-stack">
      <div className="r-row r-spread">
        <div>
          <b>
            {l.merchant} · {cash(l.amount)}
          </b>
          <p>
            #{l.id} · {l.day} · {l.reason}
          </p>
        </div>
        <Badge state={l.status} />
      </div>
      {l.status === "review" ? (
        <>
          {l.candidates.map((t) => (
            <div className="r-row r-spread" key={t.id}>
              <span>
                #{t.id} {t.note} · {t.date} · {Math.round(t.similarity * 100)}% text similarity
              </span>
              <Btn disabled={busy} onClick={() => decide("link", t.id)}>
                Link existing
              </Btn>
            </div>
          ))}
          <details>
            <summary>Review options</summary>
            <div className="r-row">
              <Input label="Category" type="text" value={category} onChange={setCategory} />
              <Btn
                primary
                disabled={busy}
                onClick={() => {
                  if (
                    window.confirm(
                      "Post " + cash(l.amount) + " as a new transaction? Check existing entries first.",
                    )
                  )
                    decide("create");
                }}
              >
                Post new entry
              </Btn>
              <Btn disabled={busy} onClick={() => decide("ignore")}>
                Ignore row
              </Btn>
            </div>
            <div className="r-row">
              <Input label="Existing transaction ID" value={id} onChange={setId} />
              <Btn disabled={busy || !id} onClick={() => decide("link", +id)}>
                Link by ID
              </Btn>
            </div>
          </details>
        </>
      ) : (
        <div className="r-row">
          <span>{l.transaction ? "Ledger #" + l.transaction : "Excluded from review"}</span>
          <Btn onClick={() => decide("unlink")}>Reopen · retain ledger entry</Btn>
        </div>
      )}
    </div>
  );
}

function Claims({ data, run, busy }) {
  const available = data.lines.filter(
    (l) => l.amount < 0 && !data.refunds.some((c) => c.purchase === l.id),
  );
  const [purchase, setPurchase] = useState("");
  const [promised, setPromised] = useState("");
  const [due, setDue] = useState(data.today);
  const [credit, setCredit] = useState({});
  const total = (k) => data.refunds.reduce((t, c) => t + c[k], 0);
  return (
    <div className="r-stack">
      <Panel
        title="Refund tracker"
        sub="Only credits recorded by the bank count as received. Refresh statements before following up."
      >
        <div className="r-metrics">
          {["promised", "received", "remaining"].map((k) => (
            <Metric key={k} label={k} value={cash(+total(k).toFixed(2))} />
          ))}
        </div>
        {available.length ? (
          <>
            <div className="r-grid">
              <Input
                label="Original debit"
                value={purchase}
                options={[
                  { value: "", label: "Select a purchase" },
                  ...available.map((l) => ({
                    value: l.id,
                    label: l.merchant + " · " + cash(-l.amount) + " · " + l.day,
                  })),
                ]}
                onChange={(id) => {
                  setPurchase(id);
                  setPromised(-available.find((l) => l.id === +id)?.amount || "");
                }}
              />
              <Input label="Expected refund" value={promised} onChange={setPromised} />
              <Input label="Promised by" type="date" value={due} onChange={setDue} />
            </div>
            <Btn
              primary
              disabled={busy || !purchase || !promised || !due}
              onClick={async () => {
                if (await run("/refunds", { purchase, promised, due }, "Refund opened")) {
                  setPurchase("");
                  setPromised("");
                }
              }}
            >
              Track refund
            </Btn>
          </>
        ) : (
          <p>Stage a purchase in Reconcile to open a case.</p>
        )}
      </Panel>
      {data.refunds.map((c) => (
        <Panel
          key={c.id}
          title={c.merchant + " · " + cash(c.remaining) + " outstanding"}
          sub={"Due " + c.due + " · " + cash(c.received) + " received of " + cash(c.promised)}
          action={<Badge state={c.status} />}
        >
          {c.credits.map((id) => (
            <div key={id} className="r-row">
              <span>
                Bank credit #{id} · {cash(data.lines.find((l) => l.id === id)?.amount)}
              </span>
              <Btn onClick={() => run("/refunds/0/" + id, {}, "Credit unlinked")}>Unlink</Btn>
            </div>
          ))}
          {c.remaining > 0 && (
            <div className="r-row">
              <Input
                label="Allocate posted credit"
                value={credit[c.id] || ""}
                onChange={(id) => setCredit({ ...credit, [c.id]: id })}
                options={[
                  { value: "", label: "Select a credit" },
                  ...data.lines
                    .filter((l) => l.amount > 0 && !l.refund && l.amount <= c.remaining)
                    .map((l) => ({
                      value: l.id,
                      label: l.merchant + " · " + cash(l.amount) + " · " + l.day,
                    })),
                ]}
              />
              <Btn
                disabled={!credit[c.id] || busy}
                onClick={async () => {
                  if (await run("/refunds/" + c.id + "/" + credit[c.id], {}, "Credit allocated"))
                    setCredit({});
                }}
              >
                Apply credit
              </Btn>
            </div>
          )}
          {c.draft && (
            <div className="r-inset">
              <b>Follow-up draft · unsent</b>
              <p>{c.draft}</p>
            </div>
          )}
        </Panel>
      ))}
    </div>
  );
}

export default function Reconcile(ctx) {
  const { data, run, tab, go } = ctx;
  const [filter, setFilter] = useState("all");
  const [limit, setLimit] = useState(20);
  const lines = data.lines.filter((l) => filter === "all" || l.status === filter);
  if (tab === "Refunds") return <Claims {...ctx} />;
  return (
    <div className="r-stack">
      <div className="r-pair">
        <Upload {...ctx} />
        <Panel
          title="Reconciliation history"
          action={<Btn onClick={() => go("Refunds")}>Track refunds</Btn>}
        >
          {!data.batches.length && (
            <p>
              Balances are checked against signed bank entries. Exact matches link to your existing
              transactions. Other rows wait for review.
            </p>
          )}
          {data.batches.slice(0, 6).map((b) => (
            <Batch key={b.id} batch={b} run={run} />
          ))}
        </Panel>
      </div>
      {!!data.receipts.length && (
        <Panel
          title="Receipt evidence"
          sub="Check the extracted total, tax and merchant before linking."
        >
          {data.receipts.map((d) => (
            <div className="r-entry" key={d.id}>
              <div>
                <b>
                  {d.merchant} · {cash(d.total)}
                </b>
                <p>{d.evidence.join(" · ") || "Total unavailable"}</p>
                <p>
                  {d.consistent == null
                    ? "No arithmetic check"
                    : d.consistent
                      ? "Arithmetic verified"
                      : "Total mismatch · verify source"}
                </p>
              </div>
              {d.line ? (
                <Btn onClick={() => run("/receipts/" + d.id + "/0", {}, "Unlinked")}>
                  Unlink #{d.line}
                </Btn>
              ) : d.candidates.length ? (
                d.candidates.map((c) => (
                  <Btn
                    key={c.id}
                    onClick={() => run("/receipts/" + d.id + "/" + c.id, {}, "Receipt linked")}
                  >
                    Link {c.merchant} · {c.date} · {Math.round(c.similarity * 100)}%
                  </Btn>
                ))
              ) : (
                <Badge state="No matching debit" />
              )}
            </div>
          ))}
        </Panel>
      )}
      <Panel
        title={"Bank entries · " + lines.length}
        sub="Similarity ranks merchant names. It does not determine fraud."
        action={
          <Input
            label="Show"
            value={filter}
            onChange={setFilter}
            options={["all", "review", "matched", "ignored"]}
          />
        }
      >
        {lines.slice(0, limit).map((l) => (
          <BankRow key={l.id} {...ctx} line={l} />
        ))}
        {lines.length > limit && <Btn onClick={() => setLimit(limit + 20)}>Show 20 more</Btn>}
      </Panel>
    </div>
  );
}
