"""Field key for CMS-855I: what every field should contain for a given profile.

This is written by hand from the form's instructions, field by field, and is
deliberately independent of the transform library and the fill engine. It is
the answer key, so it should read like the form: one block per section.

Rules applied throughout (all synthetic profiles are new or revalidating
enrollments, not change requests):
  * "Change / Add / Remove / Terminate" boxes and the effective dates that go
    with them are for change requests, so they stay blank.
  * A Yes/No pair with no answer in the profile leaves both boxes unticked.
  * Signature fields are excluded; "date signed" stays blank for a person to fill.
  * Section 4A-4E apply only with a private practice; with reassign_all, the
    practice locations go in 4F (a and b) instead of 4B.
  * Items beyond the form's slots go to copies of the section (licenses 2B,
    locations 4B, reassignments 4F, managing employees 6) or, for table rows,
    to a continuation list.

Judgement calls TK should check are marked "CHECK:".
"""

from __future__ import annotations

from formpilot.evals.golden import Expected, Golden

FORM = "cms-855i"
KEY_VERSION = "cms-855i-key v1"

SIGNATURE_FIELDS = {"Signature1", "Signature2"}

# Section 2G grid: text fields 7-1 ... 7-72, one per specialty.
_SPECIALTY_PREFIX = "7-"

_REASON_BOX = {
    "new_enrollee": "CheckBox1",
    "order_certify_to_individual": "CheckBox2",
    "another_mac": "CheckBox3",
    "revalidation": "CheckBox4",
    "reactivation": "CheckBox5",
    "change": "CheckBox6",
    "voluntary_termination": "CheckBox7",
}
_OTHER_NAME_BOX = {"former": "CheckBox5-1", "professional": "CheckBox5-2", "other": "CheckBox5-3"}
_NPP_BOX = {
    "Anesthesiology Assistant": "CheckBox28",
    "Certified Nurse Midwife": "CheckBox29",
    "Certified Registered Nurse Anesthetist": "CheckBox30",
    "Clinical Nurse Specialist": "CheckBox31",
    "Clinical Social Worker": "CheckBox32",
    "Mass Immunization Roster Biller": "CheckBox33",
    "Nurse Practitioner": "CheckBox34",
    "Occupational Therapist in Private Practice": "CheckBox35",
    "Physical Therapist in Private Practice": "CheckBox36",
    "Physician Assistant": "CheckBox37",
    "Psychologist, Clinical": "CheckBox38",
    "Psychologist Billing Independently": "CheckBox39",
    "Qualified Audiologist": "CheckBox40",
    "Qualified Speech Language Pathologist": "CheckBox41",
    "Registered Dietitian or Nutrition Professional": "CheckBox42",
}
_ARRANGEMENT_BOX = {
    "reassign_all": "CheckBox11-1",
    "private_and_reassign": "CheckBox11-2",
    "private_only": "CheckBox11-3",
}
_STRUCTURE_BOX = {
    "proprietary": "CheckBox11-4",
    "non_profit": "CheckBox11-5",
    "disregarded_entity": "CheckBox11-6",
    "sole_proprietor_ssn": "CheckBox12-1",
    "sole_proprietor_ein": "CheckBox12-2",
}
_FACILITY_BOX = {
    "ambulatory_surgical_center": "CheckBox13-1",
    "telehealth_business_office": "CheckBox13-2",
    "telehealth_home_office": "CheckBox13-2-2",
    "hospital": "CheckBox13-3",
    "indian_health_service": "CheckBox13-4",
    "private_office": "CheckBox13-5",
    "retirement_community": "CheckBox13-6",
    "skilled_nursing_facility": "CheckBox13-7",
    "other": "CheckBox13-8",
}

