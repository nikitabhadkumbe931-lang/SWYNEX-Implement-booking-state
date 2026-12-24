"""Task 03 - Implement booking state (persist booking state and reject occupied slots).

Rules (built on the Task 01 flow diagram):
  open    -> pending    confirm   (needs technician + slot, and the technician's slot must be free)
  pending -> closed     complete  (service finished)
  open / pending -> cancelled  cancel (frees the slot)
  closed and cancelled are final.
A technician+slot is OCCUPIED while another booking with the same technician and slot is `pending`.
Only `pending` holds a slot: open = not yet confirmed, closed = finished, cancelled = released.

State is saved to a JSON file after every change (atomic write), so it survives a restart.
Standard library only. Synthetic data only.
"""
import argparse, csv, json, os, re, sys, tempfile
from datetime import datetime, timezone

FIELDS = ["booking_id", "service", "slot", "status", "technician"]
DATA_STATUSES = ("open", "pending", "closed")          # values allowed in the input data
STATUSES = DATA_STATUSES + ("cancelled",)              # cancelled is created by this program only
HOLDS_SLOT = "pending"
SLOT_RE = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
DEFAULT_STATE = os.path.join("output", "bookings_state.json")

ACTIONS = {  # action -> (allowed from-statuses, new status)
    "confirm":  (("open",), "pending"),
    "complete": (("pending",), "closed"),
    "cancel":   (("open", "pending"), "cancelled"),
}


class BookingError(Exception):
    """Base class: the request is rejected and nothing is changed."""
class InputError(BookingError):
    pass
class StateFileError(BookingError):
    pass
class NotFoundError(BookingError):
    pass
class InvalidTransitionError(BookingError):
    pass
class MissingValueError(BookingError):
    pass
class SlotOccupiedError(BookingError):
    pass


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class BookingStore:
    def __init__(self, path=DEFAULT_STATE):
        self.path = path
        self.bookings = {}
        self.history = []

    # ---------- creating / loading / saving ----------
    @classmethod
    def init_from_csv(cls, csv_path, state_path=DEFAULT_STATE):
        """Create the state file from a CSV. Values are copied exactly (never filled in or fixed)."""
        if not os.path.isfile(csv_path):
            raise InputError(f"input file not found: {csv_path}")
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != FIELDS:
                raise InputError(f"unexpected header {reader.fieldnames}; expected {FIELDS}")
            rows = list(reader)
        if not rows:
            raise InputError("input has no records (empty file)")
        store = cls(state_path)
        for n, r in enumerate(rows, start=2):
            bid = r["booking_id"]
            if not bid.strip():
                raise InputError(f"line {n}: booking_id is empty")
            if bid in store.bookings:
                raise InputError(f"line {n}: duplicate booking_id {bid}")
            if r["status"] not in DATA_STATUSES:
                raise InputError(f"line {n} {bid}: status '{r['status']}' not in {list(DATA_STATUSES)}")
            if r["slot"].strip() and not SLOT_RE.fullmatch(r["slot"]):
                raise InputError(f"line {n} {bid}: slot '{r['slot']}' is not HH:MM")
            store.bookings[bid] = {k: r[k] for k in FIELDS}
        store.history.append({"time": _now(), "booking_id": None, "action": "init",
                              "detail": f"loaded {len(rows)} records from {os.path.basename(csv_path)}"})
        store._save()
        return store

    @classmethod
    def load(cls, path=DEFAULT_STATE):
        if not os.path.isfile(path):
            raise StateFileError(f"state file not found: {path} (run 'init' first)")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            bookings, history = data["bookings"], data["history"]
            if not isinstance(bookings, dict) or not isinstance(history, list):
                raise ValueError("wrong structure")
            for bid, b in bookings.items():
                if sorted(b) != sorted(FIELDS) or b["status"] not in STATUSES:
                    raise ValueError(f"bad record {bid}")
        except (ValueError, KeyError, TypeError) as e:     # includes json.JSONDecodeError
            raise StateFileError(f"state file is corrupted ({e}); it was NOT overwritten") from e
        store = cls(path)
        store.bookings, store.history = bookings, history
        return store

    def _save(self):
        """Atomic write: write a temp file, then replace the real file."""
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"bookings": self.bookings, "history": self.history}, f, indent=2)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    # ---------- queries ----------
    def get(self, booking_id):
        if booking_id not in self.bookings:
            raise NotFoundError(f"unknown booking_id: {booking_id}")
        return self.bookings[booking_id]

    def occupant(self, technician, slot, exclude_id=None):
        """Return the booking_id holding this technician+slot, or None if it is free."""
        for bid, b in self.bookings.items():
            if bid != exclude_id and b["status"] == HOLDS_SLOT and b["technician"] == technician and b["slot"] == slot:
                return bid
        return None

    def double_booked(self):
        """Groups of pending bookings that already share a technician+slot (existing data problem)."""
        groups = {}
        for bid, b in self.bookings.items():
            if b["status"] == HOLDS_SLOT and b["technician"].strip() and b["slot"].strip():
                groups.setdefault((b["technician"], b["slot"]), []).append(bid)
        return {k: v for k, v in groups.items() if len(v) > 1}

    def counts(self):
        c = {s: 0 for s in STATUSES}
        for b in self.bookings.values():
            c[b["status"]] += 1
        return c

    # ---------- changes ----------
    def create(self, booking_id, service, slot, technician):
        """Add a new booking as `open`. Rejected if the technician's slot is already occupied."""
        if not booking_id.strip() or booking_id in self.bookings:
            raise InputError(f"booking_id empty or already exists: '{booking_id}'")
        for name, v in (("service", service), ("slot", slot), ("technician", technician)):
            if not v.strip():
                raise MissingValueError(f"cannot create: {name} is missing")
        if not SLOT_RE.fullmatch(slot):
            raise InputError(f"slot '{slot}' is not HH:MM")
        other = self.occupant(technician, slot)
        if other:
            raise SlotOccupiedError(f"{technician} at {slot} is already occupied by {other}")
        self.bookings[booking_id] = {"booking_id": booking_id, "service": service, "slot": slot,
                                     "status": "open", "technician": technician}
        self.history.append({"time": _now(), "booking_id": booking_id, "action": "create", "from": None, "to": "open"})
        self._save()
        return self.bookings[booking_id]

    def _change(self, booking_id, action):
        b = self.get(booking_id)
        allowed_from, new_status = ACTIONS[action]
        if b["status"] not in allowed_from:
            raise InvalidTransitionError(f"cannot {action} {booking_id}: status is '{b['status']}' "
                                         f"(allowed from: {', '.join(allowed_from)})")
        if action == "confirm":
            for name in ("technician", "slot"):
                if not b[name].strip():
                    raise MissingValueError(f"cannot confirm {booking_id}: {name} is missing")
            other = self.occupant(b["technician"], b["slot"], exclude_id=booking_id)
            if other:
                raise SlotOccupiedError(f"cannot confirm {booking_id}: {b['technician']} at {b['slot']} "
                                        f"is already occupied by {other}")
        old = b["status"]
        b["status"] = new_status
        self.history.append({"time": _now(), "booking_id": booking_id, "action": action, "from": old, "to": new_status})
        self._save()
        return b

    def confirm(self, booking_id):  return self._change(booking_id, "confirm")
    def complete(self, booking_id): return self._change(booking_id, "complete")
    def cancel(self, booking_id):   return self._change(booking_id, "cancel")


