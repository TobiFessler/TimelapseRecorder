import { cn } from "cn";
import type { ComponentProps } from "react";
import {
  type Box,
  CHIPS,
  HEADER,
  type HeaderPin,
  KIND_STYLE,
  MICRO_SD,
  MOUNTING_HOLES,
  PARTS,
  PORTRAIT,
} from "./board";

// Room around the board for the labels on the left and above it, in mm.
const VIEW = { left: -26, top: -10, right: PORTRAIT.width + 2, bottom: 90 };
const LABEL_SIZE = 3.4;

/**
 * The Pi 4B from above, turned as it lies in front of the reader: header on
 * the right, USB and LAN pointing down. The header's pins carry the same
 * colours as the large diagram below, which has the same orientation.
 */
export function BoardIllustration({ pins }: { pins: HeaderPin[] }) {
  const pin1 = pins.find((p) => p.pin === 1)!;
  return (
    <svg
      viewBox={`${VIEW.left} ${VIEW.top} ${VIEW.right - VIEW.left} ${VIEW.bottom - VIEW.top}`}
      role="img"
      aria-label="Raspberry Pi 4B von oben: Stiftleiste rechts, USB und LAN unten, Strom, HDMI und Audio links, microSD-Steckplatz oben auf der Unterseite."
      className="mx-auto block w-full max-w-80"
    >
      <rect
        width={PORTRAIT.width}
        height={PORTRAIT.height}
        rx={3}
        className="fill-ok/10 stroke-ok/50"
        strokeWidth={0.4}
      />
      {MOUNTING_HOLES.map(({ x, y }) => (
        <circle
          key={`${x},${y}`}
          cx={x}
          cy={y}
          r={1.4}
          className="fill-background stroke-muted-foreground/40"
          strokeWidth={0.6}
        />
      ))}
      {CHIPS.map((box) => (
        <BoxShape
          key={`${box.x},${box.y}`}
          box={box}
          rx={0.8}
          className="fill-muted stroke-muted-foreground/30"
        />
      ))}

      <BoxShape
        box={MICRO_SD}
        rx={0.8}
        className="fill-none stroke-muted-foreground/70"
        strokeDasharray="1.2 0.9"
      />
      <Label x={MICRO_SD.x + MICRO_SD.width / 2} y={MICRO_SD.y - 1.6}>
        microSD unten
      </Label>

      {PARTS.map(({ box, label, kind }) => (
        <g key={`${box.x},${box.y}`}>
          <BoxShape
            box={box}
            rx={kind === "port" ? 0.8 : 0.4}
            className={cn(
              kind === "port"
                ? "fill-secondary stroke-muted-foreground/70"
                : "fill-muted stroke-muted-foreground/30",
            )}
          />
          {label !== undefined && <PartLabel box={box} text={label} />}
        </g>
      ))}

      {/* The header, highlighted as in the diagram below. */}
      <BoxShape
        box={{
          x: HEADER.x - 0.9,
          y: HEADER.y - 0.9,
          width: HEADER.width + 1.8,
          height: HEADER.height + 1.8,
        }}
        rx={1}
        className="fill-background stroke-primary"
        strokeWidth={0.6}
      />
      {pins.map((p) => (
        <circle
          key={p.pin}
          data-pin={p.pin}
          cx={p.x}
          cy={p.y}
          r={0.85}
          className={KIND_STYLE[p.kind].pin}
        />
      ))}
      <Label x={pin1.x - 3} y={pin1.y} anchor="end" className="fill-primary">
        Pin 1
      </Label>
    </svg>
  );
}

function BoxShape({
  box,
  ...props
}: { box: Box } & Omit<ComponentProps<"rect">, "x" | "y">) {
  return (
    <rect
      x={box.x}
      y={box.y}
      width={box.width}
      height={box.height}
      strokeWidth={0.4}
      {...props}
    />
  );
}

/** Inside a port at the bottom; left of the board for those on the left. */
function PartLabel({ box, text }: { box: Box; text: string }) {
  const middle = box.y + box.height / 2;
  if (box.x <= 0) {
    return (
      <Label x={-2.5} y={middle} anchor="end">
        {text}
      </Label>
    );
  }
  return (
    <Label
      x={box.x + box.width / 2}
      y={middle}
      className="fill-secondary-foreground"
    >
      {text}
    </Label>
  );
}

function Label({
  x,
  y,
  anchor = "middle",
  className = "fill-muted-foreground",
  children,
}: {
  x: number;
  y: number;
  anchor?: "start" | "middle" | "end";
  className?: string;
  children: string;
}) {
  return (
    <text
      x={x}
      y={y}
      textAnchor={anchor}
      dominantBaseline="central"
      fontSize={LABEL_SIZE}
      className={className}
    >
      {children}
    </text>
  );
}
