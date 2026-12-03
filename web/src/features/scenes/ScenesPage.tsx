import type { DragEndEvent } from "@dnd-kit/react";
import { DragDropProvider, useDragDropManager } from "@dnd-kit/react";
import { isSortable, useSortable } from "@dnd-kit/react/sortable";
import { cn } from "cn";
import { GripVertical } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { Link } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { RecorderCard } from "@/features/recording/RecorderCard";
import { type SceneSummary, useListScenesQuery } from "@/shared/api/generated";
import { PLUGINS, SENSORS } from "./dragging";
import { dropMove, listSignature, sceneFacts, thumbUrl } from "./format";
import { useMoveScene } from "./useMoveScene";

/** The recorder and its controls above the scenes they make. */
export function ScenesPage() {
  return (
    <div className="space-y-4">
      <RecorderCard />
      <SceneList />
    </div>
  );
}

function SceneList() {
  const { data: scenes, isError } = useListScenesQuery();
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
  return <SortableScenes scenes={scenes} />;
}

/**
 * The scenes in the order the display shows them, reordered by dragging a
 * card's handle. A drop sends the whole list, live and hidden scenes
 * included; the list shows the new order at once and the event stream
 * confirms it.
 */
function SortableScenes({ scenes }: { scenes: SceneSummary[] }) {
  const { move, moving } = useMoveScene(scenes);
  // L1: the live scene is first and not sortable, so the sortables count
  // from the scene after it.
  const first = scenes[0].live ? 1 : 0;

  function drop({ canceled, operation: { source } }: DragEndEvent) {
    if (canceled || !isSortable(source)) return;
    const step = dropMove(scenes, String(source.id), source.index);
    if (step) void move(step.from, step.to);
  }

  return (
    <DragDropProvider sensors={SENSORS} plugins={PLUGINS} onDragEnd={drop}>
      <CancelOnChange signature={listSignature(scenes)} />
      <ul className="space-y-2">
        {scenes.map((scene, index) =>
          scene.live ? (
            <li key={scene.id}>
              <SceneCard scene={scene} />
            </li>
          ) : (
            <SortableScene
              key={scene.id}
              scene={scene}
              index={index - first}
              first={first}
              disabled={moving}
            />
          ),
        )}
      </ul>
    </DragDropProvider>
  );
}

/**
 * Cancels a drag when the list changes under it, e.g. a recording started
 * on another phone: dnd-kit puts the cards back, and nothing is sent for
 * a list the user did not see.
 */
function CancelOnChange({ signature }: { signature: string }) {
  const manager = useDragDropManager();
  useEffect(() => {
    if (manager && !manager.dragOperation.status.idle) {
      manager.actions.stop({ canceled: true });
    }
  }, [manager, signature]);
  return null;
}

function SortableScene({
  scene,
  index,
  first,
  disabled,
}: {
  scene: SceneSummary;
  index: number;
  /** Where the sortables start in the whole list, for the announcements. */
  first: number;
  disabled: boolean;
}) {
  const { ref, handleRef, isDragging } = useSortable({
    id: scene.id,
    index,
    disabled,
    data: { title: scene.title, first },
  });
  return (
    <li ref={ref} className={cn(isDragging && "relative z-10 shadow-lg")}>
      <SceneCard
        scene={scene}
        handle={
          <Button
            ref={handleRef}
            type="button"
            variant="ghost"
            size="icon"
            aria-label={`„${scene.title}“ verschieben`}
            aria-roledescription="Ziehgriff"
            aria-disabled={disabled}
            // Only the handle keeps the browser from scrolling, so a drag
            // starts at once; the rest of the card scrolls the list.
            className="cursor-grab touch-none aria-disabled:opacity-50"
          >
            <GripVertical />
          </Button>
        }
      />
    </li>
  );
}

/** A link to the scene's page; the drag handle sits beside it, not in it. */
function SceneCard({
  scene,
  handle,
}: {
  scene: SceneSummary;
  handle?: ReactNode;
}) {
  return (
    <div className="flex items-center gap-2 rounded-xl bg-card p-2 ring-1 ring-foreground/10">
      <Link
        to={`/szenen/${encodeURIComponent(scene.id)}`}
        className="flex min-h-11 min-w-0 flex-1 items-center gap-3 rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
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
      {handle}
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
