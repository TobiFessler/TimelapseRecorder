import { cn } from "cn";
import type { SceneSummary } from "@/shared/api/generated";
import { thumbUrl } from "./format";

/** A scene's newest frame, small, or an empty box without frames. */
export function Thumb({ scene }: { scene: SceneSummary }) {
  const box = cn(
    "aspect-video w-28 shrink-0 rounded-md bg-muted object-cover",
    scene.hidden && "opacity-50",
  );
  if (scene.thumb_index === null) return <span className={box} />;
  return (
    <img
      src={thumbUrl(scene, scene.thumb_index, 160)}
      srcSet={`${thumbUrl(scene, scene.thumb_index, 160)} 160w, ${thumbUrl(scene, scene.thumb_index, 320)} 320w`}
      sizes="7rem"
      loading="lazy"
      alt=""
      className={box}
    />
  );
}
