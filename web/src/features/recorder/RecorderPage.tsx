import { RecordingPanel } from "@/features/recording/RecordingPanel";
import { Appear } from "@/shared/motion/Appear";
import { LivePicture } from "./LivePicture";

/**
 * The recorder: the live picture for aiming the camera, the recording as
 * it runs with everything that can be done with it, or a new one.
 */
export function RecorderPage() {
  return (
    <div className="space-y-4">
      <Appear index={0}>
        <LivePicture />
      </Appear>
      <Appear index={1}>
        <RecordingPanel />
      </Appear>
    </div>
  );
}
