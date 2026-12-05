import { ImageIcon } from "lucide-react";
import { useId } from "react";
import { ROTATIONS, type Rotation } from "./rotation";

const NAMES: Record<Rotation, string> = {
  0: "Nicht gedreht",
  90: "90° im Uhrzeigersinn",
  180: "180°, kopfüber",
  270: "90° gegen den Uhrzeigersinn",
};

/**
 * Four choices, each showing its result: `picture` (already turned by
 * `value`) turned on by the difference, or without one a picture symbol
 * turned by the choice.
 */
export function RotationChoice({
  legend,
  value,
  onChoose,
  picture,
}: {
  legend: string;
  value: Rotation;
  onChoose: (value: Rotation) => void;
  picture?: string;
}) {
  const name = useId();
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm">{legend}</legend>
      <div className="grid grid-cols-4 gap-2">
        {ROTATIONS.map((rotation) => (
          <label key={rotation} className="relative">
            <input
              type="radio"
              name={name}
              value={rotation}
              checked={value === rotation}
              onChange={() => onChoose(rotation)}
              aria-label={NAMES[rotation]}
              className="peer sr-only"
            />
            <span className="flex cursor-pointer flex-col items-center gap-1 rounded-lg p-1.5 text-xs text-muted-foreground ring-1 ring-foreground/15 transition-colors peer-checked:bg-primary/15 peer-checked:font-medium peer-checked:text-foreground peer-checked:ring-2 peer-checked:ring-primary peer-focus-visible:ring-3 peer-focus-visible:ring-ring/50">
              <span
                aria-hidden
                className="relative aspect-square w-full overflow-hidden rounded-md bg-muted"
              >
                {picture ? (
                  <img
                    src={picture}
                    alt=""
                    className="size-full object-cover"
                    style={{
                      transform: `rotate(${(rotation - value + 360) % 360}deg)`,
                    }}
                  />
                ) : (
                  <ImageIcon
                    className="absolute inset-0 m-auto size-1/2"
                    style={{ transform: `rotate(${rotation}deg)` }}
                  />
                )}
              </span>
              {rotation}°
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
