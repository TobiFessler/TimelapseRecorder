import { cn } from "cn";
import { ChevronDown, ChevronUp } from "lucide-react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { failureText } from "@/features/recording/errors";
import {
  type SceneSummary,
  useListScenesQuery,
  useOrderScenesMutation,
} from "@/shared/api/generated";
import { moved, sceneFacts, thumbUrl } from "./format";

/**
 * The scenes in the order the display shows them. A move sends the whole
 * list, live and hidden scenes included; the new order comes back through
 * the event stream.
 */
export function ScenesPage() {
  const { data: scenes, isError } = useListScenesQuery();
  const [order, { isLoading: moving }] = useOrderScenesMutation();

  if (!scenes) {
    return (
      <p className="py-4 text-muted-foreground">
        {isError ? "Szenen nicht erreichbar." : "Lade Szenen …"}
      </p>
    );
  }
  if (scenes.length === 0) {
    return <p className="py-4 text-muted-foreground">Noch keine Szenen.</p>;
  }

  const ids = scenes.map((scene) => scene.id);
  async function move(from: number, to: number) {
    try {
      await order({ sceneOrder: { ids: moved(ids, from, to) } }).unwrap();
    } catch (error) {
      toast.error(failureText(error));
    }
  }

  return (
    <ul className="space-y-2">
      {scenes.map((scene, index) => (
        <li key={scene.id}>
          <SceneCard
            scene={scene}
            // L1: the live scene stays first; nothing moves above it.
            up={
              !scene.live && index > 0 && !scenes[index - 1].live && !moving
                ? () => move(index, index - 1)
                : undefined
            }
            down={
              !scene.live && index < scenes.length - 1 && !moving
                ? () => move(index, index + 1)
                : undefined
            }
          />
        </li>
      ))}
    </ul>
  );
}

function SceneCard({
  scene,
  up,
  down,
}: {
  scene: SceneSummary;
  up?: () => void;
  down?: () => void;
}) {
  return (
    <div className="flex items-center gap-2 rounded-xl bg-card p-2 ring-1 ring-foreground/10">
      <Link
        to={`/szenen/${encodeURIComponent(scene.id)}`}
        className="flex min-h-11 min-w-0 flex-1 items-center gap-3"
      >
        <Thumb scene={scene} />
        <span className="min-w-0 space-y-1">
          <span className="block truncate font-heading">{scene.title}</span>
          <span className="block font-mono text-xs text-muted-foreground">
            {sceneFacts(scene)}
          </span>
          {(scene.live || scene.hidden) && (
            <span className="flex gap-1">
              {scene.live && <Badge>Live</Badge>}
              {scene.hidden && <Badge variant="secondary">ausgeblendet</Badge>}
            </span>
          )}
        </span>
      </Link>
      {!scene.live && (
        <div className="flex flex-col">
          <Button
            variant="ghost"
            size="icon"
            aria-label={`„${scene.title}“ nach oben`}
            disabled={up === undefined}
            onClick={up}
          >
            <ChevronUp />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={`„${scene.title}“ nach unten`}
            disabled={down === undefined}
            onClick={down}
          >
            <ChevronDown />
          </Button>
        </div>
      )}
    </div>
  );
}

function Thumb({ scene }: { scene: SceneSummary }) {
  const box = cn(
    "aspect-video w-28 shrink-0 rounded-md bg-muted object-cover",
    scene.hidden && "opacity-50",
  );
  if (scene.thumb_index === null) return <span className={box} />;
  return (
    <img
      src={thumbUrl(scene, scene.thumb_index, 160)}
      srcSet={`${thumbUrl(scene, scene.thumb_index, 160)} 160w, ${thumbUrl(scene, scene.thumb_index, 320)} 320w`}
      sizes="7rem"
      loading="lazy"
      alt=""
      className={box}
    />
  );
}
