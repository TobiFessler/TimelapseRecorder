import { type Player, useGetPlayerQuery } from "@/shared/api/generated";

/** Clockwise degrees the player turns the screen or the camera's frames by. */
export type Rotation = Player["rotation"];

export const ROTATIONS: Rotation[] = [0, 90, 180, 270];

/**
 * How the player turns the camera's frames, so thumbnails and preview
 * show them as it does; 0 if the settings cannot be read, undefined
 * while they load.
 */
export function useFrameRotation(): Rotation | undefined {
  const { data, isError } = useGetPlayerQuery();
  if (isError) return 0;
  if (data === undefined) return undefined;
  return ROTATIONS.includes(data.frame_rotation) ? data.frame_rotation : 0;
}