# Table rows: (action, date, taken by) for each of the three rows.
_ADVERSE_ROWS = {
    "3/C#table1": [("10-1", "10-2", "10-3"), ("10-4", "10-5", "10-6"), ("10-7", "10-8", "10-9")],
    "4/A#table1": [
        ("11-5-1", "11-5-2", "11-5-3"),
        ("11-6-1", "11-6-2", "11-6-3"),
        ("11-7-1", "11-7-2", "11-7-3"),
    ],
    "6/B#table1": [
        ("18-14-1", "18-14-2", "18-14-3"),
        ("18-15-1", "18-15-2", "18-15-3"),
        ("18-16-1", "18-16-2", "18-16-3"),
    ],
}
_ADVERSE_ROLES = ("final_adverse_legal_action", "date", "action_taken_by")
_HOME_ROWS = [
    (f"15-{r}-1", f"15-{r}-2", f"15-{r}-3", f"15-{r}-4") for r in range(4, 15)
]  # rows 2-12; row 1 is below because its names skip "-3"
_HOME_ROW_1 = ("15-3-1", "15-3-2", "15-3-4", "15-3-5")
_HOME_ROLES = ("city_town", "county", "state_territory", "zip_code")


# --------------------------------------------------------------------------- formatting


def mdy(iso: str | None) -> str:
    if not iso:
        return ""
    y, m, d = iso[:10].split("-")
    return f"{m}/{d}/{y}"


def mi(name: dict) -> str:
    return (name.get("middle") or "")[:1].upper()


def s(value) -> str:
    return "" if value is None else str(value)


# --------------------------------------------------------------------------- key


