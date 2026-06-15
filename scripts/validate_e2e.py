import config
from src.engine import Engine

E = Engine()
print("LLM via Portkey:", "ON" if E.llm else "OFF (deterministic template — set PORTKEY_API_KEY to enable)")

def ask(q, session=None):
    print("\n" + "=" * 78 + f"\nQ: {q}")
    r = E.answer(q, session)
    print(r["answer"])
    return r

ask("What's wrong with CAST-MTR-02?")
ask("Is BF-BLW-01's low lube oil pressure a hydraulic problem?")   # type-aware: must say lubrication
ask("How urgent is CR-GBX-02 and is the spare available?")          # out-of-stock spare -> order now
ask("Was the bearing temperature spike on UTL-PMP-03 a real fault?")  # transient -> normal
ask("Which machines need attention this week, in priority order?")    # triage

print("\n" + "#" * 78 + "\nMULTI-TURN (focal asset should carry, then switch):")
s = {}
ask("What's going on with HSM-MTR-07?", s)
ask("How long do we have before it fails?", s)     # 'it' -> HSM-MTR-07
ask("And what about CR-MTR-05?", s)                # switch; healthy

print("\n" + "#" * 78 + "\nFEEDBACK LOOP (correction must influence the NEXT diagnosis):")
ask("On CR-GBX-02 the root cause was actually a cooling fan, not gear wear — note it.")  # feedback
r = ask("What's the latest on CR-GBX-02?")     # the logged correction should now resurface
assert r.get("analysis", {}).get("learned"), "feedback loop did not surface the prior correction"
assert "Engineer feedback (logged correction)" in r["analysis"]["sources"], "feedback not cited"
print(">> Feedback loop OK: prior engineer correction was surfaced and cited.")

print("\n" + "#" * 78 + "\nDELAY SEVERITY (unplanned downtime must feed prioritisation):")
det = E.equipment_detail("HSM-HYD-03")["analysis"]
print("HSM-HYD-03 delay_min:", det["risk"]["delay_min"], "| note:", det["delay_note"])
assert det["risk"]["delay_min"] > 0, "delay severity not computed from delay logs"
print(">> Delay severity OK: unplanned downtime is aggregated and drives risk/priority.")
