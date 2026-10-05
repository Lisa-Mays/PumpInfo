export const API_URL = 'http://127.0.0.1:8765';
export const WS_URL = 'ws://127.0.0.1:8765/ws';

/** a cgm reading older than this is stale: two missed 5-minute samples plus slack */
export const STALE_READING_MS = 12 * 60 * 1000;

/** pump values older than this are dimmed; the pump uploads about hourly */
export const PUMP_DATA_STALE_MS = 90 * 60 * 1000;

/** glucose history kept in memory: the 24h the stats use, plus a margin */
export const HISTORY_KEEP_MS = 25 * 60 * 60 * 1000;
