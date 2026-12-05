import { useEffect, useState } from "react";

export const fmtPs = (v, digits = 2) => (v == null ? "—" : v.toFixed(digits));

// Sequential blue ramp, binned: slack is a magnitude ("how close to critical").
// Light mode: little slack = dark (steps 150 -> 650). Dark mode: the low-criticality
// end recedes toward the dark surface and the critical end is brightest.
const RAMP = {
  light: ["#b6d5f8", "#84b9f3", "#519ced", "#257de0", "#1b64be", "#0f4a96"],
  dark: ["#1757ac", "#1b64be", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7"],
};
export const CRITICAL = "#dc3c3d"; // status "critical": reserved for the critical path
export const UNREACHED = { light: "#c2c2c2", dark: "#474747" };

/** Maps slack (ps) to a ramp bin; bin 5 = least slack. */
export function slackScale(nodes, mode) {
  const slacks = nodes.map((n) => n.slack_ps).filter((s) => s != null);
  const min = Math.min(...slacks);
  const max = Math.max(...slacks);
  const ramp = RAMP[mode];
  const bins = ramp.length;
  const span = max - min || 1;
  const bin = (slack) => Math.min(bins - 1, Math.floor(((max - slack) / span) * bins));
  return {
    min,
    max,
    ramp,
    color: (slack) => (slack == null ? UNREACHED[mode] : ramp[bin(slack)]),
    // legend stops, from most slack to least
    stops: ramp.map((c, i) => ({ color: c, from: max - (span * (i + 1)) / bins, to: max - (span * i) / bins })),
  };
}

export function useColorScheme() {
  const query = "(prefers-color-scheme: dark)";
  const [mode, setMode] = useState(() => (window.matchMedia?.(query).matches ? "dark" : "light"));
  useEffect(() => {
    const mq = window.matchMedia?.(query);
    if (!mq) return undefined;
    const onChange = (e) => setMode(e.matches ? "dark" : "light");
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return mode;
}

export const edgeArrow = (t) => (t === "rise" ? "↑" : t === "fall" ? "↓" : "");
