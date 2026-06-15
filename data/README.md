# Maintenance Wizard — sample test dataset

A coherent, fictional steel-plant dataset for exercising the analysis end to end. Everything lines up across files: a machine that drifts in `sensor_readings.csv` also appears in the fault messages, anomaly alerts, delay logs, a past maintenance record, the relevant manual/SOP, and a spare with a real lead time.

`sensor_readings.csv` is the **~500-row analytical core** (504 rows: 14 machines × 36 daily snapshots). The other files are realistically sized companions.

## Files → problem-statement input types

| File | Input category |
|------|----------------|
| `sensor_readings.csv` | Condition monitoring — sensor data (wide, 9 metrics; **deliberately messy headers** to test fuzzy column mapping) |
| `anomaly_alerts.csv` | Condition monitoring — abnormality alerts |
| `fault_messages.csv` | Operational — fault/error messages from equipment/control |
| `delay_logs.csv` | Operational — equipment delay logs |
| `incident_records.csv` | Operational — historical breakdown summaries |
| `maintenance_records.csv` | Knowledge — historical maintenance records (also serve as **precedents**) |
| `spare_parts.csv` | Knowledge — spares availability + procurement lead time |
| `equipment_master.csv` | Equipment registry (type, area, criticality) |
| `knowledge/manual_*.md` | Knowledge — equipment manuals |
| `knowledge/sop_*.md` | Knowledge — maintenance SOPs |
| `failure_reports/rca_*.md` | Operational — failure-analysis reports |
| `sample_queries.md` | User interaction — natural-language queries (single + multi-turn + feedback) |

## The fleet

14 machines across 6 areas (Caster, Hot Strip Mill, Blast Furnace, Sinter Plant, Cold Rolling, Utilities) spanning 8 types (ac_motor, centrifugal_pump, hydraulic_unit, blower, compressor, id_fan, conveyor, gearbox), with mixed criticality and health states. Each machine has its **own** baseline values.

## Expected findings (ground truth to validate against)

| Machine | Type / criticality | What the analysis should surface | Risk driver | Should cite |
|---|---|---|---|---|
| **CAST-MTR-02** | ac_motor / high | Bearing degradation; root cause lubrication loss. Anomaly on bearing temp + vibration (58→92 °C, 2.3→7.7 mm/s); current flat. | High; spare in stock (3-day lead) → urgency **soon**, not now | AC Motor manual, bearing SOP, RCA precedent |
| **HSM-MTR-07** | ac_motor / critical | Overcurrent / overheating under load. Anomaly on motor current + winding temp. | **Critical** machine | AC Motor manual (current/cooling) |
| **HSM-HYD-03** | hydraulic_unit / high | Low system pressure + rising oil temp; relief-valve drift / leakage. | High; relief valve **out of stock (14-day lead)** → order now | Hydraulic manual + SOP |
| **BF-BLW-01** | blower / critical | Low **lube-oil** pressure + rising bearing temp = lubrication risk — **NOT a hydraulic fault** (type-aware test). | Critical; lube pump **out of stock (12-day lead)** → order now | Blower manual |
| **CR-GBX-02** | gearbox / high | Gear wear; rising vibration + oil temp; metal particles in oil. | High/urgent; gearbox bearing **out of stock (21-day lead)** → pre-order | Gearbox oil-analysis SOP + RCA precedent |
| **BF-PMP-07** | centrifugal_pump / high | Cavitation; falling suction pressure + rising vibration. | High; impeller long lead (18 days) | Pump manual + cavitation SOP + precedent |
| **SNT-FAN-04** | id_fan / medium | Imbalance. Vibration is high **for this fan** (baseline ~1.2 → ~4.5 mm/s) though modest in absolute terms — **per-equipment baseline test**. | Medium; balancing kit in stock (2 days) | Imbalance maintenance precedent |
| **UTL-PMP-03** | centrifugal_pump / medium | A **transient** bearing-temp/vibration spike mid-window that recovers — should be noted, **not over-alarmed** as a sustained fault. | Low | — |
| CAST-PMP-01 | centrifugal_pump / high | Borderline: mild suction-pressure drift; watch. | — | Pump manual (if flagged) |
| BF-CMP-02, SNT-CNV-01, CR-MTR-05, UTL-CMP-01, HSM-FAN-09 | mixed | **Normal** — stable readings. | — | — |

## Capabilities specifically exercised

- **Per-equipment baselines** — `SNT-FAN-04`'s problem (4.5 mm/s) is obvious against its own ~1.2 baseline but would look unremarkable beside larger machines' ~2.5; confirm it isn't masked by a type average.
- **Type-aware diagnosis** — `BF-BLW-01`'s low lube-oil pressure must be read as lubrication (blower), not a hydraulic fault.
- **Over-alarm restraint** — `UTL-PMP-03`'s transient spike should not be treated as a sustained failure.
- **Risk + procurement** — out-of-stock spares (gearbox bearing 21 d, relief valve 14 d, lube pump 12 d) should escalate risk/urgency and trigger an "order now".
- **Explainability** — answers should cite the matching manual / SOP / past record.
- **Fuzzy ingestion** — the sensor headers (`Bearing Temp (°C)`, `Vibration RMS (mm/s)`, …) test the adapter's column mapping.

## How to use

1. Point ingestion at the CSVs (start with `sensor_readings.csv` + `equipment_master.csv`).
2. Index `knowledge/` and `failure_reports/` into the RAG store.
3. Run the prompts in `sample_queries.md` and compare answers to the table above.

All data is synthetic and seeded (reproducible).
