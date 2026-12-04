import { Check, Pencil, Plus, Square } from "lucide-react";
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
import {
  type RecorderStatus,
  useChangeIntervalMutation,
  useStartRecordingMutation,
  useStopRecordingMutation,
} from "@/shared/api/generated";
import { type FieldErrors, failureText, submitted } from "./errors";
import { FormSheet, IntervalField, TitleField } from "./fields";
import {
  type IntervalInput,
  PRESETS,
  formatInterval,
  fromSeconds,
  toSeconds,
} from "./interval";

// The new state reaches the page through the event stream, which the
// server updates before it answers.

/** Start and stop the live scene; retiming sits at the interval itself. */
export function RecordingControls({ recorder }: { recorder: RecorderStatus }) {
  const title = recorder.live_scene_title;
  // Two equal columns where both labels fit on one line; on a narrower
  // phone each button takes a line of its own rather than clip its label.
  // Alone, the start button takes the whole row.
  return (
    <div className="flex flex-wrap gap-2 *:flex-1">
      <NewRecordingSheet liveTitle={title} />
      {title !== null && <StopDialog title={title} />}
    </div>
  );
}

function NewRecordingSheet({ liveTitle }: { liveTitle: string | null }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  // 30 s, the recorder's default.
  const [interval, setIntervalInput] = useState<IntervalInput>(PRESETS[1]);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [start, { isLoading }] = useStartRecordingMutation();

  async function submit() {
    const request = start({
      newRecording: { title, interval_s: toSeconds(interval) },
    });
    if (!(await submitted(request, setErrors))) return;
    toast.success(`Aufnahme „${title.trim()}“ läuft.`);
    setOpen(false);
    setTitle("");
    setErrors({});
  }

  return (
    <FormSheet
      trigger={
        <Button>
          <Plus data-icon="inline-start" />
          Neue Aufnahme
        </Button>
      }
      title="Neue Aufnahme"
      description={
        liveTitle === null
          ? "Die Kamera nimmt ab jetzt in eine neue Szene auf."
          : `Die laufende Aufnahme „${liveTitle}“ wird dabei beendet.`
      }
      submitLabel="Aufnahme starten"
      submitIcon={Plus}
      busy={isLoading}
      open={open}
      onOpenChange={setOpen}
      onSubmit={submit}
    >
      <TitleField value={title} onChange={setTitle} error={errors.title} />
      <IntervalField
        value={interval}
        onChange={setIntervalInput}
        error={errors.interval_s}
      />
    </FormSheet>
  );
}

/** Retime the live scene: a pencil next to its interval. */
export function IntervalSheet({ intervalS }: { intervalS: number }) {
  const [open, setOpen] = useState(false);
  const [interval, setIntervalInput] = useState(() => fromSeconds(intervalS));
  const [errors, setErrors] = useState<FieldErrors>({});
  const [change, { isLoading }] = useChangeIntervalMutation();

  function openChange(next: boolean) {
    // Starts from the interval as it is now, not as it was last opened.
    if (next) {
      setIntervalInput(fromSeconds(intervalS));
      setErrors({});
    }
    setOpen(next);
  }

  async function submit() {
    const seconds = toSeconds(interval);
    const request = change({ intervalChange: { interval_s: seconds } });
    if (!(await submitted(request, setErrors))) return;
    toast.success(`Intervall jetzt ${formatInterval(seconds)}.`);
    setOpen(false);
  }

  return (
    <FormSheet
      trigger={
        <Button variant="ghost" size="icon" aria-label="Intervall ändern">
          <Pencil />
        </Button>
      }
      title="Intervall ändern"
      description={`Bisher ${formatInterval(intervalS)}. Der neue Abstand gilt nach dem nächsten Bild.`}
      submitLabel="Übernehmen"
      submitIcon={Check}
      busy={isLoading}
      open={open}
      onOpenChange={openChange}
      onSubmit={submit}
    >
      <IntervalField
        value={interval}
        onChange={setIntervalInput}
        error={errors.interval_s}
      />
    </FormSheet>
  );
}

/** Stopping is not undone in P1, so it asks first (decision 16). */
function StopDialog({ title }: { title: string }) {
  const [stop] = useStopRecordingMutation();

  async function confirm() {
    try {
      // An empty ending keeps title, description and visibility.
      await stop({ body: {} }).unwrap();
      toast.success(`Aufnahme „${title}“ beendet.`);
    } catch (error) {
      toast.error(failureText(error));
    }
  }

  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="destructive">
          <Square data-icon="inline-start" />
          Aufnahme beenden
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Aufnahme beenden?</AlertDialogTitle>
          <AlertDialogDescription>
            „{title}“ nimmt danach keine Bilder mehr auf. Die Szene bleibt
            erhalten, weiter aufnehmen lässt sie sich aber nicht.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Abbrechen</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={confirm}>
            <Square data-icon="inline-start" />
            Beenden
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
