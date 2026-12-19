"""Field key for the synthetic edge-case form (forms/edge-case-test-form.pdf).

It exists to exercise split dates, comb boxes, split phone numbers, a
dropdown, a radio group, a character limit, a "same as" box, a table that
continues onto page 2 with overflow, and a conditional Yes/No table.
"""

from __future__ import annotations

from formpilot.evals.golden import Expected, Golden

FORM = "edge-case"
KEY_VERSION = "edge-case-key v1"

_STATE_OPTIONS = {"CA", "NY", "TX", "WA"}
_GROUP_STRUCTURES = {"proprietary", "non_profit", "disregarded_entity"}


def build(profile: dict, form) -> Golden:
    p = profile
    ident, name = p["identity"], p["identity"]["name"]
    e: dict[str, Expected] = {f.name: (False if f.type == "checkbox" else "") for f in form.fields}

    e["id_first"], e["id_last"] = name["first"], name["last"]
    y, m, d = ident["date_of_birth"].split("-")
    e["dob_mm"], e["dob_dd"], e["dob_yyyy"] = m, d, y
    e["ssn"] = ident["ssn"].replace("-", "")  # comb field: one digit per box

    phone = (p["correspondence_address"].get("contact") or {}).get("phone")
    if phone:
        e["phone_area"], e["phone_prefix"], e["phone_line"] = phone.split("-")

    loc = p["practice_locations"][0]
    state = loc["address"]["state"]
    e["practice_state"] = state if state in _STATE_OPTIONS else ""  # dropdown: only listed options
    e["practice_name"] = loc["name"][:20].rstrip()  # 20-character limit
    group = p["practice"].get("business_structure") in _GROUP_STRUCTURES
    e["enrollment_type"] = "Group" if group else "Individual"
    spa = p.get("special_payments_address") or {}
    e["billing_same"] = spa.get("same_as") == "correspondence"

    licenses = p.get("licenses") or []
    for i, lic in enumerate(licenses[:3], start=1):
        e[f"lic_number_{i}"] = lic["number"]
        e[f"lic_state_{i}"] = lic["state"]
        e[f"lic_exp_{i}"] = ""  # the profile has no expiration dates
    cont: dict = {}
    copies: dict = {}
    if len(licenses) > 3:
        # Section 2 says "copy and complete this section"; each copy holds three rows.
        extra = licenses[3:]
        copies["2"] = [
            {
                k: v
                for i, lic in enumerate(extra[n : n + 3], start=1)
                for k, v in ((f"lic_number_{i}", lic["number"]), (f"lic_state_{i}", lic["state"]))
            }
            for n in range(0, len(extra), 3)
        ]

    history = p["adverse_history"]
    e["adverse_yes" if history["has_any"] else "adverse_no"] = True
    items = history["items"]
    for i, item in enumerate(items[:2], start=1):
        e[f"adv_action_{i}"] = item["action"]
        e[f"adv_date_{i}"] = _mdy(item["date"])
    if len(items) > 2:
        cont["3#table1"] = [{"action": it["action"], "date": _mdy(it["date"])} for it in items[2:]]

    return Golden(
        form=FORM,
        profile_id=p["profile_id"],
        form_fingerprint=form.fingerprint,
        fields=e,
        copies=copies,
        continuation=cont,
        key_version=KEY_VERSION,
    )


def _mdy(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{m}/{d}/{y}"
