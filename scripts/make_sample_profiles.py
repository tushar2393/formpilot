"""Write the five synthetic provider profiles in ./profiles.

Every identifier is fake by construction:
  SSNs start with 9 (never issued by SSA), NPIs and TINs start with 99,
  PTANs start with "SYN", phones are 555-01xx, e-mail is @example.com/.org,
  and names are obvious placeholders.

Each profile exercises a different edge case of CMS-855I:
  simple            one of everything, sole proprietor paid under SSN
  many-locations    five practice locations: form has one 4B slot, so four copies
  multi-state       four licenses (one 2B slot) and reassignment of all benefits
  adverse-action    "yes" to final adverse actions, more than the three table rows,
                    plus a managing employee with their own adverse action
  sparse            nurse practitioner, revalidating, most optional data missing
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "profiles"


def addr(line1, city, state, zip_, line2=None):
    a = {"line1": line1, "city": city, "state": state, "zip": zip_}
    if line2:
        a["line2"] = line2
    return a


def contact(n, fax=True, email=None):
    c = {"phone": f"555-010-{n:04d}"}
    if fax:
        c["fax"] = f"555-011-{n:04d}"
    if email:
        c["email"] = email
    return c


NO_ADVERSE = {"has_any": False, "items": []}


def simple():
    return {
        "synthetic": True,
        "profile_id": "simple",
        "description": "One license, one practice location, no adverse actions. Sole proprietor paid under SSN.",
        "application": {"reason": "new_enrollee"},
        "identity": {
            "name": {"first": "Avery", "middle": "Quinn", "last": "Placeholder", "suffix": "M.D."},
            "other_names": [],
            "ssn": "900-11-0001",
            "date_of_birth": "1980-04-12",
            "npi": "9900000011",
            "professional_school": "Example State University School of Medicine",
            "graduation_year": 2006,
        },
        "practitioner_type": {
            "kind": "physician",
            "physician_specialties": {"primary": "Family Medicine", "secondary": []},
            "provides_acupuncture": False,
        },
        "licenses": [
            {
                "number": "SYN-MD-10001",
                "state": "OR",
                "effective_date": "2010-07-01",
                "compact": False,
            }
        ],
        "certifications": [],
        "dea_registrations": [
            {"number": "SY1000001", "state": "OR", "effective_date": "2011-01-15"}
        ],
        "accepting_new_patients": True,
        "correspondence_address": {
            "address": addr("100 Example Way", "Sampleville", "OR", "97000-0001", "Suite 1"),
            "contact": contact(1, email="avery.placeholder@example.com"),
        },
        "medical_record_address": None,
        "practice": {
            "arrangement": "private_only",
            "business_structure": "sole_proprietor_ssn",
            "adverse_history": NO_ADVERSE,
        },
        "practice_locations": [
            {
                "name": "Placeholder Family Practice",
                "address": addr("100 Example Way", "Sampleville", "OR", "97000-0001", "Suite 1"),
                "contact": contact(1, email="office@placeholder-family.example.com"),
                "first_medicare_patient_date": "2027-02-01",
                "is_primary": True,
                "facility_type": "private_office",
            }
        ],
        "special_payments_address": {"same_as": "correspondence"},
        "medical_records_storage": {"at_practice_location": True},
        "home_service_areas": [],
        "reassignments": [],
        "adverse_history": NO_ADVERSE,
        "managing_employees": [],
        "self_managed": True,
        "billing_agency": None,
        "contact_person": {"use_practitioner": True},
    }


def many_locations():
    p = simple()
    cities = ["Testburg", "Mockton", "Fakeport", "Demoville", "Stubford"]
    p.update(
        profile_id="many-locations",
        description="Five practice locations. CMS-855I has one 4B slot, so four go on copies of section 4B.",
    )
    p["identity"] = {
        "name": {"first": "Morgan", "middle": "Rae", "last": "Testcase", "suffix": "D.O."},
        "other_names": [{"name": {"first": "Morgan", "last": "Exampleton"}, "type": "former"}],
        "ssn": "900-22-0002",
        "date_of_birth": "1975-11-30",
        "medicare_ptan": "SYN220002",
        "npi": "9900000022",
        "professional_school": "Sample College of Osteopathic Medicine",
        "graduation_year": 2001,
    }
    p["practitioner_type"]["physician_specialties"] = {
        "primary": "Internal Medicine",
        "secondary": ["Geriatric Medicine", "Hospitalist"],
    }
    p["licenses"] = [
        {"number": "SYN-DO-20002", "state": "WA", "effective_date": "2002-09-01", "compact": True}
    ]
    p["dea_registrations"] = []
    p["correspondence_address"] = {
        "attention": "Credentialing Desk",
        "address": addr("200 Mock Street", "Testburg", "WA", "98000-0002"),
        "contact": contact(2, email="credentialing@testcase-health.example.org"),
    }
    p["practice"] = {
        "arrangement": "private_only",
        "business_structure": "proprietary",
        "legal_business_name": "Testcase Health Partners LLC",
        "tin": "99-0000222",
        "medicare_ptan": "SYN22G001",
        "npi_type2": "9900000220",
        "adverse_history": NO_ADVERSE,
    }
    p["practice_locations"] = [
        {
            "name": f"Testcase Health {city}",
            "address": addr(f"{200 + i} Mock Street", city, "WA", f"9800{i}-020{i}"),
            "contact": contact(20 + i),
            "medicare_ptan": f"SYN22L00{i + 1}",
            "first_medicare_patient_date": f"2027-0{i + 1}-15",
            "is_primary": i == 0,
            "facility_type": [
                "private_office",
                "hospital",
                "skilled_nursing_facility",
                "private_office",
                "other",
            ][i],
            **({"facility_type_other": "Mobile clinic van"} if i == 4 else {}),
        }
        for i, city in enumerate(cities)
    ]
    p["special_payments_address"] = {"same_as": "practice_location"}
    p["medical_records_storage"] = {
        "at_practice_location": False,
        "physical": {
            "facility_name": "Sample Records Vault",
            "address": addr("9 Archive Lane", "Mockton", "WA", "98001-0909"),
        },
        "electronic_site": "records.testcase-health.example.org",
    }
    p["managing_employees"] = [
        {
            "name": {"first": "Riley", "middle": "J", "last": "Managerton"},
            "ssn": "900-22-1002",
            "date_of_birth": "1970-02-02",
            "contact": contact(29, fax=False, email="riley.managerton@example.org"),
            "relationship": "w2",
            "adverse_history": NO_ADVERSE,
        }
    ]
    p["self_managed"] = False
    p["contact_person"] = {
        "use_practitioner": False,
        "name": {"first": "Casey", "last": "Contactly"},
        "address": addr("200 Mock Street", "Testburg", "WA", "98000-0002"),
        "contact": contact(28, email="casey.contactly@example.org"),
        "relationship": "Office manager",
    }
    return p


def multi_state():
    p = simple()
    p.update(
        profile_id="multi-state",
        description="Four licenses in four states (one 2B slot) and reassigns all benefits to a group, "
        "with two practice locations in 4F.",
    )
    p["identity"] = {
        "name": {"first": "Jordan", "last": "Samplesmith", "suffix": "M.D."},
        "other_names": [{"name": {"first": "J.", "last": "Samplesmith"}, "type": "professional"}],
        "ssn": "900-33-0003",
        "date_of_birth": "1985-06-21",
        "npi": "9900000033",
        "professional_school": "University of Example Medical School",
        "graduation_year": 2011,
    }
    p["practitioner_type"]["physician_specialties"] = {
        "primary": "Diagnostic Radiology",
        "secondary": ["Interventional Radiology"],
    }
    p["licenses"] = [
        {
            "number": f"SYN-{st}-3000{i + 1}",
            "state": st,
            "effective_date": f"201{i + 2}-03-01",
            "compact": i > 0,
        }
        for i, st in enumerate(["NV", "AZ", "UT", "CO"])
    ]
    p["certifications"] = [
        {
            "number": "SYN-ABR-3333",
            "certifying_entity": "Example Board of Radiology",
            "state": "NV",
            "effective_date": "2016-06-30",
        }
    ]
    p["dea_registrations"] = []
    p["accepting_new_patients"] = None
    p["correspondence_address"] = {
        "address": addr("300 Dummy Road", "Placeholder City", "NV", "89000-0003"),
        "contact": contact(3, email="jordan.samplesmith@example.com"),
    }
    p["practice"] = {"arrangement": "reassign_all", "adverse_history": NO_ADVERSE}
    group_locs = [
        {
            "name": "Example Imaging Group - Main",
            "address": addr("1 Scan Plaza", "Placeholder City", "NV", "89000-0301"),
            "medicare_ptan": "SYN33G001",
            "npi": "9900000331",
        },
        {
            "name": "Example Imaging Group - North",
            "address": addr("77 Pixel Ave", "Sampletown", "NV", "89001-0302"),
            "medicare_ptan": "SYN33G002",
            "npi": "9900000332",
        },
    ]
    p["practice_locations"] = [
        {
            "name": loc["name"],
            "address": loc["address"],
            "is_primary": i == 0,
            "facility_type": "private_office",
        }
        for i, loc in enumerate(group_locs)
    ]
    p["special_payments_address"] = None
    p["medical_records_storage"] = None
    p["reassignments"] = [
        {
            "legal_business_name": "Example Imaging Group PC",
            "tin": "99-0000333",
            "medicare_ptan": "SYN33G000",
            "npi": "9900000330",
            "effective_date": "2027-01-01",
            "practice_locations": group_locs,
        }
    ]
    p["self_managed"] = False
    return p


def adverse_action():
    p = simple()
    p.update(
        profile_id="adverse-action",
        description="Answers yes to final adverse actions with four items (three table rows, one overflow). "
        "Private practice that also reassigns benefits. Managing employee with an adverse action.",
    )
    p["identity"] = {
        "name": {"first": "Taylor", "middle": "Blake", "last": "Fictional", "suffix": "M.D."},
        "other_names": [
            {
                "name": {"first": "Taylor", "last": "Notreal"},
                "type": "other",
                "other_description": "Name on early license",
            }
        ],
        "ssn": "900-44-0004",
        "date_of_birth": "1968-09-09",
        "medicare_ptan": "SYN440004",
        "npi": "9900000044",
        "professional_school": "Example Institute of Medicine",
        "graduation_year": 1994,
    }
    p["practitioner_type"]["physician_specialties"] = {
        "primary": "Cardiovascular Disease (Cardiology)",
        "secondary": ["Internal Medicine", "Sleep Medicine"],
    }
    p["licenses"] = [
        {"number": "SYN-MD-40004", "state": "TX", "effective_date": "1996-08-01", "compact": False}
    ]
    p["dea_registrations"] = [
        {"number": "SY4000004", "state": "TX", "effective_date": "1997-01-01"}
    ]
    p["accepting_new_patients"] = False
    p["correspondence_address"] = {
        "address": addr("400 Imaginary Blvd", "Mocksburg", "TX", "75000-0004"),
        "contact": contact(4, email="t.fictional@example.com"),
    }
    p["medical_record_address"] = {
        "attention": "Records Custodian",
        "address": addr("401 Imaginary Blvd", "Mocksburg", "TX", "75000-0401"),
        "contact": contact(41),
    }
    p["practice"] = {
        "arrangement": "private_and_reassign",
        "business_structure": "sole_proprietor_ein",
        "tin": "99-0000444",
        "adverse_history": {
            "has_any": True,
            "items": [
                {
                    "action": "Synthetic example: civil monetary penalty (business)",
                    "date": "2019-05-05",
                    "taken_by": "Example State Medical Board",
                }
            ],
        },
    }
    p["practice_locations"] = [
        {
            "name": "Fictional Heart Clinic",
            "address": addr("400 Imaginary Blvd", "Mocksburg", "TX", "75000-0004", "Floor 2"),
            "contact": contact(4),
            "medicare_ptan": "SYN44L001",
            "first_medicare_patient_date": "2027-03-01",
            "is_primary": True,
            "facility_type": "private_office",
        }
    ]
    p["home_service_areas"] = [
        {"city": "Mocksburg", "county": "Example County", "state": "TX", "zip": "75000"},
        {"city": "Fakeville", "county": "Example County", "state": "TX", "zip": "75001"},
    ]
    p["reassignments"] = [
        {
            "legal_business_name": "Mocksburg Cardiology Associates PA",
            "tin": "99-0000445",
            "npi": "9900000445",
            "effective_date": "2027-03-01",
            "practice_locations": [],
        }
    ]
    p["adverse_history"] = {
        "has_any": True,
        "items": [
            {
                "action": "Synthetic example: license probation",
                "date": "2012-01-10",
                "taken_by": "Example State Medical Board",
            },
            {
                "action": "Synthetic example: probation lifted",
                "date": "2014-01-10",
                "taken_by": "Example State Medical Board",
            },
            {
                "action": "Synthetic example: payer exclusion",
                "date": "2016-07-04",
                "taken_by": "Example Federal Agency",
            },
            {
                "action": "Synthetic example: reinstatement",
                "date": "2018-07-04",
                "taken_by": "Example Federal Agency",
            },
        ],
    }
    p["managing_employees"] = [
        {
            "name": {"first": "Drew", "middle": "K", "last": "Supervisorly"},
            "ssn": "900-44-1004",
            "date_of_birth": "1972-12-12",
            "contact": contact(49),
            "relationship": "contracted",
            "adverse_history": {
                "has_any": True,
                "items": [
                    {
                        "action": "Synthetic example: billing suspension",
                        "date": "2015-03-03",
                        "taken_by": "Example Medicare Contractor",
                    }
                ],
            },
        }
    ]
    p["self_managed"] = False
    p["billing_agency"] = {
        "legal_name": "Sample Billing Services Inc",
        "tin": "99-0000446",
        "dba_name": "SampleBill",
        "address": addr("12 Invoice Court", "Mocksburg", "TX", "75002-0012"),
        "contact": contact(46, email="support@samplebill.example.com"),
    }
    return p


def sparse():
    return {
        "synthetic": True,
        "profile_id": "sparse",
        "description": "Nurse practitioner revalidating. No middle name, suffix, fax, e-mail, DEA, "
        "certification, PTAN or contact person. Tests that missing optional data leaves fields blank.",
        "application": {"reason": "revalidation"},
        "identity": {
            "name": {"first": "Sam", "last": "Sparsefield"},
            "other_names": [],
            "ssn": "900-55-0005",
            "date_of_birth": "1990-01-01",
            "npi": "9900000055",
        },
        "practitioner_type": {"kind": "non_physician", "non_physician_type": "Nurse Practitioner"},
        "licenses": [{"number": "SYN-NP-50005", "state": "VT", "effective_date": "2018-05-05"}],
        "correspondence_address": {"address": addr("5 Blank Lane", "Emptyville", "VT", "05000")},
        "medical_record_address": None,
        "practice": {"arrangement": "private_only", "business_structure": "sole_proprietor_ssn"},
        "practice_locations": [
            {
                "name": "Sparsefield NP Care",
                "address": addr("5 Blank Lane", "Emptyville", "VT", "05000"),
                "facility_type": "private_office",
                "is_primary": True,
            }
        ],
        "adverse_history": NO_ADVERSE,
        "managing_employees": [],
        "self_managed": True,
    }


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for make in (simple, many_locations, multi_state, adverse_action, sparse):
        p = make()
        (OUT / f"{p['profile_id']}.json").write_text(json.dumps(p, indent=2) + "\n")
        print(f"Wrote profiles/{p['profile_id']}.json")


if __name__ == "__main__":
    main()
