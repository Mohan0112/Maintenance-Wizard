"""Agent core: type-aware diagnosis, risk+procurement, fault-specific steps, synthesis."""
from __future__ import annotations

BEARING = ["Trend bearing temperature and vibration vs baseline",
           "Inspect bearing and grease condition", "Re-grease or replace the bearing",
           "Re-align coupling; confirm vibration < 2.8 mm/s", "Reset the lubrication schedule"]


def diagnose_rule(eq_type: str, metrics: set) -> dict:
    has = lambda *m: any(x in metrics for x in m)
    if eq_type == "ac_motor":
        if has("motor_current", "winding_temp"):
            return _d("Overcurrent / overheating", "overload, supply imbalance, or winding fault", None,
                      "motor overcurrent overload winding temperature cooling",
                      ["Check the driven load and supply balance for overload",
                       "Clean cooling passages and verify ventilation",
                       "Take thermography on the windings",
                       "Reduce/rebalance load until the condition clears",
                       "If a winding fault is suspected, schedule electrical testing"])
        return _d("Bearing degradation", "lubrication loss or bearing wear", "bearing",
                  "bearing temperature vibration lubrication grease", BEARING)
    if eq_type == "centrifugal_pump":
        if has("suction_pressure"):
            return _d("Cavitation", "choked suction strainer or low NPSH", "impeller",
                      "cavitation suction pressure strainer NPSH impeller",
                      ["Check suction pressure and clean the suction strainer",
                       "Open any throttled suction valve",
                       "Verify NPSH available exceeds required",
                       "Inspect impeller for erosion on next opportunity",
                       "Confirm flow and vibration normal"])
        return _d("Bearing degradation", "lubrication loss or bearing wear", "bearing",
                  "pump bearing vibration", BEARING)
    if eq_type == "hydraulic_unit":
        return _d("Low system pressure", "relief-valve drift, internal leakage, or pump wear", "relief valve",
                  "hydraulic system pressure relief valve oil temperature leakage",
                  ["Check system pressure vs setpoint and oil temperature",
                   "Inspect, reset or replace the relief valve",
                   "Check for internal leakage; replace the seal kit if needed",
                   "Verify pump output and filters",
                   "Confirm actuation speed restored"])
    if eq_type == "blower":
        if has("lube_oil_pressure"):
            return _d("Lubrication risk (low lube-oil pressure)",
                      "lube pump wear or clogged filter (not a hydraulic fault)", "lube",
                      "blower lube oil pressure lubrication pump filter",
                      ["Check the lube pump and oil filter",
                       "Restore lube-oil pressure before continued running",
                       "Monitor bearing temperature closely",
                       "Replace the lube pump if worn",
                       "Re-check oil level and quality"])
        return _d("Bearing degradation", "lubrication loss or bearing wear", "bearing",
                  "blower bearing vibration", BEARING)
    if eq_type == "gearbox":
        return _d("Gear / bearing wear", "wear with oil contamination", "bearing",
                  "gearbox vibration oil temperature wear metal particles",
                  ["Trend vibration and oil temperature",
                   "Draw an oil sample; check for metal particles",
                   "Change oil (ISO VG320) if contaminated; shorten the interval",
                   "Plan a bearing/gear inspection if vibration keeps rising",
                   "Pre-order the gearbox bearing if lead time is long"])
    if eq_type == "id_fan":
        return _d("Imbalance", "dust deposit or loss of balance", "balancing",
                  "fan imbalance vibration balancing dust",
                  ["Inspect the impeller for dust buildup and clean it",
                   "Re-balance the impeller",
                   "Trend vibration vs baseline",
                   "Check mounting and coupling",
                   "Confirm vibration returns to normal"])
    if eq_type == "compressor":
        return _d("Performance degradation", "filter/cooling or valve wear", "filter",
                  "compressor discharge pressure oil temperature filter",
                  ["Check inlet filter differential; replace if high",
                   "Verify cooling and oil temperature", "Inspect valves",
                   "Trend discharge pressure", "Log findings"])
    return _d("Abnormal condition", "deviation from normal operating range", None,
              "abnormal condition maintenance",
              ["Inspect the affected component", "Compare readings to baseline",
               "Schedule corrective work"])


