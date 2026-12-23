"""Machine learning features for IshiFi — predictions, anomalies, insights."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LinearRegression

from . import models
from .finance import month
from .database import SessionLocal


class SpendingAnalyzer:
    """ML-powered spending analysis."""

    def __init__(self, user_id: int, db=None):
        self.user_id = user_id
        self.db = db if db is not None else SessionLocal()

    def get_transactions(self, days_back: int = 180):
        """Fetch user transactions from the past N days."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
        txns = self.db.query(models.Transaction).filter(
            models.Transaction.user_id == self.user_id,
            models.Transaction.date >= cutoff,
            models.Transaction.date < datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1),
            models.Transaction.type == "expense",
        ).all()
        return txns

    # ── anomaly detection ────────────────────────────────────────────────
    def detect_anomalies(self, threshold: float = 0.1) -> list[dict]:
        """Find unusual spending patterns using Isolation Forest.

        Returns list of anomalies with severity score (0-1).
        """
        txns = self.get_transactions(days_back=90)
        if len(txns) < 10:
            return []  # Need enough data

        # Prepare features: [amount, day_of_week, hour, category_encoding]
        categories = {key: i for i, key in enumerate(sorted({t.category for t in txns}))}
        X = []
        for tx in txns:
            dow = tx.date.weekday()
            X.append([tx.amount, dow, categories[tx.category]])

        X = np.array(X)
        if X.shape[0] < 10:
            return []

        # Train anomaly detector
        iso_forest = IsolationForest(contamination=threshold, random_state=42)
        predictions = iso_forest.fit_predict(X)
        scores = iso_forest.score_samples(X)  # Negative scores = anomalies

        anomalies = []
        for i, (tx, pred, score) in enumerate(zip(txns, predictions, scores)):
            if pred == -1:  # Anomaly detected
                severity = max(0, -score)  # Normalize to 0-1
                anomalies.append({
                    "transaction_id": tx.id,
                    "amount": tx.amount,
                    "category": tx.category,
                    "note": tx.note,
                    "date": tx.date.isoformat(),
                    "severity": min(1.0, severity),
                    "reason": self._anomaly_reason(tx, txns),
                })
        return sorted(anomalies, key=lambda x: x["severity"], reverse=True)[:5]

    def _anomaly_reason(self, tx: models.Transaction, all_txns: list) -> str:
        """Generate a human-readable reason for the anomaly."""
        cat_avg = np.mean([t.amount for t in all_txns if t.category == tx.category])
        if tx.amount > cat_avg * 2:
            return f"2x higher than typical {tx.category} spend"
        if tx.amount > np.percentile([t.amount for t in all_txns if t.category == tx.category], 90):
            return "Top 10% spending in this category"
        return "Unusual pattern detected"

    # ── spending prediction ──────────────────────────────────────────────
    def predict_next_month(self) -> dict:
        """Forecast spending for next month by category using linear regression."""
        now = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        txns = self.db.query(models.Transaction).filter(
            models.Transaction.user_id == self.user_id,
            models.Transaction.type == "expense",
            models.Transaction.date >= month(now,-6), models.Transaction.date < now,
        ).all()
        monthly_data = defaultdict(lambda: defaultdict(float))
        for tx in txns:
            monthly_data[tx.date.strftime("%Y-%m")][tx.category] += tx.amount
        months = []
        for i in range(6,0,-1):
            period = month(now,-i).strftime("%Y-%m")
            if period not in monthly_data:
                months = []
            else:
                months.append(period)

        predictions = {}
        for category in set(tx.category for tx in txns):
            if len(months) < 3:
                continue

            # Prepare training data
            X = np.array([i for i in range(len(months))]).reshape(-1, 1)
            y = np.array([monthly_data[m].get(category, 0) for m in months])

            if y.sum() == 0:
                continue

            # Train linear regression
            model = LinearRegression()
            model.fit(X, y)

            # Predict next month
            next_idx = len(months)
            pred = max(0, model.predict([[next_idx]])[0])

            predictions[category] = {
                "predicted": round(pred, 2),
                "current_month": round(monthly_data[months[-1]].get(category, 0), 2),
                "trend": "↑" if model.coef_[0] > 0 else "↓",
            }

        return predictions

    # ── smart categorization ─────────────────────────────────────────────
    def suggest_category(self, note: str) -> tuple[str, float]:
        """Suggest a category for a transaction based on its note.

        Returns (category_slug, confidence) tuple.
        """
        if not note:
            return ("other", 0.0)

        note_lower = note.lower()
        from .defaults import DEFAULT_CATEGORIES

        # Simple keyword matching with scoring
        best_match = None
        best_score = 0.0

        for category, keywords in [(c["slug"], [c["slug"], *c["name"].lower().split()]) for c in DEFAULT_CATEGORIES]:
            for keyword in keywords:
                if len(keyword) >= 3 and keyword in note_lower:
                    # Score based on match quality
                    keyword_len = len(keyword)
                    note_len = len(note_lower)
                    score = min(1.0, keyword_len / note_len)

                    if score > best_score:
                        best_score = score
                        best_match = category

        return (best_match or "other", best_score)

    # ── personalized insights ────────────────────────────────────────────
    def generate_insights(self) -> list[str]:
        """Generate personalized spending insights."""
        txns = self.get_transactions(days_back=90)
        if not txns:
            return []

        insights = []
        symbol = self.db.get(models.User, self.user_id).currency
        df = pd.DataFrame([
            {
                "amount": t.amount,
                "category": t.category,
                "date": t.date,
                "day_of_week": t.date.strftime("%A"),
                "hour": t.date.hour if t.date.hour not in (0, 12) else None,
            }
            for t in txns
        ])

        # Insight 1: Highest spending category
        top_cat = df.groupby("category")["amount"].sum().idxmax()
        top_amt = df[df["category"] == top_cat]["amount"].sum()
        insights.append(f"💸 {top_cat.title()} is your biggest spend at {symbol}{int(top_amt)}")

        # Insight 2: Day of week pattern
        dow_spending = df.groupby("day_of_week")["amount"].sum()
        heaviest_day = dow_spending.idxmax()
        insights.append(f"📅 You spend most on {heaviest_day}s")

        # Insight 3: Time of day pattern
        hours = pd.to_numeric(df["hour"], errors="coerce")
        morning_spend = df[hours < 12]["amount"].sum()
        evening_spend = df[hours >= 18]["amount"].sum()
        if evening_spend > morning_spend:
            insights.append("🌙 Most spending happens in the evening")
        elif morning_spend > evening_spend:
            insights.append("☀️ You're an early spender — most action before noon")

        # Insight 4: Savings opportunity
        avg_daily = df["amount"].sum() / 90
        if avg_daily > 500:
            potential = avg_daily * 0.1  # 10% reduction
            insights.append(f"💡 Cutting 10% could save {symbol}{int(potential)}/day = {symbol}{int(potential*30)}/month")

        # Insight 5: Frequency vs amount
        freq = len(df)
        if freq > 90:
            insights.append(f"⚡ You log {freq} transactions — that's {round(freq/90, 1)}/day on average")

        return insights[:5]  # Return top 5 insights

    def close(self):
        """Close the database session."""
        self.db.close()


def analyze_user(user_id: int) -> dict:
    """Run full ML analysis for a user."""
    analyzer = SpendingAnalyzer(user_id)

    try:
        return {
            "anomalies": analyzer.detect_anomalies(),
            "enough_data": len(analyzer.get_transactions(90)) >= 10,
            "predictions": analyzer.predict_next_month(),
            "insights": analyzer.generate_insights(),
        }
    finally:
        analyzer.close()
