# Task 03 - Implement booking state (Swynex App Development Internship)

All data is **synthetic** (fictional practice case). No credentials, real customers or production systems were used.

## What this does
`booking_state.py` is the working state logic for the field service booking app:
1. **Persists booking state** - every change is saved to a JSON file (`output/bookings_state.json`) with an atomic write, so state survives a restart. A change history is kept too.
2. **Rejects occupied slots** - a technician's slot cannot be given to a second booking while another booking holds it.

It follows the Task 01 flow diagram and the Task 02 screen rules.

## Rules
| Action | From -> To | Extra checks |
|---|---|---|
| `confirm` | open -> pending | technician and slot present; technician+slot **not occupied** by another booking |
| `complete` | pending -> closed | - |
| `cancel` | open or pending -> cancelled | frees the slot |
| `create` | new -> open | all fields present; slot must be HH:MM; technician+slot **not occupied** |

- **Occupied** = another booking with the same technician and slot has status `pending`. Only `pending` holds a slot (open = not confirmed yet; closed = finished; cancelled = released).
- `closed` and `cancelled` are final. Rejected requests change nothing, in memory or in the file.
- `cancelled` is the proposed state from Task 01; it is not in the input data.

## Folder layout (original -> output workflow)
| Path | Purpose |
|---|---|
| `input/` | Original files from Swynex (practice-data.csv, data-dictionary.csv, mock-input.json), untouched |
| `output/working-copy.csv` | Separate working copy of the input (no values changed) |
| `booking_state.py` | **Working state logic** (Python 3, standard library only) |
| `output/bookings_state.json` | Saved state after the CLI demo (25 bookings: open 2, pending 11, closed 11, cancelled 1) |
| `output/validation-template.csv` | Completed validation log (T01-T08) |
| `tests/run_tests.py` | Automated tests; they use a temporary folder and do not touch `output/` |
| `test_inputs/` | Synthetic CSV files for the empty, missing-value and invalid-status tests |
| `evidence/` | Test logs and `demo_cli.txt` (command-line demo) |

## How to run
```
python booking_state.py init input/practice-data.csv      # create the state file
python booking_state.py list --status open
python booking_state.py confirm BOOKING-0022               # OK
python booking_state.py confirm BOOKING-0006               # REJECTED, slot occupied by BOOKING-0002
python booking_state.py cancel BOOKING-0013
python booking_state.py create BOOKING-0025 Repair 10:30 Tech-C
python booking_state.py conflicts                          # existing double bookings in the data
python tests/run_tests.py                                  # run all tests
```
`init` overwrites `output/bookings_state.json`, so run it again to reset the demo.

## Validation summary
T01-T03 are the required cases (normal, empty/missing, constraint violation); T04-T08 are extra.

| ID | Case | Result |
|---|---|---|
| T01 | Normal input and state changes | PASS |
| T02 | Empty and missing input | PASS |
| T03 | Occupied slot rejected | PASS |
| T04 | Persistence after restart | PASS |
| T05 | Slot released after cancel/complete | PASS |
| T06 | Invalid transitions and invalid input | PASS |
| T07 | Corrupted state file not overwritten | PASS |
| T08 | Existing double bookings reported | PASS |

Expected vs observed values and evidence files are in `output/validation-template.csv`.

## Findings, assumptions and limitations
- **The practice data already has a double booking:** six `pending` bookings share Tech-B at 09:00 (BOOKING-0001, 0005, 0007, 0010, 0021, 0024). They are reported (`conflicts` command) and left unchanged, because the brief says not to silently replace values. New confirmations for that slot are rejected.
- Real example from the data: BOOKING-0006 (open, Tech-A 14:00) cannot be confirmed because BOOKING-0002 holds that slot.
- "Slot" is only a time (HH:MM) with no date, so two bookings with the same technician and time are treated as clashing.
- Meanings of the statuses are assumptions carried over from Task 01.
- Storage is a single JSON file, which is enough for this practice case. It is not safe for several programs writing at the same time, and it is not a real database.
- A request that creates, confirms or cancels is checked only against the saved state; there is no user login or permission check.
