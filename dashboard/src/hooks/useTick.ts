import { useState, useEffect } from 'react';

/** Forces a re-render every intervalMs, for keeping relative-time text fresh. */
export function useTick(intervalMs: number) {
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick(t => t + 1), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs]);
}