def build(profile: dict, form) -> Golden:
    """Expected values for every non-signature field of ``form`` (a FormStructure)."""
    e: dict[str, Expected] = {
        f.name: (False if f.type in ("checkbox", "radio") else "")
        for f in form.fields
        if f.name not in SIGNATURE_FIELDS
    }
    copies: dict[str, list[dict[str, Expected]]] = {}
    cont: dict[str, list[dict[str, str]]] = {}
    notes: list[str] = []

    def put(name: str, value: Expected) -> None:
        if name not in e:
            raise KeyError(f"field {name} not on form")
        e[name] = value

    def yes_no(yes: str, no: str, answer: bool | None) -> None:
        if answer is True:
            put(yes, True)
        elif answer is False:
            put(no, True)

    p = profile
    ident = p["identity"]
    name = ident["name"]
    practice = p["practice"]
    private = practice["arrangement"] != "reassign_all"

    # ---- Section 1A: reason for submitting
    put(_REASON_BOX[p["application"]["reason"]], True)
    put("4-1", mdy(p["application"].get("termination_date")))
    # Section 1B lists what is changing: only for change requests, so blank.

    # ---- Section 2A: individual information
    put("5-1", name["first"])
    put("5-2", mi(name))
    put("5-3", name["last"])
    put("5-4", s(name.get("suffix")))
    other = ident.get("other_names") or []
    if other:
        o = other[0]
        put("5-5", o["name"]["first"])
        put("5-6", mi(o["name"]))
        put("5-7", o["name"]["last"])
        put("5-8", s(o["name"].get("suffix")))
        put(_OTHER_NAME_BOX[o["type"]], True)
        put("5-9", s(o.get("other_description")) if o["type"] == "other" else "")
        if len(other) > 1:
            notes.append("CHECK: more than one other name; extra names are not on the form")
    put("5-10", ident["ssn"])
    put("5-11", mdy(ident["date_of_birth"]))
    put("5-12", s(ident.get("medicare_ptan")))
    put("5-13", ident["npi"])
    put("5-14", s(ident.get("professional_school")))
    put("5-15", s(ident.get("graduation_year")))

    # ---- Section 2B: license, certification, DEA (one slot each)
    licenses = p.get("licenses") or []

    def license_fields(lic: dict) -> dict[str, Expected]:
        out: dict[str, Expected] = {
            "CheckBox5-4": True,
            "5-16": lic["number"],
            "5-17": mdy(lic["effective_date"]),
            "5-18": lic["state"],
            "CheckBox5-9": lic.get("compact") is True,
            "CheckBox5-10": lic.get("compact") is False,
        }
        return out

    if licenses:
        e.update(license_fields(licenses[0]))
        if len(licenses) > 1:
            copies["2/B"] = [license_fields(lic) for lic in licenses[1:]]
    else:
        put("CheckBox5-5", True)

    certs = p.get("certifications") or []
    if certs:
        c = certs[0]
        e.update(
            {
                "CheckBox5-6": True,
                "5-19": c["number"],
                "5-20": mdy(c["effective_date"]),
                "5-21": c["certifying_entity"],
                "5-22": s(c.get("state")),
            }
        )
    else:
        put("CheckBox5-7", True)

    deas = p.get("dea_registrations") or []
    if deas:
        d = deas[0]
        e.update(
            {
                "CheckBox5-8-1": True,
                "5-23": d["number"],
                "5-24": mdy(d["effective_date"]),
                "5-25": d["state"],
            }
        )
    else:
        put("CheckBox5-8-2", True)

    # ---- Section 2C: accepting new patients (optional)
    yes_no("CheckBox5-11", "CheckBox5-12", p.get("accepting_new_patients"))

    # ---- Section 2D: correspondence address
    corr = p["correspondence_address"]
    _address(e, corr["address"], line1="6-3", line2="6-4", city="6-5", state="6-6", zip_="6-7")
    _contact(e, corr.get("contact"), phone="6-8", fax="6-9", email="6-10")
    put("6-2", s(corr.get("attention")))

    # ---- Section 2E: medical record correspondence address
    mra = p.get("medical_record_address")
    if mra is None:
        put("CheckBox6-2", True)  # same as correspondence address; skip the section
    else:
        put("6-12", s(mra.get("attention")))
        _address(
            e, mra["address"], line1="6-13", line2="6-14", city="6-15", state="6-16", zip_="6-17"
        )
        _contact(e, mra.get("contact"), phone="6-18", fax="6-19", email="6-20")

    # ---- Section 2F: residents only. No synthetic profile is a resident.

    # ---- Section 2G / 2H: specialty
    ptype = p["practitioner_type"]
    if ptype["kind"] == "physician":
        specs = ptype["physician_specialties"]
        wanted = {_norm(specs["primary"]): "P"} | {
            _norm(x): "S" for x in specs.get("secondary", [])
        }
        found = set()
        for f in form.fields:
            if (
                f.section_path == "2/G"
                and f.type == "text"
                and f.name.startswith(_SPECIALTY_PREFIX)
            ):
                # The tooltip's last sentence is the specialty name; the printed
                # label sometimes wraps onto two lines, so it is less reliable here.
                key = _norm(f.tooltip.split(". ")[-1])
                if key in wanted:
                    put(f.name, wanted[key])
                    found.add(key)
        missing = set(wanted) - found
        if missing:
            raise ValueError(f"specialties not on the 2G grid: {sorted(missing)}")
        yes_no("CheckBox7-7", "CheckBox7-8", ptype.get("provides_acupuncture"))
    else:
        put(_NPP_BOX[ptype["non_physician_type"]], True)
        yes_no("CheckBox8-1", "CheckBox8-2", ptype.get("provides_acupuncture"))
    # 2I (psychologists), 2J (PT/OT) and 2K (CNS/NP and SNFs): no profile data, blank.
    # CHECK: the sparse profile is a Nurse Practitioner; 2K's SNF question is left blank.

    # ---- Section 3: final adverse legal actions (the practitioner)
    _adverse(e, cont, p["adverse_history"], "CheckBox10-1", "CheckBox10-2", "3/C#table1")

    # ---- Section 4: opening question
    put(_ARRANGEMENT_BOX[practice["arrangement"]], True)

    if private:
        # 4A: business information
        structure = practice.get("business_structure")
        if structure:
            put(_STRUCTURE_BOX[structure], True)
        if structure in ("proprietary", "non_profit", "disregarded_entity"):
            put("11-1", s(practice.get("legal_business_name")))
            put("11-2", s(practice.get("tin")))
            put("11-3", s(practice.get("medicare_ptan")))
            put("11-4", s(practice.get("npi_type2")))
        if structure == "sole_proprietor_ein":
            put("12-1", s(practice.get("tin")))
        if practice.get("adverse_history"):
            _adverse(
                e, cont, practice["adverse_history"], "CheckBox11-7", "CheckBox11-8", "4/A#table1"
            )

        # 4B: practice locations, one per copy of the section
        locs = p["practice_locations"]
        e.update(_location_fields(locs[0]))
        if len(locs) > 1:
            copies["4/B"] = [_location_fields(loc) for loc in locs[1:]]

        # 4C: remittance notices / special payments
        spa = p.get("special_payments_address")
        if spa:
            if spa.get("same_as") == "correspondence":
                put("CheckBox13-9", True)
            elif spa.get("same_as") == "practice_location":
                put("CheckBox13-11", True)
            elif spa.get("address"):
                _address(
                    e,
                    spa["address"],
                    line1="13-3",
                    line2="13-4",
                    city="13-5",
                    state="13-6",
                    zip_="13-7",
                )

        # 4D: where medical records are stored
        mrs = p.get("medical_records_storage")
        if mrs:
            if mrs["at_practice_location"]:
                put("CheckBox72", True)
            else:
                phys = mrs.get("physical")
                yes_no("CheckBox14-4", "CheckBox14-5", phys is not None)
                if phys:
                    put("14-2", phys["facility_name"])
                    _address(
                        e,
                        phys["address"],
                        line1="14-3",
                        line2="14-4",
                        city="14-5",
                        state="14-6",
                        zip_="14-7",
                    )
                site = mrs.get("electronic_site")
                yes_no("CheckBox14-6", "CheckBox14-7", bool(site))
                put("14-8", s(site))

        # 4E: rendering services in patients' homes (12 rows, then a continuation list)
        rows = [_HOME_ROW_1, *_HOME_ROWS]
        areas = p.get("home_service_areas") or []
        for area, row in zip(areas, rows, strict=False):
            for fname, key in zip(row, ("city", "county", "state", "zip"), strict=True):
                put(fname, s(area.get(key)))
        if len(areas) > len(rows):
            cont["4/E#table1"] = [
                dict(
                    zip(
                        _HOME_ROLES,
                        (s(a.get("city")), s(a.get("county")), a["state"], s(a.get("zip"))),
                        strict=True,
                    )
                )
                for a in areas[len(rows) :]
            ]

    # ---- Section 4F: reassignment of benefits (organizations)
    reassignments = p.get("reassignments") or []
    if reassignments:
        e.update(_reassignment_fields(reassignments[0]))
        if len(reassignments) > 1:
            copies["4/F"] = [_reassignment_fields(r) for r in reassignments[1:]]

    # ---- Section 6: managing employees
    if p.get("self_managed"):
        put("CheckBox18-1", True)  # "I am the managing employee"; skip to section 8
    employees = p.get("managing_employees") or []
    if employees:
        first, rest = employees[0], employees[1:]
        e.update(_employee_fields(first))
        _adverse(e, cont, first["adverse_history"], "CheckBox18-7", "CheckBox18-8", "6/B#table1")
        if rest:
            copies["6"] = [_employee_fields(m) for m in rest]
            notes.append("CHECK: adverse actions of extra managing employees are not in the copies")

    # ---- Section 8: billing agency
    agency = p.get("billing_agency")
    if agency is None:
        put("CheckBox19-1", True)  # section does not apply
    else:
        put("19-2", agency["legal_name"])
        put("19-4", s(agency.get("tin")))
        put("19-5", s(agency.get("dba_name")))
        _address(
            e,
            agency["address"],
            line1="19-6",
            line2="19-7",
            city="19-8",
            state="19-9",
            zip_="19-10",
        )
        _contact(e, agency.get("contact"), phone="19-11", fax="19-12", email="19-13")

    # ---- Section 12: supporting documents
    # CHECK: only the adverse-action documentation box is derived; the other
    # boxes depend on paperwork the profile doesn't describe.
    histories = [p["adverse_history"], practice.get("adverse_history") or {}]
    histories += [m["adverse_history"] for m in employees]
    put("CheckBox20-2", any(h.get("has_any") for h in histories))

    # ---- Section 13: contact person
    cp = p.get("contact_person")
    if cp:
        if cp["use_practitioner"]:
            put("CheckBox21-1", True)
        else:
            n = cp["name"]
            put("21-2", n["first"])
            put("21-3", mi(n))
            put("21-4", n["last"])
            put("21-5", s(n.get("suffix")))
            # 21-6 and 21-7 are lines 1 and 2 (both tooltips say "Line 1").
            _address(
                e,
                cp["address"],
                line1="21-6",
                line2="21-7",
                city="21-8",
                state="21-9",
                zip_="21-10",
            )
            _contact(e, cp.get("contact"), phone="21-11", fax="21-12", email="21-13")
            put("21-14", s(cp.get("relationship")))

    # ---- Section 15B: practitioner's printed name (signature and date left for the person)
    put("24-1", name["first"])
    put("24-2", mi(name))
    put("24-3", name["last"])
    put("24-5", s(name.get("suffix")))

    return Golden(
        form=FORM,
        profile_id=p["profile_id"],
        form_fingerprint=form.fingerprint,
        fields=e,
        copies=copies,
        continuation=cont,
        key_version=KEY_VERSION,
        notes=notes,
    )


