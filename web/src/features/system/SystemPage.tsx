import { useState } from "react";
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
import {
  type SystemInfo,
  useGetSystemQuery,
  useRebootMutation,
  useShutdownMutation,
} from "@/shared/api/generated";
import { addressUrl } from "./address";

export function SystemPage() {
  const { data, isError } = useGetSystemQuery();
  return (
    <div className="space-y-4">
      {data ? (
        <SystemCard info={data} />
      ) : (
        <p className="py-4 text-muted-foreground">
          {isError ? "System nicht erreichbar." : "Lade System …"}
        </p>
      )}
      <PowerCard />
    </div>
  );
}

function SystemCard({ info }: { info: SystemInfo }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Zeitmaschine</CardTitle>
      </CardHeader>
      <CardContent>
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
            <dt className="py-3 text-muted-foreground">Adressen</dt>
            <dd className="min-w-0">
              {info.addresses.length === 0 && (
                <span className="block py-3">keine gefunden</span>
              )}
              {info.addresses.map((address) => {
                const url = addressUrl(address, location.port);
                return (
                  <a
                    key={address}
                    href={url}
                    className="flex min-h-11 items-center font-mono wrap-anywhere text-primary underline-offset-4 hover:underline"
                  >
                    {url}
                  </a>
                );
              })}
            </dd>
          </div>
        </dl>
      </CardContent>
    </Card>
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
        <CardTitle>Strom</CardTitle>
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
