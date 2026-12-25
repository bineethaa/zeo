from decimal import Decimal

from routes.billing_routes import _merge_invoice_display_data, _resolved_tax_rate


def test_legacy_invoice_display_names_are_enriched_without_overwriting_snapshots():
    rows = [
        {"invoice_id": "legacy", "patient_id": "pat-1", "clinic_id": "clinic-1"},
        {
            "invoice_id": "snapshotted",
            "patient_id": "pat-1",
            "branch_id": "clinic-1",
            "patient_snapshot": {"name": "Original Patient"},
            "template_snapshot": {"legal_name": "Original Clinic"},
        },
    ]
    result = _merge_invoice_display_data(
        rows,
        {"pat-1": {"patient_id": "pat-1", "name": "Current Patient", "phone": "9999999999"}},
        {"clinic-1": {"clinic_id": "clinic-1", "name": "Current Clinic"}},
    )

    assert result[0]["patient"]["name"] == "Current Patient"
    assert result[0]["branch"]["name"] == "Current Clinic"
    assert result[1]["patient_snapshot"]["name"] == "Original Patient"
    assert result[1]["template_snapshot"]["legal_name"] == "Original Clinic"
    assert "patient_snapshot" not in rows[0]


def test_no_tax_mode_always_zeroes_stale_or_submitted_tax_rate():
    assert _resolved_tax_rate("none", 18, 18) == Decimal("0")
    assert _resolved_tax_rate("none", None, 18) == Decimal("0")
    assert _resolved_tax_rate("cgst_sgst", None, 18) == Decimal("18")
    assert _resolved_tax_rate("igst", 12, 18) == Decimal("12")