# --------------------------------------------------------------------------- blocks


def _address(e, a: dict, *, line1, line2, city, state, zip_) -> None:
    e[line1] = a["line1"]
    e[line2] = s(a.get("line2"))
    e[city] = a["city"]
    e[state] = a["state"]
    e[zip_] = a["zip"]


def _contact(e, c: dict | None, *, phone, fax, email) -> None:
    c = c or {}
    e[phone] = s(c.get("phone"))
    e[fax] = s(c.get("fax"))
    e[email] = s(c.get("email"))


def _adverse(e, cont, history: dict, yes: str, no: str, group: str) -> None:
    e[yes if history["has_any"] else no] = True
    rows = _ADVERSE_ROWS[group]
    items = history["items"]
    for item, (fa, fd, ft) in zip(items, rows, strict=False):
        e[fa], e[fd], e[ft] = item["action"], mdy(item["date"]), item["taken_by"]
    if len(items) > len(rows):
        cont[group] = [
            dict(zip(_ADVERSE_ROLES, (i["action"], mdy(i["date"]), i["taken_by"]), strict=True))
            for i in items[len(rows) :]
        ]


def _location_fields(loc: dict) -> dict[str, Expected]:
    out: dict[str, Expected] = {"12-3": loc["name"]}
    _address(
        out, loc["address"], line1="12-4", line2="12-5", city="12-6", state="12-7", zip_="12-8"
    )
    _contact(out, loc.get("contact"), phone="12-9", fax="12-10", email="12-11")
    out["12-12"] = s(loc.get("medicare_ptan"))
    out["12-13"] = mdy(loc.get("first_medicare_patient_date"))
    out["CheckBox13-12"] = loc.get("is_primary") is True
    out["CheckBox13-13"] = loc.get("is_primary") is False
    for box in _FACILITY_BOX.values():
        out[box] = False
    out[_FACILITY_BOX[loc["facility_type"]]] = True
    out["13-1"] = s(loc.get("facility_type_other")) if loc["facility_type"] == "other" else ""
    return out


