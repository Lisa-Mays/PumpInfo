import { describe, expect, it } from 'vitest';
import { INITIAL_DATA, applyGlucoseUpdate, applyPumpUpdate, type BackendData } from './backendState';

const iso = (min: number) => new Date(Date.UTC(2026, 9, 3, 16, 0, 0) + min * 60000).toISOString();
const NOW = Date.UTC(2026, 9, 3, 16, 0, 0) + 60 * 60000;
const reading = (min: number, value = 120) => ({ value, timestamp: iso(min) });

function withDexcom(): BackendData {
  return applyGlucoseUpdate(INITIAL_DATA, {
    current: reading(30, 130),
    history: [reading(20, 110), reading(25, 120)],
  }, NOW);
}

describe('applyGlucoseUpdate', () => {
  it('sets the current reading and merges it into history', () => {
    const s = withDexcom();
    expect(s.currentReading?.value).toBe(130);
    expect(s.glucoseHistory.map(r => r.value)).toEqual([110, 120, 130]);
    expect(s.dexcomConnected).toBe(true);
  });

  it('never moves the current reading backwards', () => {
    const withPump = applyPumpUpdate(withDexcom(), { cgmReadings: [reading(40, 150)] }, NOW);
    expect(withPump.currentReading?.value).toBe(150);
    expect(withPump.glucoseSource).toBe('pump');
    // a stale dexcom re-broadcast arrives after the pump relay
    const after = applyGlucoseUpdate(withPump, { current: reading(30, 130), history: [] }, NOW);
    expect(after.currentReading?.value).toBe(150);
    expect(after.glucoseSource).toBe('pump');
    expect(after.glucoseHistory.map(r => r.value)).toEqual([110, 120, 130, 150]);
  });

  it('does not wipe history when an update carries none', () => {
    const s = applyGlucoseUpdate(withDexcom(), { current: reading(35, 128), history: [] }, NOW);
    expect(s.glucoseHistory.map(r => r.value)).toEqual([110, 120, 130, 128]);
  });

  it('ignores readings with no numeric value', () => {
    const s = applyGlucoseUpdate(INITIAL_DATA, { current: { value: null, timestamp: iso(0) }, history: [] }, NOW);
    expect(s.currentReading).toBeNull();
  });

  it('hands the big number back to a fresh dexcom reading, even from a pump relay dated ahead', () => {
    // pump clock a minute ahead of the pc: its copy of the 17:00 sample looks newest
    const withPump = applyPumpUpdate(withDexcom(), { cgmReadings: [reading(61, 150)] }, NOW);
    expect(withPump.currentReading?.source).toBe('pump');
    const after = applyGlucoseUpdate(withPump, { current: reading(60, 148), history: [] }, NOW);
    expect(after.currentReading?.value).toBe(148);
    expect(after.glucoseSource).toBe('dexcom');
  });

  it('keeps a newer pump relay when dexcom recovers with an older reading', () => {
    // share was down: the pump relayed 16:55; dexcom comes back with its 16:50 sample
    const withPump = applyPumpUpdate(withDexcom(), { cgmReadings: [reading(55, 150)] }, NOW);
    const after = applyGlucoseUpdate(withPump, { current: reading(50, 145), history: [] }, NOW);
    expect(after.currentReading?.value).toBe(150);
    expect(after.glucoseSource).toBe('pump');
    expect(after.glucoseHistory.map(r => r.value)).toEqual([110, 120, 130, 145, 150]);
  });

  it('keeps history to the stats window', () => {
    const s = applyGlucoseUpdate(INITIAL_DATA, { current: reading(30), history: [reading(-26 * 60)] }, NOW);
    expect(s.glucoseHistory).toHaveLength(1);
  });
});

