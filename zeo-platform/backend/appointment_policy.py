"""Shared appointment terminal-state policy (including legacy spellings)."""
TERMINAL_APPOINTMENT_STATUSES = frozenset({
    "completed", "cancelled", "canceled", "no show", "rescheduled", "expired", "deleted",
})


def normalize_appointment_status(status):
    return " ".join(str(status or "").strip().lower().replace("_", " ").split())


def is_terminal_appointment(status):
    return normalize_appointment_status(status) in TERMINAL_APPOINTMENT_STATUSES
