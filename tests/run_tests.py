"""Tests for booking_state.py. Usage (from the task03 folder): python tests/run_tests.py
Each test writes a log to evidence/ with expected vs observed values."""
import json, os, pathlib, sys, tempfile
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from booking_state import *            # noqa

EV = ROOT / "evidence"; EV.mkdir(exist_ok=True)
CSV = str(ROOT / "input/practice-data.csv")
TI = ROOT / "test_inputs"
results = {}

def expect_error(fn, exc):
    try:
        fn()
    except exc as e:
        return f"{type(e).__name__}: {e}"
    except Exception as e:
        return f"WRONG ERROR {type(e).__name__}: {e}"
    return "no error raised"

def chk(log, label, got, want):
    ok = got == want
    log.append(f"{'OK  ' if ok else 'FAIL'} {label}\n       expected: {want!r}\n       observed: {got!r}")
    return ok

def finish(name, log, ok):
    log.append("RESULT: " + ("PASS" if ok else "FAIL"))
    (EV / f"{name}.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    results[name] = ok
    print("\n".join(log) + "\n")

def fresh(tmp):
    return BookingStore.init_from_csv(CSV, os.path.join(tmp, "state.json"))

with tempfile.TemporaryDirectory() as tmp:
    # T01 normal input
    log, ok = ["T01 normal input: input/practice-data.csv"], True
    st = fresh(tmp)
    ok &= chk(log, "records loaded", len(st.bookings), 24)
    ok &= chk(log, "status counts", st.counts(), {"open": 3, "pending": 10, "closed": 11, "cancelled": 0})
    ok &= chk(log, "confirm BOOKING-0022 (Tech-A 10:30 is free) -> status", st.confirm("BOOKING-0022")["status"], "pending")
    ok &= chk(log, "complete BOOKING-0022 -> status", st.complete("BOOKING-0022")["status"], "closed")
    ok &= chk(log, "cancel BOOKING-0013 (open) -> status", st.cancel("BOOKING-0013")["status"], "cancelled")
    ok &= chk(log, "values copied exactly (BOOKING-0001)", st.get("BOOKING-0001"),
              {"booking_id": "BOOKING-0001", "service": "Installation", "slot": "09:00", "status": "pending", "technician": "Tech-B"})
    finish("t01_normal", log, ok)

    # T02 empty / missing input
    log, ok = ["T02 empty and missing input"], True
    ok &= chk(log, "header-only CSV rejected", expect_error(lambda: BookingStore.init_from_csv(str(TI / "t02_header_only.csv"), os.path.join(tmp, "a.json")), InputError),
              "InputError: input has no records (empty file)")
    ok &= chk(log, "missing CSV file rejected", expect_error(lambda: BookingStore.init_from_csv(str(TI / "nope.csv"), os.path.join(tmp, "b.json")), InputError).split(":")[0], "InputError")
    ok &= chk(log, "no state file created by failed init", os.path.exists(os.path.join(tmp, "a.json")), False)
    ok &= chk(log, "load before init rejected", expect_error(lambda: BookingStore.load(os.path.join(tmp, "none.json")), StateFileError).split(":")[0], "StateFileError")
    st2 = BookingStore.init_from_csv(str(TI / "t02_missing_technician.csv"), os.path.join(tmp, "c.json"))
    ok &= chk(log, "missing technician kept as empty (not filled in)", st2.get("BOOKING-9001")["technician"], "")
    ok &= chk(log, "confirm with missing technician rejected", expect_error(lambda: st2.confirm("BOOKING-9001"), MissingValueError),
              "MissingValueError: cannot confirm BOOKING-9001: technician is missing")
    ok &= chk(log, "status unchanged after rejection", st2.get("BOOKING-9001")["status"], "open")
    finish("t02_empty_missing", log, ok)

    # T03 constraint violation: occupied slot
    log, ok = ["T03 constraint violation: occupied slot"], True
    st = fresh(tmp)
    before = json.dumps(st.bookings, sort_keys=True)
    ok &= chk(log, "confirm BOOKING-0006 (Tech-A 14:00, held by BOOKING-0002) rejected",
              expect_error(lambda: st.confirm("BOOKING-0006"), SlotOccupiedError),
              "SlotOccupiedError: cannot confirm BOOKING-0006: Tech-A at 14:00 is already occupied by BOOKING-0002")
    ok &= chk(log, "create BOOKING-9100 at occupied Tech-A 14:00 rejected",
              expect_error(lambda: st.create("BOOKING-9100", "Repair", "14:00", "Tech-A"), SlotOccupiedError),
              "SlotOccupiedError: Tech-A at 14:00 is already occupied by BOOKING-0002")
    ok &= chk(log, "data unchanged after both rejections", json.dumps(st.bookings, sort_keys=True) == before, True)
    ok &= chk(log, "state file also unchanged (reload)", json.dumps(BookingStore.load(st.path).bookings, sort_keys=True) == before, True)
    finish("t03_occupied_slot", log, ok)

    # T04 persistence after restart
    log, ok = ["T04 persistence after restart"], True
    st = fresh(tmp)
    st.confirm("BOOKING-0022"); st.cancel("BOOKING-0013")
    again = BookingStore.load(st.path)          # new object = "restart"
    ok &= chk(log, "BOOKING-0022 after reload", again.get("BOOKING-0022")["status"], "pending")
    ok &= chk(log, "BOOKING-0013 after reload", again.get("BOOKING-0013")["status"], "cancelled")
    ok &= chk(log, "history entries (init + 2 changes)", len(again.history), 3)
    ok &= chk(log, "reloaded data identical to in-memory data", again.bookings == st.bookings, True)
    finish("t04_persistence", log, ok)

    # T05 slot freed after cancel, new booking taken
    log, ok = ["T05 slot is released when the holder is cancelled or completed"], True
    st = fresh(tmp)
    st.cancel("BOOKING-0002")
    ok &= chk(log, "occupant of Tech-A 14:00 after cancelling BOOKING-0002", st.occupant("Tech-A", "14:00"), None)
    ok &= chk(log, "confirm BOOKING-0006 now succeeds -> status", st.confirm("BOOKING-0006")["status"], "pending")
    ok &= chk(log, "slot now held by BOOKING-0006", st.occupant("Tech-A", "14:00"), "BOOKING-0006")
    st.complete("BOOKING-0006")
    ok &= chk(log, "slot free again after complete", st.occupant("Tech-A", "14:00"), None)
    finish("t05_slot_release", log, ok)

    # T06 invalid transitions / ids
    log, ok = ["T06 invalid transitions and unknown id"], True
    st = fresh(tmp)
    ok &= chk(log, "cancel closed BOOKING-0003", expect_error(lambda: st.cancel("BOOKING-0003"), InvalidTransitionError),
              "InvalidTransitionError: cannot cancel BOOKING-0003: status is 'closed' (allowed from: open, pending)")
    ok &= chk(log, "confirm pending BOOKING-0001", expect_error(lambda: st.confirm("BOOKING-0001"), InvalidTransitionError),
              "InvalidTransitionError: cannot confirm BOOKING-0001: status is 'pending' (allowed from: open)")
    ok &= chk(log, "complete open BOOKING-0006", expect_error(lambda: st.complete("BOOKING-0006"), InvalidTransitionError),
              "InvalidTransitionError: cannot complete BOOKING-0006: status is 'open' (allowed from: pending)")
    ok &= chk(log, "unknown id", expect_error(lambda: st.confirm("BOOKING-9999"), NotFoundError), "NotFoundError: unknown booking_id: BOOKING-9999")
    ok &= chk(log, "invalid status in input rejected", expect_error(lambda: BookingStore.init_from_csv(str(TI / "t03_invalid_status.csv"), os.path.join(tmp, "d.json")), InputError),
              "InputError: line 2 BOOKING-9003: status 'reopened' not in ['open', 'pending', 'closed']")
    finish("t06_invalid_transitions", log, ok)

    # T07 corrupted state file is not overwritten
    log, ok = ["T07 corrupted state file"], True
    bad = os.path.join(tmp, "bad.json"); open(bad, "w").write('{"bookings": {')
    err = expect_error(lambda: BookingStore.load(bad), StateFileError)
    ok &= chk(log, "load of corrupted file rejected", err.split(" (")[0], "StateFileError: state file is corrupted")
    ok &= chk(log, "file content not overwritten", open(bad).read(), '{"bookings": {')
    finish("t07_corrupted_state", log, ok)

    # T08 existing double-booking in the input is reported, not changed
    log, ok = ["T08 existing double bookings in the input data"], True
    st = fresh(tmp)
    ok &= chk(log, "double-booked groups", st.double_booked(),
              {("Tech-B", "09:00"): ["BOOKING-0001", "BOOKING-0005", "BOOKING-0007", "BOOKING-0010", "BOOKING-0021", "BOOKING-0024"]})
    ok &= chk(log, "all 6 stay pending (not silently changed)", [st.get(b)["status"] for b in st.double_booked()[("Tech-B", "09:00")]], ["pending"] * 6)
    finish("t08_legacy_conflicts", log, ok)

sys.exit(0 if all(results.values()) else 1)
