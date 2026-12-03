import { type HeaderPin, KIND_STYLE, textSymbol } from "./board";

// In SVG units; the drawing scales to the card's width, about 1 px per unit
// on a 360 px phone.
const WIDTH = 300;
const ROW = 22;
const PAD = 4;
const COLUMN_X = [138, 162];
const RADIUS = 9.5;
// Labels end before the left column and start after the right one.
const LABEL_LEFT = 120;
const LABEL_RIGHT = 180;

/**
 * The 2 × 20 header, large: pin numbers in the circles, the BCM name next
 * to each pin, buttons with their symbol and name on the outside. Same
 * orientation as the board above: pin 1 top left, pin 2 top right.
 */
export function PinDiagram({ pins }: { pins: HeaderPin[] }) {
  const height = 20 * ROW + 2 * PAD;
  return (
    <>
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        role="img"
        aria-label="Stiftleiste mit 40 Pins, Pin 1 oben links, Pin 2 oben rechts. Die Belegung folgt als Liste."
        className="block w-full"
      >
        <rect
          x={COLUMN_X[0] - ROW / 2 - 2}
          y={PAD - 2}
          width={COLUMN_X[1] - COLUMN_X[0] + ROW + 4}
          height={20 * ROW + 4}
          rx={4}
          className="fill-background stroke-primary"
          strokeWidth={1.5}
        />
        {pins.map((p) => (
          <PinRow key={p.pin} pin={p} />
        ))}
      </svg>
      <ol className="sr-only">
        {pins.map((p) => (
          <li key={p.pin}>{pinText(p)}</li>
        ))}
      </ol>
    </>
  );
}

function PinRow({ pin }: { pin: HeaderPin }) {
  const cx = COLUMN_X[pin.column];
  const cy = PAD + pin.row * ROW + ROW / 2;
  const style = KIND_STYLE[pin.kind];
  const left = pin.column === 0;
  const name = <tspan className={`font-mono ${style.label}`}>{pin.name}</tspan>;
  const button = pin.button && (
    <tspan fontSize={10} className="fill-primary font-semibold">
      {textSymbol(pin.button.symbol)} {pin.button.name}
    </tspan>
  );
  return (
    <g>
      <circle
        data-pin={pin.pin}
        cx={cx}
        cy={cy}
        r={RADIUS}
        className={style.pin}
      />
      <text
        x={cx}
        y={cy}
        textAnchor="middle"
        dominantBaseline="central"
        fontSize={9.5}
        className={`font-mono ${style.number}`}
      >
        {pin.pin}
      </text>
      <text
        x={left ? LABEL_LEFT : LABEL_RIGHT}
        y={cy}
        textAnchor={left ? "end" : "start"}
        dominantBaseline="central"
        fontSize={11}
      >
        {left ? (
          <>
            {button}
            {button && " "}
            {name}
          </>
        ) : (
          <>
            {name}
            {button && " "}
            {button}
          </>
        )}
      </text>
    </g>
  );
}

/** The pin as a sentence, for screen readers. */
function pinText(pin: HeaderPin): string {
  const button = pin.button
    ? `, Taste ${pin.button.symbol} ${pin.button.name}`
    : "";
  return `Pin ${pin.pin}: ${pin.name}${button}`;
}