def _reassignment_fields(r: dict) -> dict[str, Expected]:
    out: dict[str, Expected] = {
        "16-10": mdy(r["effective_date"]),
        "16-11": r["legal_business_name"],
        "16-12": r["tin"],
        "16-13": s(r.get("medicare_ptan")),
        "16-14": s(r.get("npi")),
    }
    # 4F a/b: the group's primary and secondary practice locations (page 18).
    slots = [
        ("17-3", "17-4", "17-5", "17-6", "17-7", "17-8", "17-9", "17-10"),
        ("17-12", "17-13", "17-14", "17-15", "17-16", "17-17", "17-18", "17-19"),
    ]
    for loc, (nm, l1, l2, city, st, z, ptan, npi) in zip(
        r.get("practice_locations") or [], slots, strict=False
    ):
        out[nm] = loc["name"]
        _address(out, loc["address"], line1=l1, line2=l2, city=city, state=st, zip_=z)
        out[ptan] = s(loc.get("medicare_ptan"))
        out[npi] = s(loc.get("npi"))
    return out


def _employee_fields(m: dict) -> dict[str, Expected]:
    n = m["name"]
    out: dict[str, Expected] = {
        "18-3": n["first"],
        "18-4": mi(n),
        "18-5": n["last"],
        "18-6": s(n.get("suffix")),
        "18-7": s(m.get("ssn")),
        "18-8": mdy(m.get("date_of_birth")),
        "18-9": s(m.get("medicare_id")),
        "18-10": s(m.get("npi")),
        "CheckBox18-2": m["relationship"] == "contracted",
        "CheckBox18-3": m["relationship"] == "w2",
    }
    _contact(out, m.get("contact"), phone="18-11", fax="18-12", email="18-13")
    return out


def _norm(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())
