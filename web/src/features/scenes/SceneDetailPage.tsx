import { ChevronLeft } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { Link, useParams } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { type FieldErrors, submitted } from "@/features/recording/errors";
import { TitleField } from "@/features/recording/fields";
import {
  type SceneChange,
  type SceneSummary,
  useChangeSceneMutation,
  useListScenesQuery,
} from "@/shared/api/generated";
import { sceneFacts } from "./format";

const DESCRIPTION_MAX = 300;

export function SceneDetailPage() {
  const { id } = useParams();
  const { scene, isLoading } = useListScenesQuery(undefined, {
    selectFromResult: ({ data, isLoading }) => ({
      scene: data?.find((candidate) => candidate.id === id),
      isLoading,
    }),
  });
  return (
    <section className="space-y-4">
      <Button variant="ghost" asChild className="-ml-3">
        <Link to="/szenen">
          <ChevronLeft />
          Szenen
        </Link>
      </Button>
      {scene ? (
        // A fresh form per scene; later changes from other phones reach the
        // fields not edited here and leave what is being typed alone.
        <SceneForm key={scene.id} scene={scene} />
      ) : (
        <p className="text-muted-foreground">
          {isLoading ? "Lade Szene …" : "Diese Szene gibt es nicht."}
        </p>
      )}
    </section>
  );
}

function fieldsOf(scene: SceneSummary) {
  return {
    title: scene.title,
    description: scene.description ?? "",
    hidden: scene.hidden,
  };
}

function SceneForm({ scene }: { scene: SceneSummary }) {
  const live = fieldsOf(scene);
  // The scene as last seen in the list; compared with live, not with
  // saved, so a save of our own does not count as a change from elsewhere.
  const [seen, setSeen] = useState(live);
  // What this phone last loaded or saved: only fields edited since are
  // sent, so a change another phone made to the others survives.
  const [saved, setSaved] = useState(live);
  const [title, setTitle] = useState(live.title);
  const [description, setDescription] = useState(live.description);
  const [shown, setShown] = useState(!live.hidden);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [change, { isLoading }] = useChangeSceneMutation();
  const descriptionId = useId();
  const switchId = useId();

  // Another phone changed the scene: fields not edited here follow it.
  if (
    live.title !== seen.title ||
    live.description !== seen.description ||
    live.hidden !== seen.hidden
  ) {
    setSeen(live);
    setSaved(live);
    if (title === saved.title) setTitle(live.title);
    if (description === saved.description) setDescription(live.description);
    if (shown === !saved.hidden) setShown(!live.hidden);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const edited = { title, description, hidden: !shown };
    const sceneChange: SceneChange = {};
    if (edited.title !== saved.title) sceneChange.title = edited.title;
    if (edited.description !== saved.description)
      sceneChange.description = edited.description;
    if (edited.hidden !== saved.hidden) sceneChange.hidden = edited.hidden;
    if (Object.keys(sceneChange).length === 0) {
      setErrors({});
      toast.info("Nichts geändert.");
      return;
    }
    const request = change({ sceneId: scene.id, sceneChange });
    if (!(await submitted(request, setErrors))) return;
    setSaved(edited);
    setErrors({});
    toast.success("Gespeichert.");
  }

  return (
    <form onSubmit={save} noValidate className="space-y-4">
      <header className="space-y-1">
        <h2 className="font-heading text-lg">{scene.title}</h2>
        <p className="font-mono text-xs text-muted-foreground">
          {sceneFacts(scene)}
        </p>
        <p className="font-mono text-xs break-all text-muted-foreground">
          {scene.id}
        </p>
      </header>
      <TitleField value={title} onChange={setTitle} error={errors.title} />
      <div className="space-y-2">
        <Label htmlFor={descriptionId}>Beschreibung</Label>
        <Textarea
          id={descriptionId}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          maxLength={DESCRIPTION_MAX}
          aria-invalid={errors.description !== undefined}
          aria-describedby={
            errors.description === undefined
              ? undefined
              : `${descriptionId}-error`
          }
        />
        {errors.description !== undefined && (
          <p id={`${descriptionId}-error`} className="text-sm text-destructive">
            {errors.description}
          </p>
        )}
      </div>
      {/* The whole row toggles: a 44 px target for the small switch. */}
      <Label
        htmlFor={switchId}
        className="flex min-h-11 items-center justify-between gap-4"
      >
        <span>
          In der Wiedergabe zeigen
          {scene.live && (
            <span className="block text-xs text-muted-foreground">
              Ausgeblendet nimmt die Live-Szene trotzdem weiter auf.
            </span>
          )}
        </span>
        <Switch id={switchId} checked={shown} onCheckedChange={setShown} />
      </Label>
      <Button type="submit" disabled={isLoading} className="w-full">
        Speichern
      </Button>
    </form>
  );
}
