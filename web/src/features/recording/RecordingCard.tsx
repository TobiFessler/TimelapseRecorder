import { Pause } from "lucide-react";
import { type RefObject, useCallback, useEffect, useRef } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Thumb } from "@/features/scenes/Thumb";
import { formatFrames, formatSpan } from "@/features/scenes/format";
import { recorderLabel } from "@/features/status/format";
import { StateBadge } from "@/features/status/parts";
import { TONES } from "@/features/status/tones";
import {
  type RecorderStatus,
  type SceneSummary,
  useGetStatusQuery,
  useListScenesQuery,
} from "@/shared/api/generated";
import {
  IntervalSheet,
  NewRecordingSheet,
  PauseButton,
  StopSheet,
  type StopState,
} from "./RecordingControls";
import { formatInterval } from "./interval";

const ERROR_TIME = new Intl.DateTimeFormat("de-DE", {
  day: "numeric",
  month: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

const FRAME = "rounded-xl bg-card p-3 ring-1 ring-foreground/10";

/**
 * The live slot at the top of the scene list (L1): the recording as it
 * runs, paused (L10) or none, with what can be done with it. Kept current
 * by the event stream.
 */
export function RecordingCard() {
  const { data, isError } = useGetStatusQuery();
  const liveId = data?.recorder.live_scene_id ?? null;
  const { scene } = useListScenesQuery(undefined, {
    selectFromResult: ({ data: scenes }) => ({
      scene: scenes?.find((candidate) => candidate.id === liveId),
    }),
  });
  const section = useRef<HTMLElement>(null);
  const stopSheet = useStopSheetWatch(liveId);
  const focusIn = useFocusAfter(section, liveId);

  if (!data) {
    return (
      <p className={`${FRAME} text-muted-foreground`}>
        {isError ? "Status nicht erreichbar." : "Lade Status …"}
      </p>
    );
  }
  if (liveId === null) {
    return (
      <section
        ref={section}
        aria-label="Aufnahme"
        data-state="none"
        className="space-y-3 rounded-xl border-2 border-dashed p-3"
      >
        <p className="text-muted-foreground">Keine Aufnahme läuft</p>
        <NewRecordingSheet onStarted={() => focusIn("live")} />
      </section>
    );
  }
  // Keyed: another live scene closes every sheet of the one before, so a
  // stop sheet never ends a scene it did not show.
  return (
    <LiveRecording
      key={liveId}
      id={liveId}
      recorder={data.recorder}
      scene={scene}
      section={section}
      onStopState={stopSheet}
      onStopped={() => focusIn("none")}
    />
  );
}

/**
 * After a stop or start of this phone: focuses the main button of the
 * state that follows, at once or when the event stream brings it.
 * Returns what to call with that state.
 */
function useFocusAfter(
  section: RefObject<HTMLElement | null>,
  liveId: string | null,
) {
  const wanted = useRef<"none" | "live" | null>(null);
  const focus = useCallback(() => {
    const card = section.current;
    if (wanted.current === null || card?.dataset.state !== wanted.current) {
      return;
    }
    card.querySelector<HTMLElement>("[data-main]")?.focus();
    wanted.current = null;
  }, [section]);
  // A wish outlives one change of the live scene, no more: a stop's
  // answer may come while the card still shows the scene, but a later
  // scene ending elsewhere must not move the focus.
  useEffect(() => {
    focus();
    wanted.current = null;
  }, [focus, liveId]);
  return useCallback(
    (state: "none" | "live") => {
      wanted.current = state;
      focus();
    },
    [focus],
  );
}

/**
 * Says so when the live scene changes or ends elsewhere while the stop
 * sheet is open: the sheet just closes. Not when this phone ended it.
 * Returns what the stop sheet reports its state to.
 */
function useStopSheetWatch(liveId: string | null) {
  // The scene whose stop sheet is open, and whether this phone ends it.
  const sheet = useRef<{ id: string; mine: boolean } | null>(null);
  useEffect(() => {
    const open = sheet.current;
    if (open === null || open.id === liveId) return;
    if (!open.mine) toast.info("Die Aufnahme wurde anderswo beendet.");
    sheet.current = null;
  }, [liveId]);
  return useCallback((id: string, state: StopState) => {
    const current = sheet.current?.id === id ? sheet.current : null;
    if (state === "open") sheet.current = { id, mine: false };
    else if (state === "stopping") sheet.current = { id, mine: true };
    // Still open for the same scene: from now on, others may end it.
    else if (state === "failed" && current) sheet.current = { id, mine: false };
    else if (state === "closed" && current) sheet.current = null;
  }, []);
}

function LiveRecording({
  id,
  recorder,
  scene,
  section,
  onStopState,
  onStopped,
}: {
  id: string;
  recorder: RecorderStatus;
  /** Undefined until the scene list is in. */
  scene: SceneSummary | undefined;
  section: RefObject<HTMLElement | null>;
  onStopState: (id: string, state: StopState) => void;
  onStopped: () => void;
}) {
  const title = scene?.title ?? recorder.live_scene_title ?? id;
  const label = recorderLabel(recorder);
  const facts = [
    scene && formatFrames(scene.frame_count),
    recorder.interval_s !== null &&
      `alle ${formatInterval(recorder.interval_s)}`,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <section
      ref={section}
      aria-label="Aufnahme"
      data-state="live"
      className={`${FRAME} space-y-3`}
    >
      <Link
        to={`/szenen/${encodeURIComponent(id)}`}
        className="flex min-h-11 items-center gap-3 rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {scene ? (
          <Thumb scene={scene} />
        ) : (
          <span className="aspect-video w-28 shrink-0 rounded-md bg-muted" />
        )}
        <span className="min-w-0 space-y-1">
          <span className="block truncate font-heading">{title}</span>
          <span className="flex flex-wrap items-center gap-1">
            {recorder.paused ? (
              <Badge className={TONES.warn}>
                <Pause data-icon="inline-start" />
                Pausiert
              </Badge>
            ) : (
              <span className="flex items-center gap-1.5 text-xs">
                <span
                  aria-hidden
                  className="size-2 rounded-full bg-destructive"
                />
                {liveText(scene)}
              </span>
            )}
            {scene?.hidden && <Badge variant="secondary">ausgeblendet</Badge>}
          </span>
        </span>
      </Link>
      <p className="flex min-h-5 items-center gap-1 font-mono text-xs text-muted-foreground">
        {facts}
        {recorder.interval_s !== null && (
          // The 44 px tap target overhangs the text line.
          <span className="-my-3">
            <IntervalSheet intervalS={recorder.interval_s} />
          </span>
        )}
      </p>
      {/* Only what keeps it from recording; the Status tab has the rest. */}
      {label.tone === "bad" && <StateBadge label={label} />}
      {recorder.last_error !== null && (
        <p className="text-sm wrap-anywhere">
          <span className="text-muted-foreground">Letzter Fehler: </span>
          {recorder.last_error}
          {recorder.last_error_at !== null && (
            <span className="block font-mono text-xs text-muted-foreground">
              {ERROR_TIME.format(new Date(recorder.last_error_at))}
            </span>
          )}
        </p>
      )}
      {/* Two equal columns; at 360 px both labels fit with their icons. */}
      <div className="grid grid-cols-2 gap-2">
        <PauseButton paused={recorder.paused} />
        <StopSheet
          id={id}
          title={title}
          scene={scene}
          captured={recorder.last_capture_age_s !== null}
          onState={(state) => onStopState(id, state)}
          onStopped={onStopped}
        />
      </div>
    </section>
  );
}

/** As the display's live preview says it (L5), e.g. `Live · seit 3 Tagen`. */
function liveText(scene: SceneSummary | undefined): string {
  const seconds = scene?.real_duration_s ?? null;
  return seconds === null ? "Live" : `Live · seit ${formatSpan(seconds, true)}`;
}
