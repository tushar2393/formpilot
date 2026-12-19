# FormPilot eval (mapping mode)

**Overall: 73/93 fields = 78.5%**

| form | profile | accuracy | fields | pages added | fill ms |
|---|---|---|---|---|---|
| edge-case | adverse-action | 84.0% | 21/25 | +1 | 16 |
| edge-case | many-locations | 76.5% | 13/17 | +0 | 8 |
| edge-case | multi-state | 78.3% | 18/23 | +2 | 28 |
| edge-case | simple | 75.0% | 12/16 | +0 | 7 |
| edge-case | sparse | 75.0% | 9/12 | +0 | 7 |

## By field type

| Field type | correct | scored | accuracy |
|---|---|---|---|
| checkbox | 5 | 8 | 62.5% |
| combobox | 2 | 2 | 100.0% |
| radio | 0 | 5 | 0.0% |
| text | 66 | 78 | 84.6% |

## By section

| Section | correct | scored | accuracy |
|---|---|---|---|
| 1 | 44 | 57 | 77.2% |
| 2 | 16 | 23 | 69.6% |
| 3 | 13 | 13 | 100.0% |

## By repeat group

| Repeat group | correct | scored | accuracy |
|---|---|---|---|
| repeat group | 24 | 31 | 77.4% |
| single | 49 | 62 | 79.0% |

## Compiler

- openrouter/nvidia/nemotron-3-ultra-550b-a55b:free: 1 calls, 7,506 in / 4,731 out tokens, 74.4s, est. cost $0.00
