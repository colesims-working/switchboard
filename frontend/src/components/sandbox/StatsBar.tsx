/** Top HUD: messages, tokens with budget bar, avg latency, elapsed time. */

import { useEffect, useState } from "react";
import { useSessionStore } from "../../stores/sessionStore";

export function StatsBar() {
  const { stats, activeSession } = useSessionStore();
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!activeSession) return;
    const start = new Date(activeSession.created).getTime();
    const tick = () => setElapsed(Math.floor((Date.now() - start) / 1000));
    tick();
    const id = setInterval(tick, 1000);
    return () => clearInterval(id);
  }, [activeSession]);

  if (!stats) return null;

  const budgetPct = stats.budget_percent;
  const budgetColor =
    budgetPct >= 100 ? "var(--danger)" : budgetPct >= 80 ? "var(--warning)" : "var(--primary)";

  const formatTime = (s: number) => {
    const m = Math.floor(s / 60);
    const sec = s % 60;
    return `${m}:${String(sec).padStart(2, "0")}`;
  };

  return (
    <div className="stats-bar">
      <div className="stats-bar__item">
        <span className="stats-bar__label">Messages</span>
        <span className="stats-bar__value">{stats.total_messages}</span>
      </div>

      <div className="stats-bar__item stats-bar__budget">
        <span className="stats-bar__label">
          Tokens: {stats.tokens_used.toLocaleString()} / {stats.token_budget.toLocaleString()}
        </span>
        <div className="stats-bar__bar">
          <div
            className="stats-bar__fill"
            style={{
              width: `${Math.min(budgetPct, 100)}%`,
              background: budgetColor,
            }}
          />
        </div>
      </div>

      <div className="stats-bar__item">
        <span className="stats-bar__label">Avg Latency</span>
        <span className="stats-bar__value">{stats.avg_latency_ms}ms</span>
      </div>

      <div className="stats-bar__item">
        <span className="stats-bar__label">Elapsed</span>
        <span className="stats-bar__value">{formatTime(elapsed)}</span>
      </div>

      {activeSession?.status === "paused" && <span className="stats-bar__paused">PAUSED</span>}
    </div>
  );
}
