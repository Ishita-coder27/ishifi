import { useState, useEffect, useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { useToast } from "../components/ui";
import { Btn } from "./risk/ui";
import Liquidity from "./risk/Liquidity";
import Reconcile from "./risk/Reconcile";
import Operations from "./risk/Operations";
import "../styles/risk.css";

const tabs = ["Cash flow", "Debt", "Reconcile", "Refunds", "Alerts", "Workflows", "Controls", "Models"];
const path = "/api/risk";

export default function Risk() {
  const [params, setParams] = useSearchParams();
  const tab = tabs.includes(params.get("view")) ? params.get("view") : tabs[0];
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const toast = useToast();
  const refresh = useCallback(async () => {
    try {
      const res = await api.get(path);
      setData(res);
      setError("");
    } catch (e) {
      setError(e.message);
    }
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);
  const go = (view) => setParams({ view });
  async function run(endpoint, body, success, method = "post") {
    if (busy) return;
    setBusy(true);
    try {
      const result = await api[method](path + endpoint, body);
      if (success) toast.success(typeof success === "function" ? success(result) : success);
      await refresh();
      return result;
    } catch (e) {
      toast.error(e.message);
      return null;
    } finally {
      setBusy(false);
    }
  }
  const ctx = { data, run, tab, go, busy };
  return (
    <div className="risk">
      <div className="r-row r-spread">
        <div>
          <h2>
            {tab === "Cash flow"
              ? "Cash-flow outlook"
              : tab === "Models"
                ? "Model monitoring"
                : tab === "Reconcile"
                  ? "Statement matching"
                  : tab === "Controls"
                    ? "Operational controls"
                    : tab}
          </h2>
          <p>Check upcoming payments, reconcile records and review automated checks.</p>
        </div>
        <Btn onClick={refresh}>Refresh</Btn>
      </div>
      <nav className="r-tabs" aria-label="Risk tools">
        {tabs.map((t) => (
          <button key={t} aria-current={t === tab ? "page" : undefined} onClick={() => go(t)}>
            {t}
          </button>
        ))}
      </nav>
      {error && <p role="alert">{error}</p>}
      {!data && !error && <div className="skeleton" style={{ height: 240 }} />}
      {data && (
        <>
          <div hidden={!tabs.slice(0, 2).includes(tab)}>
            <Liquidity {...ctx} />
          </div>
          {["Reconcile", "Refunds"].includes(tab) && <Reconcile {...ctx} />}
          {tabs.slice(4).includes(tab) && <Operations {...ctx} />}
        </>
      )}
    </div>
  );
}
