"""
DISCLAIMER:
This tool is for educational and personal health data access only.
It is not affiliated with or endorsed by Tandem Diabetes Care.

The decoding logic herein is based solely on observation of data produced
by a Tandem Mobi insulin pump owned by the developer. 

Do not use this tool to make medical decisions. Consult a healthcare provider.
"""

import sys
import os
import json
import struct
import datetime

# Each pump event record is 26 bytes long
EVENT_LEN = 26
# This appears to be the timestamp baseline used in the data.
TIMESTAMP_BASE = 1199145600  # This is Jan 1, 2008, in UNIX time

def read_uint8(data, offset):
    return struct.unpack_from('>B', data, offset)[0]

def read_int8(data, offset):
    return struct.unpack_from('>b', data, offset)[0]

def read_uint16(data, offset):
    return struct.unpack_from('>H', data, offset)[0]

def read_int16(data, offset):
    return struct.unpack_from('>h', data, offset)[0]

def read_uint32(data, offset):
    return struct.unpack_from('>I', data, offset)[0]

def read_float32(data, offset):
    return struct.unpack_from('>f', data, offset)[0]

def decode_header(record):
    source_and_id = read_uint16(record, 0)
    source = (source_and_id & 0xF000) >> 12
    event_id = source_and_id & 0x0FFF
    timestampRaw = read_uint32(record, 2)
    seqNum = read_uint32(record, 6)
    ts = datetime.datetime.utcfromtimestamp(TIMESTAMP_BASE + timestampRaw)
    return {
        "source": source,
        "event_id": event_id,
        "timestamp": ts.isoformat(),
        "seqNum": seqNum
    }

# Battery percentage calculation for LID_DAILY_BASAL 
# The logic in this could absolutely be wrong will have to watch and see
# Collecting data points over the next week to see if this can be fine tuned

def decode_lid_daily_basal(record):
    hdr = decode_header(record)
    msb = read_uint8(record, 22)
    lsb = read_uint8(record, 23)
    raw_battery = (msb << 8) | lsb

    def battery_percent_lookup(raw_val):
        # Confirmed values based on app data from 5/4
        if raw_val >= 4124:
            return 100  # Top range, raw seen as high as 4157 (guessing)
        elif raw_val >= 4096:
            return 95   # Estimated 28mV below 100%
        elif raw_val >= 4058:
            return 90   # Confirmed: 90% shown at 5:01 PM with raw = 4058
        elif raw_val >= 4040:
            return 85   # Confirmed: 85% shown at 10:21 PM with raw = 4045
        elif raw_val >= 4012:
            return 80    # Confirmed @ 4011 mV (5/5/25 12:41am)
        elif raw_val >= 3984:
            return 75
        elif raw_val >= 3956:
            return 70   # Confirmed @ 3955 mV (5/5/25 2:25pm)
        elif raw_val >= 3928:
            return 65   # Confirmed @ 3928 mV (5/5/25 5:11pm)
        elif raw_val >= 3900:
            return 60
        elif raw_val >= 3872:
            return 55
        elif raw_val >= 3844:
            return 50
        elif raw_val >= 3816:
            return 45
        elif raw_val >= 3788:
            return 40
        elif raw_val >= 3760:
            return 35
        elif raw_val >= 3732:
            return 30
        elif raw_val >= 3704:
            return 25
        elif raw_val >= 3676:
            return 20
        elif raw_val >= 3648:
            return 15
        elif raw_val >= 3620:
            return 10
        elif raw_val >= 3592:
            return 5
        else:
            return 0  

    battery_percent_rounded = battery_percent_lookup(raw_battery)

    return {
        **hdr,
        "name": "LID_DAILY_BASAL",
        "dailyTotalBasal": read_float32(record, 10),
        "lastBasalRate": read_float32(record, 14),
        "iob": read_float32(record, 18),
        "batteryChargePercentMSBRaw": msb,
        "batteryChargePercentLSBRaw": lsb,
        "batteryLipoMilliVolts": read_uint16(record, 24),
        "batteryRaw": raw_battery,
        "batteryPercentAppRounded": battery_percent_rounded
    }