def _d(fault, root, part_kw, query, steps):
    return {"fault": fault, "root_cause": root, "part_kw": part_kw, "query": query, "steps": steps}


# Sustained unplanned downtime (minutes, recent window) that signals a real
# operational bottleneck and should escalate risk/urgency. Derived from delay logs,
# not hardcoded per asset.
DELAY_HIGH_MIN = 180

_LEVELS = ["low", "medium", "high", "critical"]


def _bump(level, by=1):
    return _LEVELS[min(len(_LEVELS) - 1, _LEVELS.index(level) + by)]


def risk_assess(band, rul_days, criticality, spare, delay_min=0):
    base = {"normal": "low", "watch": "low", "warning": "medium", "critical": "high"}[band]
    if band == "critical" and criticality in ("high", "critical"):
        base = "critical"
    elif band == "warning" and criticality == "critical":
        base = "high"
    # delay severity: a machine repeatedly stopping the line is a bottleneck. Sustained
    # unplanned downtime escalates the risk LEVEL for operationally important assets, and
    # escalates urgency/priority for everything (see below).
    delay_high = bool(delay_min and delay_min >= DELAY_HIGH_MIN)
    if delay_high and band in ("warning", "watch") and criticality in ("high", "critical"):
        base = _bump(base)
    if band in ("normal", "watch") and (rul_days is None or rul_days > 14):
        urgency = "monitor"
    elif band == "critical" or (rul_days is not None and rul_days <= 3):
        urgency = "now"
    elif band == "warning" or (rul_days is not None and rul_days <= 14):
        urgency = "soon"
    else:
        urgency = "monitor"
    if delay_high and urgency == "monitor":
        urgency = "soon"
    procure_now = bool(spare and (spare["stock"] == 0 or
                                  (rul_days is not None and spare["lead"] > rul_days)))
    return {"level": base, "urgency": urgency, "procure_now": procure_now,
            "delay_min": int(delay_min or 0), "delay_high": delay_high}


def template_answer(a: dict) -> str:
    if a["band"] == "normal":
        base = (f"{a['name']} ({a['tag']}) is operating within normal limits — no abnormality "
                f"detected against its baseline. Continue routine monitoring.")
        extra = []
        if a.get("delay_note"):
            extra.append(a["delay_note"])
        if a.get("learned"):
            extra.append("Engineer-confirmed history (learned from feedback): "
                         + "; ".join(a["learned"]))
        return base + ((" " + " ".join(extra)) if extra else "")
    lines = [f"{a['name']} ({a['tag']}) — {a['fault']}.",
             f"Likely root cause: {a['root_cause']}."]
    d = a["driver"]
    if d:
        lines.append(f"Evidence: {d['metric'].replace('_',' ')} at {d['value']} vs baseline "
                     f"{d['baseline']} (failure limit {d['limit']}; ~{int(d['frac']*100)}% of the way there).")
    if a["rul_days"] is not None:
        lines.append(f"Estimated remaining useful life: ~{a['rul_days']} days.")
    if a.get("delay_note"):
        lines.append(a["delay_note"])
    lines.append(f"Risk: {a['risk']['level'].upper()} | urgency: {a['risk']['urgency']}.")
    if a.get("learned"):
        lines.append("Engineer-confirmed history (learned from feedback):")
        lines += [f"  • {n}" for n in a["learned"]]
    if a["recommendations"]:
        lines.append("Recommended actions:")
        lines += [f"  {i+1}. {s}" for i, s in enumerate(a["recommendations"])]
    if a.get("spare_note"):
        lines.append(a["spare_note"])
    if a["sources"]:
        lines.append("Sources: " + "; ".join(a["sources"]))
    return "\n".join(lines)


def synthesize(a: dict, llm) -> str:
    if llm is None:
        return template_answer(a)
    try:
        from langchain_core.messages import SystemMessage, HumanMessage
        sys = ("You are the Maintenance Wizard for steel-plant engineers. Answer using ONLY the "
               "analysis provided. Do not invent facts, numbers, or sources. Be concise and "
               "practical, and cite the provided sources by name.")
        return llm.invoke([SystemMessage(content=sys),
                           HumanMessage(content="Analysis:\n" + str(a))]).content
    except Exception:
        return template_answer(a)
