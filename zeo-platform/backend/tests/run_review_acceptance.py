"""Run the September review gate on an explicitly disposable test environment.

Example: set REVIEW_ACCEPTANCE_DISPOSABLE=1, MONGO_URL, DB_NAME,
REACT_APP_BACKEND_URL and TEST_USER_PASSWORD, then run this script.
Read-only totals checks run after mutation fixtures have finished cleanup.
"""
import os
from pathlib import Path
import subprocess
import sys

MODULES = [
    "slot_scheduling", "patient_staff_workspace_boundary", "invoice_display_enrichment",
    "business_policies", "public_booking_switch", "patient360_review_regressions",
    "next_batch", "staff_sessions", "body_chart_privacy", "booking_mongo_acceptance",
    "stabilization_phase3_availability", "stabilization_phase4_booking",
    "stabilization_phase5_encounters", "stabilization_phase8_billing",
    "stabilization_phase8_independent_qa", "stabilization_phase9_reporting",
    "stabilization_phase10_integrations_assistant", "stabilization_phase11_medications_body_chart",
    "qa_billing_integrity", "qa_clinical_integrity",
]

if __name__ == "__main__":
    if os.getenv("REVIEW_ACCEPTANCE_DISPOSABLE") != "1" or not os.getenv("DB_NAME", "").startswith("medigenie_review_"):
        raise SystemExit("Explicit disposable review environment required")
    for variable in ("MONGO_URL", "REACT_APP_BACKEND_URL", "TEST_USER_PASSWORD"):
        if not os.getenv(variable): raise SystemExit(f"{variable} is required")
    os.environ["REVIEW_MONGO_URL"] = os.environ["MONGO_URL"]
    os.chdir(Path(__file__).resolve().parents[1])
    output = Path("test-results/review")
    output.mkdir(parents=True, exist_ok=True)
    result = subprocess.call([sys.executable, "-m", "pytest", *[f"tests/test_{name}.py" for name in MODULES],
                              "-q", "--tb=short", f"--junitxml={output}/mutations.xml"])
    totals = subprocess.call([sys.executable, "-m", "pytest", "tests/test_patient360_followup_counts.py",
                              "-q", "--tb=short", f"--junitxml={output}/totals.xml"])
    raise SystemExit(result or totals)
