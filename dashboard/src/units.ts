/** glucose units. every value is kept and compared in mg/dL; only what is
 *  shown changes. the same conversion and rounding as the phone app */

export type GlucoseUnits = 'mgdl' | 'mmol';

const MMOL_PER_MGDL = 0.0555;

export function toMmol(mgdl: number): number {
  return Math.round(mgdl * MMOL_PER_MGDL * 10) / 10;
}

/** "142" or "7.9" */
export function formatGlucose(mgdl: number, units: GlucoseUnits): string {
  return units === 'mmol' ? toMmol(mgdl).toFixed(1) : String(Math.round(mgdl));
}

/** "+5" or "+0.3"; the change itself is converted, so it reads the same on both screens */
export function formatGlucoseDelta(deltaMgdl: number, units: GlucoseUnits): string {
  const v = units === 'mmol' ? toMmol(deltaMgdl) : Math.round(deltaMgdl);
  const text = units === 'mmol' ? Math.abs(v).toFixed(1) : String(Math.abs(v));
  if (v > 0) return `+${text}`;
  if (v < 0) return `-${text}`;
  return units === 'mmol' ? '0.0' : '0';
}

export function unitLabel(units: GlucoseUnits): string {
  return units === 'mmol' ? 'mmol/L' : 'mg/dL';
}
