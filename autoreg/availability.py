"""Calendar availability from the YouCanBook.me API."""
import logging
import time
from datetime import datetime, timedelta, timezone

from .machines import MACHINES
from .youcanbook import YCBMError, YouCanBookClient

log = logging.getLogger("availability")

TIME_ZONE_HOURS = 8
HKT = timezone(timedelta(hours=TIME_ZONE_HOURS))
MIN_NOTICE_SECONDS = 3600
AVAILABILITY_WINDOW_DAYS = 14


def slot_epoch_ms(slot):
    starts_at = slot.get("startsAt")
    if isinstance(starts_at, str):
        if starts_at.isdigit():
            return int(starts_at)
        dt = datetime.fromisoformat(starts_at.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)
    return int(starts_at)


def hk_date_of(epoch_ms):
    return datetime.fromtimestamp(epoch_ms / 1000, HKT).date()


def fetch_slots(client, target_date):
    """Free time slots (epoch ms, sorted) for target_date."""
    key = client.availability_key(target_date.isoformat())
    data = client.availabilities(key)
    min_ts = int(time.time() * 1000) + MIN_NOTICE_SECONDS * 1000
    slots = []
    for slot in data.get("slots", []):
        if int(slot.get("freeUnits", 0) or 0) < 1:
            continue
        ts = slot_epoch_ms(slot)
        if ts < min_ts:
            continue
        if hk_date_of(ts) != target_date:
            continue
        slots.append(ts)
    slots.sort()
    return slots


def availability_map(subdomain, days=AVAILABILITY_WINDOW_DAYS, counts=True):
    """Availability for the next `days` days on a machine's booking page."""
    client = YouCanBookClient(subdomain)
    client.create_intent()
    today = datetime.now(HKT).date()
    result = {}
    for i in range(days):
        day = today + timedelta(days=i)
        slots = fetch_slots(client, day)
        if counts:
            result[day.isoformat()] = {"available": bool(slots), "slots": len(slots)}
        else:
            result[day.isoformat()] = bool(slots)
    return result


def list_equipment():
    """[{id, name, url}] resolved from each booking page's title when possible."""
    result = []
    for machine in MACHINES:
        name = machine["name"]
        try:
            client = YouCanBookClient(machine["id"])
            client.create_intent()
            title = client.get_context().get("common_texts", {}).get("title")
            if title:
                name = title
        except YCBMError as e:
            log.warning("Could not load equipment %s: %s", machine["id"], e)
        result.append({"id": machine["id"], "name": name, "url": machine["url"]})
    return result


def member_info_question_code(subdomain):
    """Return the optional TEXT question code used for Member Information."""
    client = YouCanBookClient(subdomain)
    client.create_intent()
    questions = client.get_context().get("form", {}).get("questions", []) or []
    text_q = next((q for q in questions if q.get("type") == "TEXT"), None)
    if not text_q:
        return None
    return text_q.get("code")
