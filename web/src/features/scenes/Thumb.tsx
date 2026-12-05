import { cn } from "cn";
import type { SceneSummary } from "@/shared/api/generated";
import { useFrameRotation } from "@/shared/rotation";
import { thumbUrl } from "./format";

/**
 * A scene's newest frame, small and turned as the player shows it, or an
 * empty box without frames and while the turn is not known yet.
 */
export function Thumb({ scene }: { scene: SceneSummary }) {
  const turn = useFrameRotation();
  const box = cn(
    "aspect-video w-28 shrink-0 rounded-md bg-muted object-cover",
    scene.hidden && "opacity-50",
  );
  const index = scene.thumb_index;
  if (index === null || turn === undefined) return <span className={box} />;
  const url = (width: 160 | 320) => thumbUrl(scene, index, width, turn);
  return (
    <img
      src={url(160)}
      srcSet={`${url(160)} 160w, ${url(320)} 320w`}
      sizes="7rem"
      loading="lazy"
      alt=""
      className={box}
    />
  );
}
