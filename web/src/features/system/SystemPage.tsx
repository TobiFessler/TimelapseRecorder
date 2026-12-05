import { cn } from "cn";
import { BookOpen, ChevronRight, Zap } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { failureText } from "@/features/recording/errors";
import { TONES } from "@/features/status/tones";
import {
  type SystemInfo,
  useGetSystemQuery,
  useRebootMutation,
  useShutdownMutation,
} from "@/shared/api/generated";
import { Appear } from "@/shared/motion/Appear";
import { addressUrl } from "./address";
import { PlayerCard } from "./PlayerCard";
import { powerWarning } from "./power";
import { wlanMode } from "./wlan";
import { WlanCard } from "./WlanCard";

// So „jetzt“ in the power warning follows the Pi.
const SYSTEM_POLL_MS = 10_000;

export function SystemPage() {
  const { data, isError } = useGetSystemQuery(undefined, {
    pollingInterval: SYSTEM_POLL_MS,
  });
  return (
    <div className="space-y-4">
      <Appear index={0}>
        <GuideRow />
      </Appear>
      <Appear index={1}>
        {data ? (
          <SystemCard info={data} />
        ) : (
          <p className="py-4 text-muted-foreground">
            {isError ? "System nicht erreichbar." : "Lade System …"}
          </p>
        )}
      </Appear>
      {data && (
        <Appear index={2}>
          <WlanCard info={data} />
        </Appear>
      )}
      <Appear index={3}>
        <PlayerCard />
      </Appear>
      <Appear index={4}>
        <PowerCard />
      </Appear>
    </div>
  );
}

/** The way to the guide: pins, wiring and how the buttons work. */
function GuideRow() {
  return (
    <Link
      to="/system/anleitung"
      className="flex min-h-11 items-center gap-3 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <BookOpen className="size-5 shrink-0 text-primary" aria-hidden />
      <span className="flex-1 font-heading text-base">Anleitung</span>
      <ChevronRight
        className="size-5 shrink-0 text-muted-foreground"
        aria-hidden
      />
    </Link>
  );
}

function SystemCard({ info }: { info: SystemInfo }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Zeitmaschine</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <PowerAlert info={info} />
        <dl className="space-y-2">
          <div className="grid grid-cols-[8rem_1fr] gap-2">
            <dt className="text-muted-foreground">Version</dt>
            <dd className="min-w-0 font-mono wrap-anywhere">{info.version}</dd>
          </div>
          <div className="grid grid-cols-[8rem_1fr] gap-2">
            <dt className="text-muted-foreground">Rechnername</dt>
            <dd className="min-w-0 font-mono wrap-anywhere">
              {info.host_name}
            </dd>
          </div>
          <div className="grid grid-cols-[8rem_1fr] gap-2">
            <dt className="text-muted-foreground">WLAN</dt>
            <dd className="min-w-0">
              <Wlan info={info} />
            </dd>
          </div>
          <div className="grid grid-cols-[8rem_1fr] gap-2">
            <dt className="py-3 text-muted-foreground">Adressen</dt>
            <dd className="min-w-0">
              <Addresses info={info} />
            </dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}

/** Under-voltage now or since boot, and what to do about it. */
function PowerAlert({ info }: { info: SystemInfo }) {
  const warning = powerWarning(info.throttled);
  if (warning === null) return null;
  return (
    <div
      role={warning.role}
      className={cn("flex gap-2 rounded-md p-3", TONES[warning.tone])}
    >
      <Zap className="mt-0.5 size-5 shrink-0" aria-hidden />
      <div className="space-y-1">
        <p className="font-medium">{warning.title}</p>
        <p className="text-foreground">{warning.advice}</p>
      </div>
    </div>
  );
}

/**
 * Mode and network name; a hotspot that came up by itself at boot says
 * why, and that a reboot ends it.
 */
function Wlan({ info }: { info: SystemInfo }) {
  const { wlan } = info;
  return (
    <>
      <span className="block wrap-anywhere">
        {wlanMode(wlan)}
        {wlan.ssid && ` „${wlan.ssid}“`}
      </span>
      {wlan.automatic && (
        <span className="block text-sm text-muted-foreground">
          Nur bis zum nächsten Neustart, danach wieder Client.
        </span>
      )}
    </>
  );
}

/**
 * The .local name first: the same link in hotspot and client mode. The
 * IP addresses below it, smaller, for a phone that cannot resolve it.
 */
function Addresses({ info }: { info: SystemInfo }) {
  if (!info.local_name && info.addresses.length === 0) {
    return <span className="block py-3">keine gefunden</span>;
  }
  return (
    <>
      {info.local_name && (
        <a
          href={addressUrl(info.local_name, location.port)}
          className="flex min-h-11 items-center font-mono wrap-anywhere text-primary underline-offset-4 hover:underline"
        >
          {addressUrl(info.local_name, location.port)}
        </a>
      )}
      {info.addresses.map((address) => {
        const url = addressUrl(address, location.port);
        return (
          <a
            key={address}
            href={url}
            className="flex min-h-11 items-center font-mono text-sm wrap-anywhere text-muted-foreground underline-offset-4 hover:underline"
          >
            {url}
          </a>
        );
      })}
    </>
  );
}

/** Shutting down cannot be undone from the phone, so both ask first. */
function PowerCard() {
  const [shutdown] = useShutdownMutation();
  const [reboot] = useRebootMutation();
  const [sent, setSent] = useState<string | null>(null);
  // Set on the tap, not on the answer: a second tap while the dialog
  // closes must not send a second request. Stays set once sent.
  const [pending, setPending] = useState(false);

  async function run(
    action: () => { unwrap(): Promise<unknown> },
    message: string,
  ) {
    setPending(true);
    try {
      await action().unwrap();
      setSent(message);
    } catch (error) {
      setPending(false);
      toast.error(failureText(error));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Gerät</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {sent !== null && (
          <p
            role="status"
            className="rounded-md bg-primary/15 p-2 text-primary"
          >
            {sent}
          </p>
        )}
        <div className="grid grid-cols-2 gap-2">
          <PowerDialog
            label="Neu starten"
            title="Pi neu starten?"
            text="Der Pi startet neu. Aufnahme und Anzeige stoppen kurz und laufen danach von selbst weiter."
            confirm="Jetzt neu starten"
            disabled={pending}
            onConfirm={() =>
              run(
                reboot,
                "Neustart gesendet. Die Seite verbindet sich danach von selbst wieder.",
              )
            }
          />
          <PowerDialog
            label="Herunterfahren"
            title="Pi herunterfahren?"
            text="Der Pi fährt herunter. Aufnahme und Anzeige stoppen. Zum Einschalten Strom kurz trennen."
            confirm="Jetzt herunterfahren"
            disabled={pending}
            onConfirm={() =>
              run(
                shutdown,
                "Herunterfahren gesendet. Die Verbindung bricht gleich ab.",
              )
            }
          />
        </div>
      </CardContent>
    </Card>
  );
}

function PowerDialog({
  label,
  title,
  text,
  confirm,
  disabled,
  onConfirm,
}: {
  label: string;
  title: string;
  text: string;
  confirm: string;
  disabled: boolean;
  onConfirm: () => void;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="destructive" disabled={disabled}>
          {label}
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{text}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Abbrechen</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            disabled={disabled}
            onClick={onConfirm}
          >
            {confirm}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
