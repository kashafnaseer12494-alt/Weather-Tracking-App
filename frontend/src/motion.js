import { useEffect, useState } from "react";

export const prefersReducedMotion = () =>
  typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/**
 * Progress 0..1 that eases out over `duration` ms each time `key` changes.
 * Updates in `steps` increments, so a map redraw happens at most `steps` times.
 * With reduced motion it returns 1 immediately (no animation).
 */
export function useReveal(key, duration = 850, steps = 36) {
  const [state, setState] = useState({ key: null, step: 0 });
  useEffect(() => {
    if (prefersReducedMotion()) { setState({ key, step: steps }); return undefined; }
    let raf, start = null, last = -1;
    const tick = (t) => {
      if (start === null) start = t;
      const p = Math.min(1, (t - start) / duration);
      const step = Math.round((1 - Math.pow(1 - p, 3)) * steps);
      if (step !== last) { last = step; setState({ key, step }); }
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [key, duration, steps]);
  return state.key === key ? state.step / steps : 0;
}