describe('applyPumpUpdate', () => {
  it('parses the pump values and marks estimates', () => {
    const s = applyPumpUpdate(INITIAL_DATA, {
      iob: 1.25, dailyCarbs: 40, batteryPercent: 80, insulinRemaining: 92.4,
      iobEstimated: true, lastEventTimestamp: '2026-10-03T12:05:00',
      lastBolus: { units: 2.5, timestamp: '2026-10-03T11:50:00' },
      chartEvents: [{ t: '2026-10-03T11:50:00', type: 'food', units: 2.5, carbs: 30 }, { t: 'bad', type: 'food' }],
      basalSeries: [{ t: '2026-10-03T11:00:00', rate: 0.7 }],
    }, NOW);
    expect(s.iob).toBe(1.25);
    expect(s.pumpStatus.iobEstimated).toBe(true);
    expect(s.pumpStatus.insulinEstimated).toBe(false);
    expect(s.pumpStatus.dataTime?.getHours()).toBe(12);
    expect(s.pumpStatus.chartEvents).toHaveLength(1);
    expect(s.pumpStatus.basalSeries).toEqual([{ t: new Date(2026, 9, 3, 11, 0, 0), rate: 0.7 }]);
    expect(s.lastBolus?.units).toBe(2.5);
    expect(s.tandemConnected).toBe(true);
    expect(s.pumpStatus.uploadIntervalMinutes).toBeUndefined();
  });

  it('carries the newest event time apart from the iob snapshot', () => {
    const s = applyPumpUpdate(INITIAL_DATA, {
      iob: 1, lastEventUtc: '2026-10-15T06:32:55Z', latestEventUtc: '2026-10-15T06:35:23Z',
    }, NOW);
    expect(s.pumpStatus.dataTime?.toISOString()).toBe('2026-10-15T06:32:55.000Z');
    expect(s.pumpStatus.latestEventTime?.toISOString()).toBe('2026-10-15T06:35:23.000Z');
    expect(applyPumpUpdate(INITIAL_DATA, { iob: 1 }, NOW).pumpStatus.latestEventTime).toBeUndefined();
  });

  it('carries the learned upload interval', () => {
    const s = applyPumpUpdate(INITIAL_DATA, { iob: 1, uploadIntervalMinutes: 5 }, NOW);
    expect(s.pumpStatus.uploadIntervalMinutes).toBe(5);
  });

  it('adds pump cgm readings without replacing dexcom ones', () => {
    const s = applyPumpUpdate(withDexcom(), { cgmReadings: [reading(30, 131), reading(45, 140)] }, NOW);
    // the pump's copy of the 16:30 sample is dropped; the newer one is kept
    expect(s.glucoseHistory.map(r => `${r.source}:${r.value}`)).toEqual(['dexcom:110', 'dexcom:120', 'dexcom:130', 'pump:140']);
    expect(s.currentReading?.value).toBe(140);
  });

  it('ignores pump readings dated well past now (pump clock ahead)', () => {
    const s = applyPumpUpdate(withDexcom(), { cgmReadings: [reading(120, 95)] }, NOW);
    expect(s.currentReading?.value).toBe(130);
    expect(s.glucoseHistory.map(r => r.value)).toEqual([110, 120, 130]);
  });
});

describe('pump payload validation', () => {
  it('drops values of the wrong type or outside the known set', () => {
    const s = applyPumpUpdate(INITIAL_DATA, {
      userMode: 'turbo', controlIq: 'suspended', lastChargeTime: { at: 'noon' }, lastSiteChange: true,
      chartEvents: [{ t: '2026-10-03T11:50:00', type: 'mystery' }, { t: '2026-10-03T11:55:00', type: 'suspend' }],
    }, NOW);
    expect(s.pumpStatus.userMode).toBeUndefined();
    expect(s.pumpStatus.controlIq).toBe('suspended');
    expect(s.pumpStatus.lastChargeTime).toBeNull();
    expect(s.pumpStatus.lastSiteChange).toBeNull();
    expect(s.pumpStatus.chartEvents?.map(e => e.type)).toEqual(['suspend']);
  });
});

describe('extended bolus', () => {
  it("shows Tandem's UTC start time when the backend sends one", () => {
    const s = applyPumpUpdate(INITIAL_DATA, {
      activeExtendedBolus: { units: 1.5, timestamp: '2026-10-03T11:00:00', shown: '2026-10-03T15:02:00Z' },
    }, NOW);
    expect(s.pumpStatus.activeExtendedBolus?.timestamp.toISOString()).toBe('2026-10-03T15:02:00.000Z');
  });
});

describe('pump data time', () => {
  it("prefers Tandem's UTC time over the pump's own clock", () => {
    const s = applyPumpUpdate(INITIAL_DATA, {
      lastEventTimestamp: '2026-10-04T16:00:31', lastEventUtc: '2026-10-04T20:02:54Z',
    }, NOW);
    expect(s.pumpStatus.dataTime?.toISOString()).toBe('2026-10-04T20:02:54.000Z');
  });
});
