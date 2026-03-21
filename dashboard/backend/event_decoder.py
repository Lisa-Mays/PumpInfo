"""
tandem mobi binary event decoder.
ported from decode_mobi_events.py.
"""

import struct
import datetime

EVENT_LEN = 26
TIMESTAMP_BASE = 1199145600  # Jan 1, 2008 UTC


def read_uint8(data, offset):
    return struct.unpack_from(">B", data, offset)[0]

def read_int8(data, offset):
    return struct.unpack_from(">b", data, offset)[0]

def read_uint16(data, offset):
    return struct.unpack_from(">H", data, offset)[0]

def read_int16(data, offset):
    return struct.unpack_from(">h", data, offset)[0]

def read_uint32(data, offset):
    return struct.unpack_from(">I", data, offset)[0]

def read_float32(data, offset):
    return struct.unpack_from(">f", data, offset)[0]


def decode_header(record):
    source_and_id = read_uint16(record, 0)
    source = (source_and_id & 0xF000) >> 12
    event_id = source_and_id & 0x0FFF
    timestamp_raw = read_uint32(record, 2)
    seq_num = read_uint32(record, 6)
    # pump stores local seconds. create naive datetime without any tz conversion.
    # equivalent to the original utcfromtimestamp but without deprecation warning.
    ts = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=TIMESTAMP_BASE + timestamp_raw)
    return {
        "source": source,
        "event_id": event_id,
        "timestamp": ts.isoformat(),
        "seqNum": seq_num,
    }


def battery_percent_lookup(raw_val):
    thresholds = [
        (4124, 100), (4096, 95), (4058, 90), (4039, 85), (4011, 80),
        (3984, 75), (3956, 70), (3928, 65), (3900, 60), (3872, 55),
        (3844, 50), (3816, 45), (3788, 40), (3760, 35), (3732, 30),
        (3704, 25), (3676, 20), (3648, 15), (3620, 10), (3592, 5),
    ]
    for threshold, percent in thresholds:
        if raw_val >= threshold:
            return percent
    return 0


# event decoders

def decode_daily_basal(record):
    hdr = decode_header(record)
    msb = read_uint8(record, 22)
    lsb = read_uint8(record, 23)
    raw_battery = (msb << 8) | lsb
    return {
        **hdr, "name": "LID_DAILY_BASAL",
        "dailyTotalBasal": read_float32(record, 10),
        "lastBasalRate": read_float32(record, 14),
        "iob": read_float32(record, 18),
        "batteryRaw": raw_battery,
        "batteryPercentAppRounded": battery_percent_lookup(raw_battery),
        "batteryLipoMilliVolts": read_uint16(record, 24),
    }

def decode_alert_activated(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_ALERT_ACTIVATED",
        "alertidRaw": read_uint32(record, 10),
        "param1": read_uint32(record, 18),
        "param2": read_float32(record, 22),
    }

def decode_alarm_activated(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_ALARM_ACTIVATED",
        "alarmidRaw": read_uint32(record, 10),
        "param1": read_uint32(record, 18),
    }

def decode_malfunction_activated(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_MALFUNCTION_ACTIVATED", "malfidRaw": read_uint32(record, 10)}

def decode_pumping_suspended(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_PUMPING_SUSPENDED",
        "suspendreasonRaw": read_uint8(record, 15),
    }

def decode_pumping_resumed(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_PUMPING_RESUMED"}

def decode_time_changed(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_TIME_CHANGED", "timeprior": read_uint32(record, 10), "timeafter": read_uint32(record, 14)}

def decode_date_changed(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_DATE_CHANGED", "dateprior": read_uint32(record, 10), "dateafter": read_uint32(record, 14)}

def decode_bg_reading(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BG_READING_TAKEN",
        "BG": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
    }

def decode_bolus_completed(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BOLUS_COMPLETED",
        "bolusid": read_uint16(record, 10),
        "completionstatus": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "insulindelivered": read_float32(record, 18),
        "insulinrequested": read_float32(record, 22),
    }

def decode_bolex_completed(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BOLEX_COMPLETED",
        "bolusid": read_uint16(record, 10),
        "insulindelivered": read_float32(record, 18),
    }

def decode_alert_cleared(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_ALERT_CLEARED", "alertidRaw": read_uint32(record, 10)}

def decode_alarm_cleared(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_ALARM_CLEARED", "alarmidRaw": read_uint32(record, 10)}

def decode_cartridge_filled(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_CARTRIDGE_FILLED",
        "insulinVolume": read_uint32(record, 10),
        "V2Volume": read_float32(record, 14),
    }

def decode_bolus_activated(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BOLUS_ACTIVATED",
        "bolusid": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "bolusSize": read_float32(record, 18),
    }

def decode_bolex_activated(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BOLEX_ACTIVATED",
        "bolusid": read_uint16(record, 12),
        "bolexSize": read_float32(record, 18),
    }

def decode_cannula_filled(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_CANNULA_FILLED",
        "PrimeSize": read_float32(record, 10),
    }

def decode_carbs_entered(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_CARBS_ENTERED", "carbs": read_float32(record, 10)}

def decode_basal_rate_change(record):
    hdr = decode_header(record)
    return {
        **hdr, "name": "LID_BASAL_RATE_CHANGE",
        "commandedbasalrate": read_float32(record, 10),
        "basebasalrate": read_float32(record, 14),
    }

def decode_usb_connected(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_USB_CONNECTED"}

def decode_usb_disconnected(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_USB_DISCONNECTED"}

def decode_shelf_mode(record):
    hdr = decode_header(record)
    return {**hdr, "name": "LID_SHELF_MODE"}


# decoder registry
DECODERS = {
    3: decode_basal_rate_change,
    4: decode_alert_activated,
    5: decode_alarm_activated,
    6: decode_malfunction_activated,
    11: decode_pumping_suspended,
    12: decode_pumping_resumed,
    13: decode_time_changed,
    14: decode_date_changed,
    16: decode_bg_reading,
    20: decode_bolus_completed,
    21: decode_bolex_completed,
    26: decode_alert_cleared,
    28: decode_alarm_cleared,
    33: decode_cartridge_filled,
    36: decode_usb_connected,
    37: decode_usb_disconnected,
    48: decode_carbs_entered,
    53: decode_shelf_mode,
    55: decode_bolus_activated,
    59: decode_bolex_activated,
    61: decode_cannula_filled,
    81: decode_daily_basal,
}


def decode_events(data: bytes) -> list[dict]:
    """decode raw binary pump data into event dicts."""
    events = []
    for i in range(0, len(data) - EVENT_LEN + 1, EVENT_LEN):
        record = data[i : i + EVENT_LEN]
        source_and_id = read_uint16(record, 0)
        event_id = source_and_id & 0x0FFF
        decoder = DECODERS.get(event_id)
        if decoder:
            try:
                events.append(decoder(record))
            except Exception as e:
                print(f"[Decoder] Error on event {event_id} at offset {i}: {e}")
    return events