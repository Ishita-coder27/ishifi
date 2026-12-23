import { money } from "../../lib/format";

export const cash = (v) => (v == null ? "—" : money(v, { decimals: Number.isInteger(+v) ? 0 : 2 }));
export const pct = (v) => (v == null ? "—" : v + "%");
export const displayDate = (iso) =>
  new Date(iso + "T12:00:00").toLocaleDateString("en-GB", { month: "short", day: "numeric" });
export function Panel({ title, sub, action, children, cls = "" }) {
  return (
    <section className={"card card-pad risk-panel " + cls}>
      <div className="r-row r-spread">
        <div>
          <h3>{title}</h3>
          {sub && <p>{sub}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}
export function Btn({ primary, children, ...props }) {
  return (
    <button
      type="button"
      className={"btn btn-sm " + (primary ? "btn-primary" : "btn-ghost")}
      {...props}
    >
      {children}
    </button>
  );
}
export function Metric({ label, value, note, bad }) {
  return (
    <div className="r-metric">
      <span>{label}</span>
      <strong className={bad ? "r-negative" : ""}>{value}</strong>
      <small>{note}</small>
    </div>
  );
}
export function Input({ label, value, onChange, options, type = "number", ...props }) {
  return (
    <label className="r-field">
      <span>{label}</span>
      {options ? (
        <select className="input" value={value} onChange={(e) => onChange(e.target.value)} {...props}>
          {options.map((o) => (
            <option key={o.value ?? o} value={o.value ?? o}>
              {o.label ?? o}
            </option>
          ))}
        </select>
      ) : (
        <input
          type={type}
          className="input"
          step={type === "number" ? "any" : undefined}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          {...props}
        />
      )}
    </label>
  );
}
export function Check({ value, onChange, children }) {
  return (
    <label className="r-check">
      <input type="checkbox" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
      {children}
    </label>
  );
}
export function Badge({ state }) {
  return (
    <span
      className={
        "r-tag " +
        (["Pass", "Closed", "matched"].includes(state)
          ? "r-ok"
          : ["Review", "Overdue", "review"].includes(state)
            ? "r-warn"
            : "")
      }
    >
      {state}
    </span>
  );
}
export function Checks({ items }) {
  return items.map((item) => (
    <div className="r-entry" key={item.name}>
      <div>
        <b>{item.name}</b>
        <p>{item.note}</p>
      </div>
      <Badge state={item.state} />
    </div>
  ));
}
