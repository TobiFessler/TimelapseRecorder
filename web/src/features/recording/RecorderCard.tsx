import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatAge, recorderLabel } from "@/features/status/format";
import { Row, StateBadge } from "@/features/status/parts";
import { type RecorderStatus, useGetStatusQuery } from "@/shared/api/generated";
import { IntervalSheet, RecordingControls } from "./RecordingControls";
import { formatInterval } from "./interval";

const ERROR_TIME = new Intl.DateTimeFormat("de-DE", {
  day: "numeric",
  month: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/**
 * The recorder with its controls, kept current by the event stream. It
 * sits above the scene list: starting a recording adds a scene there.
 */
export function RecorderCard() {
  const { data, isError } = useGetStatusQuery();
  return (
    <Card>
      <CardHeader className="flex items-center justify-between gap-2">
        <CardTitle>Recorder</CardTitle>
        {data && <StateBadge label={recorderLabel(data.recorder)} />}
      </CardHeader>
      <CardContent className="space-y-4">
        {data ? (
          <RecorderDetails recorder={data.recorder} />
        ) : (
          <p className="text-muted-foreground">
            {isError ? "Status nicht erreichbar." : "Lade Status …"}
          </p>
        )}
      </CardContent>
    </Card>
  );
}

function RecorderDetails({ recorder }: { recorder: RecorderStatus }) {
  const { live_scene_title: title, interval_s: intervalS } = recorder;
  return (
    <>
      <dl className="space-y-2">
        <Row term="Szene">{title ?? "keine"}</Row>
        {intervalS !== null && (
          <Row term="Intervall">
            <span className="flex items-center gap-1">
              <span className="font-mono">{formatInterval(intervalS)}</span>
              {title !== null && (
                // The 44 px tap target overhangs the text line, so the row
                // keeps the height of the others.
                <span className="-my-3">
                  <IntervalSheet intervalS={intervalS} />
                </span>
              )}
            </span>
          </Row>
        )}
        <Row term="Letzte Aufnahme" mono>
          {recorder.last_capture_age_s === null
            ? "noch keine"
            : formatAge(recorder.last_capture_age_s)}
        </Row>
        {recorder.last_error !== null && (
          <Row term="Letzter Fehler">
            {recorder.last_error}
            {recorder.last_error_at !== null && (
              <span className="block font-mono text-muted-foreground">
                {ERROR_TIME.format(new Date(recorder.last_error_at))}
              </span>
            )}
          </Row>
        )}
      </dl>
      <RecordingControls recorder={recorder} />
    </>
  );
}
