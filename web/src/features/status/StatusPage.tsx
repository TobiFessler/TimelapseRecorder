import { cn } from "cn";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { RecordingControls } from "@/features/recording/RecordingControls";
import { formatInterval } from "@/features/recording/interval";
import { type Status, useGetStatusQuery } from "@/shared/api/generated";
import {
  type Label,
  type Tone,
  forecastText,
  formatAge,
  formatFree,
  formatTemperature,
  playerLabel,
  recorderLabel,
  throttleNote,
  throttleWarning,
} from "./format";

const TONES: Record<Tone, string> = {
  ok: "bg-ok/15 text-ok",
  warn: "bg-primary/15 text-primary",
  bad: "bg-destructive/15 text-destructive",
  neutral: "bg-muted text-muted-foreground",
};

const ERROR_TIME = new Intl.DateTimeFormat("de-DE", {
  day: "numeric",
  month: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

export function StatusPage() {
  const { data, isError } = useGetStatusQuery();
  if (data) {
    return (
      <StatusView status={data}>
        <RecordingControls recorder={data.recorder} />
      </StatusView>
    );
  }
  return (
    <p className="py-4 text-muted-foreground">
      {isError ? "Status nicht erreichbar." : "Lade Status …"}
    </p>
  );
}

/** children: the recording controls, which need the store. */
export function StatusView({
  status,
  children,
}: {
  status: Status;
  children?: ReactNode;
}) {
  const { recorder, disk, system, player } = status;
  const warning = throttleWarning(system.throttled);
  const note = throttleNote(system.throttled);
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex items-center justify-between gap-2">
          <CardTitle>Recorder</CardTitle>
          <StateBadge label={recorderLabel(recorder)} />
        </CardHeader>
        <CardContent className="space-y-4">
          <dl className="space-y-2">
            <Row term="Szene">{recorder.live_scene_title ?? "keine"}</Row>
            {recorder.interval_s !== null && (
              <Row term="Intervall" mono>
                {formatInterval(recorder.interval_s)}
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
          {children}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Speicher</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="space-y-2">
            <Row term="Frei" mono>
              {disk.free_mb === null ? "unbekannt" : formatFree(disk.free_mb)}
            </Row>
            <Row term="Prognose">{forecastText(status)}</Row>
          </dl>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>System</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {warning !== null && (
            <p role="alert" className={cn("rounded-md p-2", TONES.warn)}>
              Achtung: {warning}
            </p>
          )}
          {note !== null && <p className="text-muted-foreground">{note}</p>}
          <dl className="space-y-2">
            <Row term="Temperatur" mono>
              {system.cpu_temperature_c === null
                ? "unbekannt"
                : formatTemperature(system.cpu_temperature_c)}
            </Row>
            <Row term="Player">
              <StateBadge label={playerLabel(player.heartbeat_age_s)} />
            </Row>
            <Row term="Version" mono>
              {system.version}
            </Row>
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}

function StateBadge({ label }: { label: Label }) {
  return (
    <Badge className={cn("h-auto whitespace-normal", TONES[label.tone])}>
      {label.text}
    </Badge>
  );
}

function Row({
  term,
  mono = false,
  children,
}: {
  term: string;
  mono?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="grid grid-cols-[8rem_1fr] gap-2">
      <dt className="text-muted-foreground">{term}</dt>
      <dd className={cn("min-w-0 wrap-anywhere", mono && "font-mono")}>
        {children}
      </dd>
    </div>
  );
}
