import { cn } from "cn";
import { ChevronDown, Eye, EyeOff, Wifi } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { FieldError } from "@/features/recording/fields";
import { type FieldErrors, submitted } from "@/features/recording/errors";
import { TONES } from "@/features/status/tones";
import {
  type SystemInfo,
  useJoinWlanMutation,
  useListWlanNetworksQuery,
} from "@/shared/api/generated";
import { addressUrl } from "./address";
import { HOTSPOT_SSID, joinNotice, passwordProblem, ssidProblem } from "./join";

/**
 * Joins the Zeitmaschine to another WLAN (E8). The phone types the
 * password; the hotspot goes down for the switch, and comes back if the
 * network is not joined. What happens next is said before the switch,
 * since the page loses its connection with it. Shut until opened, like the
 * player card, but open while there is news of the last switch: the page
 * promises to say why it failed.
 */
export function WlanCard({ info }: { info: SystemInfo }) {
  const [join] = useJoinWlanMutation();
  // The hotspot hardly scans: the list may be empty, the name typed.
  const { data } = useListWlanNetworksQuery();
  const [ssid, setSsid] = useState("");
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState(false);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [asking, setAsking] = useState(false);
  // Set on the tap, stays set once sent: the page goes offline anyway.
  const [pending, setPending] = useState(false);
  const [sent, setSent] = useState<string | null>(null);
  const ssidId = useId();
  const passwordId = useId();
  const url = info.local_name
    ? addressUrl(info.local_name, location.port)
    : null;
  const notice = info.wlan.join ? joinNotice(info.wlan.join) : null;
  const networks = data?.networks ?? [];

  function check(event: FormEvent) {
    event.preventDefault();
    const found: FieldErrors = {};
    const ssidError = ssidProblem(ssid);
    const passwordError = passwordProblem(password);
    if (ssidError) found.ssid = ssidError;
    if (passwordError) found.password = passwordError;
    setErrors(found);
    if (Object.keys(found).length === 0) setAsking(true);
  }

  async function send() {
    setAsking(false);
    setPending(true);
    const done = await submitted(
      join({ wlanJoinRequest: { ssid, password } }),
      setErrors,
    );
    if (done) {
      setPassword("");
      setSent(ssid);
    } else {
      setPending(false);
    }
  }

  return (
    <Collapsible asChild defaultOpen={notice !== null}>
      <Card className="gap-0">
        <CardHeader>
          <CollapsibleTrigger className="group -m-2 flex items-center justify-between gap-3 rounded-lg p-2 text-left">
            <span className="grid gap-1">
              <CardTitle>WLAN wechseln</CardTitle>
              <CardDescription>
                Die Zeitmaschine mit einem anderen WLAN verbinden.
              </CardDescription>
            </span>
            <ChevronDown
              aria-hidden
              className="size-5 shrink-0 text-muted-foreground transition-transform duration-200 group-data-[state=open]:rotate-180 motion-reduce:transition-none"
            />
          </CollapsibleTrigger>
        </CardHeader>
        <CollapsibleContent>
          <CardContent className="space-y-3 pt-4">
            {notice && sent === null && (
              <p
                role="status"
                className={cn("rounded-md p-2", TONES[notice.tone])}
              >
                {notice.text}
              </p>
            )}
            {sent !== null ? (
              <div
                role="status"
                className="space-y-2 rounded-md bg-primary/15 p-3"
              >
                <p className="font-medium text-primary">
                  Wechsel ins WLAN „{sent}“ gestartet.
                </p>
                <Next ssid={sent} url={url} />
              </div>
            ) : (
              <form className="space-y-3" onSubmit={check} noValidate>
                {networks.length > 0 && (
                  <div className="flex flex-wrap gap-2">
                    {networks.map((network) => (
                      <Button
                        key={network.ssid}
                        type="button"
                        variant={network.ssid === ssid ? "default" : "outline"}
                        size="sm"
                        onClick={() => setSsid(network.ssid)}
                      >
                        <Wifi aria-hidden />
                        {network.ssid}
                      </Button>
                    ))}
                  </div>
                )}
                <div className="space-y-2">
                  <Label htmlFor={ssidId}>Name (SSID)</Label>
                  <Input
                    id={ssidId}
                    value={ssid}
                    onChange={(event) => setSsid(event.target.value)}
                    name="wlan-ssid"
                    autoComplete="off"
                    autoCapitalize="none"
                    autoCorrect="off"
                    spellCheck={false}
                    aria-invalid={errors.ssid !== undefined}
                    aria-describedby={
                      errors.ssid === undefined ? undefined : `${ssidId}-error`
                    }
                  />
                  <FieldError id={`${ssidId}-error`} text={errors.ssid} />
                </div>
                <div className="space-y-2">
                  <Label htmlFor={passwordId}>Passwort</Label>
                  <div className="flex gap-2">
                    <Input
                      id={passwordId}
                      type={shown ? "text" : "password"}
                      value={password}
                      onChange={(event) => setPassword(event.target.value)}
                      name="wlan-password"
                      autoComplete="off"
                      autoCapitalize="none"
                      autoCorrect="off"
                      spellCheck={false}
                      placeholder="leer für ein offenes WLAN"
                      aria-invalid={errors.password !== undefined}
                      aria-describedby={
                        errors.password === undefined
                          ? undefined
                          : `${passwordId}-error`
                      }
                    />
                    <Button
                      type="button"
                      variant="outline"
                      size="icon"
                      className="size-11 shrink-0"
                      aria-label={
                        shown ? "Passwort verbergen" : "Passwort zeigen"
                      }
                      onClick={() => setShown(!shown)}
                    >
                      {shown ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
                    </Button>
                  </div>
                  <FieldError
                    id={`${passwordId}-error`}
                    text={errors.password}
                  />
                </div>
                <Button type="submit" className="w-full" disabled={pending}>
                  Verbinden
                </Button>
              </form>
            )}
            <AlertDialog open={asking} onOpenChange={setAsking}>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>
                    Ins WLAN „{ssid}“ wechseln?
                  </AlertDialogTitle>
                  <AlertDialogDescription asChild>
                    <div className="space-y-2">
                      <p>
                        In wenigen Sekunden trennt sich die Zeitmaschine vom
                        jetzigen WLAN, diese Seite verliert die Verbindung.
                      </p>
                      <Next ssid={ssid} url={url} />
                    </div>
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>Abbrechen</AlertDialogCancel>
                  <AlertDialogAction disabled={pending} onClick={send}>
                    Jetzt wechseln
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          </CardContent>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}

/** Where to find the Zeitmaschine after the switch, either way. */
function Next({ ssid, url }: { ssid: string; url: string | null }) {
  return (
    <>
      <p>
        Klappt es, ist sie im WLAN „{ssid}“ erreichbar
        {url ? (
          <>
            {" "}
            unter{" "}
            <a href={url} className="font-mono wrap-anywhere underline">
              {url}
            </a>
          </>
        ) : (
          " unter der Adresse, die der Servicemodus zeigt"
        )}
        : Handy ins selbe WLAN holen.
      </p>
      <p>
        Klappt es nicht, ist nach etwa einer Minute der Hotspot „{HOTSPOT_SSID}“
        wieder da. Handy wieder mit ihm verbinden; diese Seite sagt dann, woran
        es lag.
      </p>
    </>
  );
}