def decode_lid_alert_activated(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_ALERT_ACTIVATED",
        "alertidRaw": read_uint32(record, 10),
        "faultlocatordata": read_uint32(record, 14),
        "param1": read_uint32(record, 18),
        "param2": read_float32(record, 22)
    }

def decode_lid_alarm_activated(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_ALARM_ACTIVATED",
        "alarmidRaw": read_uint32(record, 10),
        "faultlocatordata": read_uint32(record, 14),
        "param1": read_uint32(record, 18),
        "param2": read_float32(record, 22)
    }

def decode_lid_malfunction_activated(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_MALFUNCTION_ACTIVATED",
        "malfidRaw": read_uint32(record, 10),
        "faultlocatordata": read_uint32(record, 14),
        "param1": read_uint32(record, 18),
        "param2": read_float32(record, 22)
    }

def decode_lid_pumping_suspended(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_PUMPING_SUSPENDED",
        "presuspendstate": read_uint32(record, 10),
        "rpatimeout": read_uint8(record, 14),
        "suspendreasonRaw": read_uint8(record, 15),
        "insulinamount": read_uint16(record, 16)
    }

def decode_lid_pumping_resumed(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_PUMPING_RESUMED",
        "preresumestate": read_uint32(record, 10),
        "insulinamount": read_uint16(record, 16)
    }

def decode_lid_time_changed(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_TIME_CHANGED",
        "timeprior": read_uint32(record, 10),
        "timeafter": read_uint32(record, 14),
        "RawRTCTime": read_uint32(record, 18)
    }

def decode_lid_date_changed(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_DATE_CHANGED",
        "dateprior": read_uint32(record, 10),
        "dateafter": read_uint32(record, 14),
        "RawRTCTime": read_uint32(record, 18)
    }

def decode_lid_bg_reading_taken(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BG_READING_TAKEN",
        "bgentrytype": read_uint8(record, 10),
        "cgmcalibration": read_uint8(record, 11),
        "BG": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "ISF": read_uint16(record, 18),
        "targetbg": read_uint16(record, 20),
        "bgsourcetype": read_uint8(record, 24),
        "selectediob": read_uint8(record, 25)
    }

def decode_lid_bolus_completed(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BOLUS_COMPLETED",
        "bolusid": read_uint16(record, 10),
        "completionstatus": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "insulindelivered": read_float32(record, 18),
        "insulinrequested": read_float32(record, 22)
    }

def decode_lid_bolex_completed(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BOLEX_COMPLETED",
        "bolusid": read_uint16(record, 10),
        "completionstatus": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "insulindelivered": read_float32(record, 18),
        "insulinrequested": read_float32(record, 22)
    }

def decode_lid_alert_cleared(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_ALERT_CLEARED",
        "alertidRaw": read_uint32(record, 10),
        "faultlocatordata": read_uint32(record, 14)
    }

def decode_lid_alarm_cleared(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_ALARM_CLEARED",
        "alarmidRaw": read_uint32(record, 10)
    }

def decode_lid_cartridge_filled(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_CARTRIDGE_FILLED",
        "insulinVolume": read_uint32(record, 10),
        "V2Volume": read_float32(record, 14)
    }

def decode_lid_shelf_mode(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_SHELF_MODE",
        "msecSinceReset": read_uint32(record, 10),
        "LiPo_IBC": read_uint8(record, 14),
        "LiPo_ABC": read_uint8(record, 15),
        "LiPoCurrent": read_int16(record, 16),
        "LiPo_RemCap": read_uint32(record, 18),
        "LiPo_mV": read_uint32(record, 22)
    }

def decode_lid_bolus_activated(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BOLUS_ACTIVATED",
        "selectediob": read_uint8(record, 11),
        "bolusid": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "bolusSize": read_float32(record, 18)
    }