# ---------- command line ----------
def main(argv=None):
    p = argparse.ArgumentParser(description="Booking state (synthetic practice data)")
    p.add_argument("--state", default=DEFAULT_STATE, help="path of the state JSON file")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init"); s.add_argument("csv")
    s = sub.add_parser("list"); s.add_argument("--status")
    for name in ("show", "confirm", "complete", "cancel"):
        s = sub.add_parser(name); s.add_argument("booking_id")
    s = sub.add_parser("create")
    for a in ("booking_id", "service", "slot", "technician"):
        s.add_argument(a)
    sub.add_parser("conflicts"); sub.add_parser("summary")
    a = p.parse_args(argv)
    try:
        if a.cmd == "init":
            st = BookingStore.init_from_csv(a.csv, a.state)
            print(f"OK: loaded {len(st.bookings)} records into {a.state}")
            return 0
        st = BookingStore.load(a.state)
        if a.cmd == "list":
            for b in st.bookings.values():
                if not a.status or b["status"] == a.status:
                    print(f"{b['booking_id']}  {b['service']:<13} {b['slot']}  {b['status']:<9} {b['technician'] or '<missing>'}")
        elif a.cmd == "show":
            print(json.dumps(st.get(a.booking_id), indent=2))
        elif a.cmd == "create":
            st.create(a.booking_id, a.service, a.slot, a.technician); print(f"OK: {a.booking_id} created as open")
        elif a.cmd in ACTIONS:
            b = getattr(st, a.cmd)(a.booking_id); print(f"OK: {a.booking_id} is now {b['status']}")
        elif a.cmd == "conflicts":
            g = st.double_booked()
            print(f"{len(g)} double-booked group(s) in existing data (reported, not changed)")
            for (t, sl), ids in g.items(): print(f"  {t} at {sl}: {', '.join(ids)}")
        elif a.cmd == "summary":
            print("status counts:", st.counts())
        return 0
    except BookingError as e:
        print(f"REJECTED ({type(e).__name__}): {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
