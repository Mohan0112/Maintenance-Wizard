"""
ML layer
========
Per-equipment healthy baselines + z-scores detect WHICH signals have moved
(sensitive, relative to each machine's own normal). Severity banding and RUL are
driven by PHYSICAL proximity to failure thresholds (e.g. vibration vs the ISO
limit), which is realistic and properly differentiated. An IsolationForest gives
multivariate corroboration; a RandomForest maps (progress, rate) -> remaining days.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestRegressor

SENSORS = ["bearing_temp", "vibration", "motor_current", "winding_temp",
           "lube_oil_pressure", "oil_temp", "suction_pressure", "discharge_pressure", "speed"]
FALL_IS_BAD = {"lube_oil_pressure", "suction_pressure", "discharge_pressure"}
# absolute failure limits where known; others fall back to a relative limit
ABS_LIMIT = {"bearing_temp": 95.0, "vibration": 7.1, "winding_temp": 110.0,
             "oil_temp": 80.0, "lube_oil_pressure": 1.5, "suction_pressure": 0.8}
WARN_Z = 2.0          # a metric has "moved" vs its own baseline
WATCH_F, WARN_F, CRIT_F = 0.30, 0.55, 0.85   # physical progress-to-limit bands


class MLLayer:
    def __init__(self, df: pd.DataFrame):
        self.df = df.copy() if df is not None else pd.DataFrame()
        self.empty = self.df.empty or "timestamp" not in self.df or "tag" not in self.df
        if self.empty:
            # no live sensor data (e.g. after demo data is cleared) — stay functional
            self.df = pd.DataFrame(columns=["timestamp", "tag"] + SENSORS)
            self.baselines = {}
            self.iforest = IsolationForest(n_estimators=10, random_state=42).fit(
                np.zeros((2, len(SENSORS))))
            self.rul_model = self._train_rul()
            return
        self.df["timestamp"] = pd.to_datetime(self.df["timestamp"])
        self.df = self.df.sort_values(["tag", "timestamp"])
        self.baselines = self._baselines()
        self.iforest = self._train_anomaly()
        self.rul_model = self._train_rul()

    def _baselines(self):
        b = {}
        for tag, g in self.df.groupby("tag"):
            head = g.head(max(5, int(len(g) * 0.4)))
            b[tag] = {s: (float(head[s].mean()), float(head[s].std() or 1.0) or 1.0)
                      for s in SENSORS if s in g and g[s].notna().any()}
        return b

    def _z(self, tag, s, val):
        mu, sd = self.baselines.get(tag, {}).get(s, (val, 1.0))
        return (val - mu) / (sd or 1.0)

    def _limit_gap(self, tag, s):
        """Return (mu, limit, gap, direction) for physical progress."""
        mu = self.baselines[tag][s][0]
        if s in FALL_IS_BAD:
            limit = ABS_LIMIT.get(s, mu * 0.7)
            return mu, limit, max(mu - limit, 1e-6), -1
        limit = ABS_LIMIT.get(s, mu * 1.5)
        return mu, limit, max(limit - mu, 1e-6), 1

    def _train_anomaly(self):
        rows = []
        for tag, g in self.df.groupby("tag"):
            head = g.head(max(5, int(len(g) * 0.4)))
            for _, r in head.iterrows():
                rows.append([self._z(tag, s, r[s]) if (s in r and pd.notna(r[s])) else 0.0
                             for s in SENSORS])
        X = np.array(rows) if rows else np.zeros((1, len(SENSORS)))
        return IsolationForest(n_estimators=200, contamination=0.02, random_state=42).fit(X)

    def _train_rul(self):
        rng = np.random.default_rng(7)
        X, y = [], []
        for _ in range(500):
            life = int(rng.integers(10, 160))
            age = int(rng.integers(0, life))
            frac = (age / life) ** 1.3                       # 0 (new) .. 1 (failure)
            slope_frac = (1.3 * (age / life) ** 0.3) / life  # progress per day
            X.append([frac + rng.normal(0, 0.02), slope_frac + rng.normal(0, 0.002)])
            y.append(life - age)
        return RandomForestRegressor(n_estimators=300, random_state=42).fit(np.array(X), np.array(y))

    def assess(self, tag: str) -> dict:
        g = self.df[self.df["tag"] == tag]
        if g.empty:
            return {"tag": tag, "band": "unknown", "anomaly": False, "abnormal": [],
                    "driver": None, "rul_days": None}
        latest, recent = g.iloc[-1], g.tail(7)

        zvec, abnormal = [], []
        for s in SENSORS:
            if s in latest and pd.notna(latest[s]):
                z = self._z(tag, s, latest[s])
                zvec.append(z)
                signed = -z if s in FALL_IS_BAD else z          # positive = worse
                if signed >= WARN_Z:
                    mu, limit, gap, _ = self._limit_gap(tag, s)
                    frac = ((mu - latest[s]) if s in FALL_IS_BAD else (latest[s] - mu)) / gap
                    abnormal.append({"metric": s, "value": round(float(latest[s]), 2),
                                     "baseline": round(mu, 2), "limit": round(limit, 2),
                                     "frac": round(float(max(0.0, frac)), 2), "z": round(signed, 1)})
            else:
                zvec.append(0.0)

        iso_flag = int(self.iforest.predict([zvec])[0]) == -1
        if not abnormal:
            band = "normal"
            return {"tag": tag, "band": band, "anomaly": bool(iso_flag),
                    "abnormal": [], "driver": None, "rul_days": None}

        driver = max(abnormal, key=lambda a: a["frac"])
        frac = driver["frac"]
        band = ("critical" if frac >= CRIT_F else "warning" if frac >= WARN_F
                else "watch" if frac >= WATCH_F else "normal")

        # physical slope of the driver toward its limit (per day)
        s = driver["metric"]
        ys = recent[s].to_numpy(dtype=float)
        mu, limit, gap, direction = self._limit_gap(tag, s)
        slope_phys = float(np.polyfit(np.arange(len(ys)), ys, 1)[0]) if len(ys) >= 3 else 0.0
        toward = max(0.0, slope_phys * direction)
        slope_frac = toward / gap

        rul = float(self.rul_model.predict([[min(frac, 1.2), slope_frac]])[0])
        rul = round(min(180.0, max(1.0, rul)), 1)

        return {"tag": tag, "band": band, "anomaly": bool(iso_flag or band != "normal"),
                "abnormal": abnormal, "driver": driver, "rul_days": rul}

    def snapshot(self, tag: str):
        """Per-metric current snapshot for ALL of a machine's sensors (for the detail table)."""
        g = self.df[self.df["tag"] == tag]
        if g.empty:
            return []
        latest = g.iloc[-1]
        out = []
        for s in SENSORS:
            if s in self.baselines.get(tag, {}) and pd.notna(latest.get(s)):
                mu, sd = self.baselines[tag][s]
                z = (latest[s] - mu) / (sd or 1.0)
                signed = -z if s in FALL_IS_BAD else z
                _, limit, _, _ = self._limit_gap(tag, s)
                out.append({"metric": s, "value": round(float(latest[s]), 2),
                            "baseline": round(mu, 2), "z": round(float(z), 2),
                            "limit": round(limit, 2),
                            "band": "abnormal" if signed >= WARN_Z else "normal"})
        return out

    def series(self, tag: str):
        """Per-metric time series for charting."""
        g = self.df[self.df["tag"] == tag]
        if g.empty:
            return {}
        ts = [t.strftime("%b %d") for t in g["timestamp"]]
        res = {}
        for s in SENSORS:
            if s in self.baselines.get(tag, {}) and g[s].notna().any():
                res[s] = {"ts": ts,
                          "values": [None if pd.isna(v) else round(float(v), 2) for v in g[s]],
                          "baseline": round(self.baselines[tag][s][0], 2)}
        return res
