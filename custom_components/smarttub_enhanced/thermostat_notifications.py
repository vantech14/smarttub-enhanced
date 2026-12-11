"""Build persistent temperature-command alerts without exposing account identifiers."""
from hashlib import sha256


def _temperature(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return f"{value:.1f} °C"
    return "Not available"


def temperature_failure_notification(spa_name, entry_id, spa_id, record):
    """One notification per spa/entry; a new failure replaces the previous one."""
    reasons = {
        "preflight_failed": "Unable to read the current setting before sending the command.",
        "write_unconfirmed": "The write returned an error and the requested target could not be confirmed.",
        "confirmation_timeout": "The SmartTub API did not confirm the requested target within the configured time.",
        "previous_unconfirmed": "The previous command could not be reconciled; the new command was not sent.",
    }
    reason = reasons.get(record.get("result"), "The requested temperature could not be confirmed.")
    actual = record.get("actual")
    source = "/status" if record.get("actual_source") == "status" else "fullStatus"
    message = [
        f"**{spa_name}**",
        reason,
        f"Requested target: **{_temperature(record.get('requested'))}**",
        f"Last target observed during the command ({source}): **{_temperature(actual)}**",
    ]
    full_status = record.get("full_status_actual")
    if source == "/status" and full_status is not None:
        message.append(f"Target reported by fullStatus: **{_temperature(full_status)}**")
    status = record.get("status_endpoint_actual")
    if status is not None and (source != "/status" or status != actual):
        message.append(f"Target reported by /status: **{_temperature(status)}**")
    if record.get("status_endpoint_error"):
        message.append(f"Additional status read failed: {record['status_endpoint_error']}")
    if record.get("error"):
        message.append(f"Command detail: {record['error']}")
    if record.get("readback_error"):
        message.append(f"Readback error: {record['readback_error']}")
    if record.get("confirmation_seconds") is not None:
        message.append(f"Confirmation elapsed: {record['confirmation_seconds']:.1f} seconds")
    if record.get("completed_at"):
        message.append(f"Time (UTC): {record['completed_at']}")
    message.append("The API may be delayed or reporting an incorrect target. This alert does not prove that the spa rejected the command. Check the physical spa and official SmartTub app before retrying. The alert remains until dismissed; a later failure replaces it.")
    key = sha256(f"{entry_id}:{spa_id}".encode()).hexdigest()[:24]
    return {
        "title": "SmartTub Enhanced – Temperature command not confirmed",
        "message": "\n\n".join(message),
        "notification_id": f"smarttub_enhanced_temperature_{key}",
    }
