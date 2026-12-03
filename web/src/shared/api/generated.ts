import { baseApi as api } from "./baseApi";
const injectedRtkApi = api.injectEndpoints({
  endpoints: (build) => ({
    getStatus: build.query<GetStatusApiResponse, GetStatusApiArg>({
      query: () => ({ url: `/api/status` }),
    }),
    startRecording: build.mutation<
      StartRecordingApiResponse,
      StartRecordingApiArg
    >({
      query: (queryArg) => ({
        url: `/api/recording`,
        method: "POST",
        body: queryArg.newRecording,
      }),
    }),
    changeInterval: build.mutation<
      ChangeIntervalApiResponse,
      ChangeIntervalApiArg
    >({
      query: (queryArg) => ({
        url: `/api/recording`,
        method: "PATCH",
        body: queryArg.intervalChange,
      }),
    }),
    stopRecording: build.mutation<
      StopRecordingApiResponse,
      StopRecordingApiArg
    >({
      query: () => ({ url: `/api/recording/stop`, method: "POST" }),
    }),
    listScenes: build.query<ListScenesApiResponse, ListScenesApiArg>({
      query: () => ({ url: `/api/scenes` }),
    }),
    orderScenes: build.mutation<OrderScenesApiResponse, OrderScenesApiArg>({
      query: (queryArg) => ({
        url: `/api/scenes/order`,
        method: "PUT",
        body: queryArg.sceneOrder,
      }),
    }),
    changeScene: build.mutation<ChangeSceneApiResponse, ChangeSceneApiArg>({
      query: (queryArg) => ({
        url: `/api/scenes/${queryArg.sceneId}`,
        method: "PATCH",
        body: queryArg.sceneChange,
      }),
    }),
    getHealth: build.query<GetHealthApiResponse, GetHealthApiArg>({
      query: () => ({ url: `/api/health` }),
    }),
  }),
  overrideExisting: false,
});
export { injectedRtkApi as api };
export type GetStatusApiResponse = /** status 200 Successful Response */ Status;
export type GetStatusApiArg = void;
export type StartRecordingApiResponse =
  /** status 200 Successful Response */ Recording;
export type StartRecordingApiArg = {
  newRecording: NewRecording;
};
export type ChangeIntervalApiResponse =
  /** status 200 Successful Response */ Recording;
export type ChangeIntervalApiArg = {
  intervalChange: IntervalChange;
};
export type StopRecordingApiResponse =
  /** status 200 Successful Response */ Recording;
export type StopRecordingApiArg = void;
export type ListScenesApiResponse =
  /** status 200 Successful Response */ SceneSummary[];
export type ListScenesApiArg = void;
export type OrderScenesApiResponse = unknown;
export type OrderScenesApiArg = {
  sceneOrder: SceneOrder;
};
export type ChangeSceneApiResponse = unknown;
export type ChangeSceneApiArg = {
  sceneId: string;
  sceneChange: SceneChange;
};
export type GetHealthApiResponse = /** status 200 Successful Response */ Health;
export type GetHealthApiArg = void;
export type RecorderStatus = {
  /** recording, no_live_scene, disk_low, disk_error, camera_error, write_error, error or stopped; null without a readable status file or before the recorder's first step */
  state: string | null;
  /** The status file is readable and was rewritten within the last 180 s; false means the recorder hangs or does not run */
  reporting: boolean;
  live_scene_id: string | null;
  live_scene_title: string | null;
  /** The live scene's capture interval, bounded to 1 s … 1 day */
  interval_s: number | null;
  /** Seconds since the last stored frame */
  last_capture_age_s: number | null;
  /** The latest problem, kept after it is resolved */
  last_error: string | null;
  last_error_at: string | null;
  camera_width: number | null;
  camera_height: number | null;
};
export type DiskStatus = {
  /** Free MiB; null if unreadable */
  free_mb: number | null;
  /** The recorder stops capturing below this */
  min_free_mb: number;
  /** Days of recording left at the live scene's rate; null without a live scene, with fewer than 2 frames or with empty frames */
  forecast_days: number | null;
};
export type Throttled = {
  under_voltage: boolean;
  freq_capped: boolean;
  throttled: boolean;
  soft_temp_limit: boolean;
  under_voltage_occurred: boolean;
  freq_capped_occurred: boolean;
  throttled_occurred: boolean;
  soft_temp_limit_occurred: boolean;
};
export type SystemStatus = {
  cpu_temperature_c: number | null;
  throttled: Throttled | null;
  uptime_s: number | null;
  /** Package version and git commit */
  version: string;
};
export type PlayerStatus = {
  /** Seconds since the player's last heartbeat (every 5 s); null without a readable heartbeat */
  heartbeat_age_s: number | null;
};
export type Status = {
  recorder: RecorderStatus;
  disk: DiskStatus;
  system: SystemStatus;
  player: PlayerStatus;
};
export type Recording = {
  id: string;
};
export type ValidationError = {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: any;
  ctx?: object;
};
export type HttpValidationError = {
  detail?: ValidationError[];
};
export type NewRecording = {
  title: string;
  interval_s: number;
};
export type IntervalChange = {
  interval_s: number;
};
export type SceneSummary = {
  /** The folder name (slug) */
  id: string;
  title: string;
  description: string | null;
  /** Position set by the last reordering; the live scene comes first whatever it says (L1) */
  order: number | null;
  live: boolean;
  /** The live scene's newest frame is recent (L6) */
  live_fresh: boolean;
  /** Left out of the player's show (S11) */
  hidden: boolean;
  frame_count: number;
  /** Recorded time from first to last frame; null without time stamps */
  real_duration_s: number | null;
  first_wall: string | null;
  /** first_wall was taken on a confirmed clock */
  first_wall_confirmed: boolean;
  last_wall: string | null;
  last_wall_confirmed: boolean;
  /** The frame to show as the thumbnail (the newest); null without frames */
  thumb_index: number | null;
};
export type SceneOrder = {
  ids: string[];
};
export type SceneChange = {
  title?: string;
  description?: string | null;
  hidden?: boolean;
};
export type Health = {
  ok: boolean;
};
export const {
  useGetStatusQuery,
  useStartRecordingMutation,
  useChangeIntervalMutation,
  useStopRecordingMutation,
  useListScenesQuery,
  useOrderScenesMutation,
  useChangeSceneMutation,
  useGetHealthQuery,
} = injectedRtkApi;
