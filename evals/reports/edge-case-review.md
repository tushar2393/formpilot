# Review: FormPilot Edge-Case Test Form (synthetic, not a real form)

Status: DRAFT (not usable for filling until approved)
Fingerprint: matches this PDF
Compiled: 2026-12-19T08:36:47Z by openrouter/nvidia/nemotron-3-ultra-550b-a55b:free (1 call(s), 7,506 in / 4,731 out tokens)

## Summary
- Field bindings: 14; repeat groups: 2 (5 role bindings)
- Confidence: high 16, medium 2, low 1
- Unmapped fields: 1
- Recorded issues: 0 error(s), 4 warning(s)

## Low-confidence bindings (1): check these first
- billing_same (Billing address same as practice address): special_payments_address.same_as -> checkbox_equals {'equals': 'practice_location'}  [Single checkbox; profile value is string 'practice_location' or 'correspondence']

## Repeat groups (2)
- 2#table1: rows come from licenses[i]; 3 role(s) bound, unmapped roles: none
- 3#table1: rows come from adverse_history.items[i]; 2 role(s) bound, unmapped roles: none

## Unmapped fields (1)
- 1 x no matching profile path for enrollment type (Individual/Group)
  - enrollment_type (Enrollment Type): no matching profile path for enrollment type (Individual/Group)

## Issues recorded at compile time (4)
- WARNING field:practice_state: multi-state: 'NV' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_state: simple: 'OR' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_state: sparse: 'VT' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_name: many-locations: truncated 28 characters to 20

## Re-validation against the PDF: 0 error(s), 4 warning(s)
- WARNING field:practice_state: multi-state: 'NV' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_state: simple: 'OR' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_state: sparse: 'VT' is not an option (['CA', 'NY', 'TX', 'WA'])
- WARNING field:practice_name: many-locations: truncated 28 characters to 20

## Next step
If this looks right: formpilot approve MAPPING.json --pdf FORM.pdf --by YOU [--force to accept warnings]
