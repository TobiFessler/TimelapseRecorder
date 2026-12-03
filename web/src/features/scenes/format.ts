import type { SceneSummary } from "@/shared/api/generated";

const HOUR_S = 3600;
const DAY_S = 86400;

// As the display's preview card says it (view.py): the same scene reads
// the same on the phone and on the screen.
const UNITS: [below: number, unit: number, one: string, many: string][] = [
  [2 * 60, 1, "Sekunde", "Sekunden"],
  [2 * HOUR_S, 60, "Minute", "Minuten"],
  [2 * DAY_S, HOUR_S, "Stunde", "Stunden"],
  [Infinity, DAY_S, "Tag", "Tage"],
];

const NUMBER = new Intl.NumberFormat("de-DE");

/** A recorded span, e.g. `7 Tage`; never zero. */
export function formatSpan(seconds: number): string {
  const [, unit, one, many] = UNITS.find(([below]) => seconds < below)!;
  const count = Math.max(1, Math.floor(seconds / unit + 0.5));
  return `${count} ${count === 1 ? one : many}`;
}

/** What a scene holds, e.g. `7 Tage · 12.400 Bilder`. */
export function sceneFacts(scene: SceneSummary): string {
  const count = scene.frame_count;
  const frames = `${NUMBER.format(count)} ${count === 1 ? "Bild" : "Bilder"}`;
  return scene.real_duration_s === null
    ? frames
    : `${formatSpan(scene.real_duration_s)} · ${frames}`;
}

/**
 * Frame `index` of a scene scaled down by the server to at least `width`
 * pixels. The phone keeps it for good, so `v` tells a scene recreated
 * under the same id from the old one: its first frame was taken later.
 */
export function thumbUrl(
  scene: SceneSummary,
  index: number,
  width: 160 | 320,
): string {
  const url = `/api/scenes/${encodeURIComponent(scene.id)}/frames/${index}/thumb?w=${width}`;
  return scene.first_wall === null
    ? url
    : `${url}&v=${Date.parse(scene.first_wall)}`;
}

/** The ids with the one at `from` moved to `to`. */
export function moved(ids: string[], from: number, to: number): string[] {
  const next = [...ids];
  next.splice(to, 0, ...next.splice(from, 1));
  return next;
}
