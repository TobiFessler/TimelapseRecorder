import type { Transition } from "motion/react";
import { createContext } from "react";

// One motion language for the whole interface: calm, quick, no bounce
// except where a tap moves something.

/** Fast start, long soft landing: for whatever arrives. */
export const EASE_OUT = [0.32, 0.72, 0, 1] as const;

/** A page pushed or popped, like iOS: no overshoot. */
export const PUSH: Transition = {
  type: "spring",
  bounce: 0,
  visualDuration: 0.42,
};

/** Something that follows a tap, with a hint of overshoot. */
export const SNAPPY: Transition = {
  type: "spring",
  bounce: 0.18,
  visualDuration: 0.35,
};

/**
 * How the current page arrived: on the first load, from another tab, one
 * level deeper (push) or back up (pop).
 */
export type PageEnter = "first" | "fade" | "push" | "pop";

export const PageEnterContext = createContext<PageEnter>("first");

/** How `to` relates to `from` in the tree of paths. */
export function pageEnter(from: string, to: string): PageEnter {
  const a = from.split("/").filter(Boolean);
  const b = to.split("/").filter(Boolean);
  const within = (outer: string[], inner: string[]) =>
    outer.length > 0 &&
    inner.length > outer.length &&
    outer.every((part, i) => inner[i] === part);
  if (within(a, b)) return "push";
  if (within(b, a)) return "pop";
  return "fade";
}