def decode_lid_bolex_activated(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BOLEX_ACTIVATED",
        "selectediob": read_uint8(record, 11),
        "bolusid": read_uint16(record, 12),
        "IOB": read_float32(record, 14),
        "bolexSize": read_float32(record, 18)
    }

def decode_lid_data_log_corruption(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_DATA_LOG_CORRUPTION",
        "Block": read_uint32(record, 10),
        "Reason": read_uint8(record, 17)
    }

def decode_lid_cannula_filled(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_CANNULA_FILLED",
        "PrimeSize": read_float32(record, 10),
        "CompletionStatus": read_uint32(record, 14)
    }

def decode_lid_carbs_entered(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_CARBS_ENTERED",
        "carbs": read_float32(record, 10)
    }

def decode_lid_basal_rate_change(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_BASAL_RATE_CHANGE",
        "commandedbasalrate": read_float32(record, 10),
        "basebasalrate": read_float32(record, 14),
        "maxbasalrate": read_float32(record, 18),
        "changetypeRaw": read_uint8(record, 23),
        "IDP": read_uint16(record, 24)
    }

def decode_lid_usb_connected(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_USB_CONNECTED",
        "negotiatedCurrent": read_float32(record, 10)
    }

def decode_lid_usb_disconnected(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": "LID_USB_DISCONNECTED",
        "negotiatedCurrent": read_float32(record, 10)
    }

def decode_lid_usb_enumerated(record):
    hdr = decode_header(record)
    return {
        "event_id": 67,
        "timestamp": hdr["timestamp"]
    }

def decode_generic(record):
    hdr = decode_header(record)
    return {
        **hdr,
        "name": f"Unknown Event ID {hdr['event_id']}",
        "raw": record.hex()
    }

DECODER_MAPPING = {
    3: decode_lid_basal_rate_change,
    4: decode_lid_alert_activated,
    5: decode_lid_alarm_activated,
    6: decode_lid_malfunction_activated,
    11: decode_lid_pumping_suspended,
    12: decode_lid_pumping_resumed,
    13: decode_lid_time_changed,
    14: decode_lid_date_changed,
    16: decode_lid_bg_reading_taken,
    20: decode_lid_bolus_completed,
    21: decode_lid_bolex_completed,
    26: decode_lid_alert_cleared,
    28: decode_lid_alarm_cleared,
    33: decode_lid_cartridge_filled,
    53: decode_lid_shelf_mode,
    55: decode_lid_bolus_activated,
    59: decode_lid_bolex_activated,
    60: decode_lid_data_log_corruption,
    61: decode_lid_cannula_filled,
    48: decode_lid_carbs_entered,
    81: decode_lid_daily_basal,
    36: decode_lid_usb_connected,
    37: decode_lid_usb_disconnected,
}

def decode_events(data):
    events = []
    for i in range(0, len(data) - EVENT_LEN + 1, EVENT_LEN):
        record = data[i:i+EVENT_LEN]
        source_and_id = read_uint16(record, 0)
        event_id = source_and_id & 0x0FFF
        decoder = DECODER_MAPPING.get(event_id)
        if decoder:
            events.append(decoder(record))
    print(f"Decoded {len(events)} known events.")
    return events

def main():
    if len(sys.argv) < 2:
        print("Usage: python decode_mobi_events.py <raw_bin_file> [output_file]")
        sys.exit(1)
    file_path = sys.argv[1]
    if not os.path.isfile(file_path):
        print(f"File '{file_path}' not found.")
        sys.exit(1)
    output_file = sys.argv[2] if len(sys.argv) > 2 else "decoded_events.json"
    
    try:
        with open(file_path, "rb") as f:
            raw_data = f.read()
    except Exception as e:
        print(f"Error reading file: {e}")
        sys.exit(1)

    print(f"Read {len(raw_data)} bytes from file '{file_path}'.")
    events = decode_events(raw_data)

    try:
        with open(output_file, "w") as f:
            json.dump(events, f, indent=4)
        print(f"Decoded {len(events)} known events; results written to '{output_file}'.")
    except Exception as e:
        print(f"Error writing output file: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
