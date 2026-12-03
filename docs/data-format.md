# Zeitmaschine data format

The on-disk contract between the player, the recorder and the migrations.
`src/zeitmaschine/scenes.py` is the only code that reads or writes it; use
its writers instead of writing files by hand. Format version: **1**.

The data must survive power cuts and code updates, so the format is plain
text, append-only where it grows, and tolerant of a half-written last line.

## Layout

```
<data_dir>/                 default ~/zeitmaschine-data, outside the code
  VERSION                   format version, one integer: 1
  scenes/
    <slug>/                 one folder per scene; the slug is the scene id
      scene.toml            title and settings
      frames.csv            one line per frame, append-only
      000000.jpg            frames as recorded (<index:06d>.jpg)
      000001.jpg
      ...
```

## `VERSION`

One integer and a newline. Data migrations (step 4.2) read it, apply
the pending migrations in order and write the new number after each one.

## `scene.toml`

```toml
title = "Aufbau der Bühne"
description = "Live von der Kamera am Eingang"
order = 1
live = true
interval_s = 10.0
crop = { left = 0, top = 15, right = 0, bottom = 0 }
start_wall = "2026-07-01T12:00:00+02:00"
```

| Key | Type | Required | Meaning |
| --- | ---- | -------- | ------- |
| `title` | string | yes | Shown on the preview card (S6) |
| `description` | string | no | Short text under the title (S6) |
| `order` | integer | no | Position in the scene list, see Ordering |
| `live` | bool | yes | The recorder captures into this scene (L1) |
| `interval_s` | float | yes | Capture interval in seconds, positive |
| `crop` | inline table | no | Insets in pixels cut off each edge (`left`, `top`, `right`, `bottom`; missing sides are 0) |
| `start_wall` | string or TOML datetime | no | ISO 8601 wall time of the recording start, only when it was confirmed by network time (L9) |

Integers are accepted for `interval_s`. Unknown keys are ignored. An
optional key with a bad value (wrong type, negative crop inset, a time that
is not a valid date or out of range) is ignored with a warning and the scene
loads without it. A missing or bad required key makes the scene unloadable
(S10).

## `frames.csv`

```
index,file,elapsed_s,wall,wall_confirmed,gap_before
0,000000.jpg,0.0,2026-07-01T12:00:00+02:00,1,0
1,000001.jpg,10.0,2026-07-01T12:00:10+02:00,1,0
2,000002.jpg,3610.0,,0,1
```

UTF-8, CSV as Python's `csv` module writes it, lines end in `\n`. The first
line is the header; then one line per frame, in recording order.

| Column | Content |
| ------ | ------- |
| `index` | Integer, the number in the JPEG's file name |
| `file` | File name of the JPEG inside the scene folder (a plain name, no path) |
| `elapsed_s` | Seconds since the recording start (float), empty when unknown. Never decreases within a scene (L8) |
| `wall` | Wall time of the capture, ISO 8601 with the local UTC offset, empty when unknown |
| `wall_confirmed` | `1` if the clock was confirmed by network time when the frame was taken, else `0`. Only confirmed wall times are shown (L9, O6) |
| `gap_before` | `1` if frames are missing before this one: the recorder restarted, or more than two intervals passed since the last frame of the same run (L8), else `0` |

A frame's index for the player is its position among the loaded lines, not
the `index` column.

## Write order

All writes go through `scenes.py`:

- `scene.toml` and `VERSION` are replaced atomically: write a uniquely
  named temp file in the same folder, flush, fsync, rename over the target,
  fsync the folder.
- `frames.csv` is created once and never rewritten: the header goes into a
  temp file in the scene folder (flush, fsync), which is then hard-linked
  as `frames.csv`, so it never appears without its whole header and never
  replaces an existing file; then the folder is fsynced. So the data folder
  must be on a POSIX file system with hard links, such as ext4 on the SD
  card (the default); FAT and exFAT have none, and `create_frames_file()`
  then fails with a `SceneError` that says so.
- A frame line is appended, flushed and fsynced. If the file does not end in
  a newline (a line cut by a power cut), the writer ends that line first, so
  the new line stays whole. If the file is empty (left so by an older
  writer), the header is written first. A file name that is not a plain
  name, or contains a newline, is refused.
- The recorder (step 3.2) writes each JPEG first: temp file, fsync, rename;
  only then appends its line. So a line never points to a missing or
  half-written JPEG, and a JPEG without a line is an orphan that is ignored.
- The recorder takes the index of a new frame from `next_index()`, never
  from the frames the reader shows: a power cut can leave a complete last
  line without its newline, which the reader does not see, and its JPEG
  then looks like an orphan. `next_index()` counts that line and every
  `<index>.jpg` in the folder; an index above 999999999 is taken as
  corrupt and ignored with a warning, so it cannot make every later file
  name longer. The recorder must never rename over an existing file.
- `scene import-frames` (step 3.4) writes a scene that is not live from a
  folder of stills in the same order, except that each JPEG is hard-linked
  from its source straight under its final name (copied through a temp
  file only where the link fails). Such a frame shares its inode with the
  source, so no writer may ever open a frame file for writing again; the
  recorder only creates new files under new indices. Its lines have
  `elapsed_s` = the still's position among the folder's JPEG names ×
  `interval_s`, an empty `wall` and `wall_confirmed` 0.

## Reading and tolerance

- A last line without a newline is not read; it is picked up once the
  writer completes it. A complete line that does not parse, or whose wall
  time is out of range, is skipped with a log line. Neither raises.
- A line whose JPEG does not exist is dropped when the scene is loaded; the
  count is logged. The loader reads `frames.csv` first and then lists the
  folder once (instead of a stat per frame), so a frame appended in between
  still finds its JPEG.
- The live scene is followed with a cheap stat of `frames.csv` and
  `scene.toml`: when `frames.csv` only grew and the last line read still
  sits where reading stopped, only the bytes after it are read; otherwise
  (shrunk, replaced, rewritten in place) it is read again in full.
- A scene folder that cannot be loaded (missing or invalid `scene.toml`,
  `frames.csv` header without the six columns) is skipped with a log line;
  the other scenes load as usual (S10). Folders whose name starts with a
  dot are not scenes. If `scenes/` cannot be listed, the scenes loaded so
  far stay and a warning is logged.
- A scene without any readable frame is left out (S10), except the live
  scene: it is listed with 0 frames and the player skips it until frames
  arrive (L7).
- Time since the recording start (the day in O6, the duration in S6): when
  a frame's `wall` is confirmed and the scene has a `start_wall`, it is
  `wall` − `start_wall`, else `elapsed_s`. After a restart with an
  unconfirmed clock `elapsed_s` lags behind (L8).

## Ordering

The scene list is sorted by (L1):

1. the live scene first;
2. `order`, ascending; scenes without `order` after those with one;
3. start time: `start_wall`, else the wall time of the first frame; scenes
   without either after those with one;
4. the slug.

Ordering and the choice of the live scene below use wall times whether
they are confirmed or not; which times are shown is decided elsewhere (L9,
O6).

## One live scene

At most one scene is live (L1). If several have `live = true`, the one
whose `frames.csv` changed last stays live (a missing `frames.csv` counts as
oldest); of equal times, the slug first in order. Recorder and player choose
alike. The others are treated as not live, and a warning is logged. A live
scene without `frames.csv` gets one from the recorder.

## `recorder-status.json`

The recorder (step 3.2) keeps `<data_dir>/recorder-status.json` up to date
for the service screen (E6) and the live check (L6). It is replaced
atomically (temp file, rename) whenever its content changes, and at least
every 60 s unchanged, but not fsynced: it describes the moment, and the
recorder writes it anew after a restart. So after a power cut it can also
be empty or not valid JSON; readers must treat that like a missing file.
Readers must expect it missing, stale or from an older recorder, and
ignore unknown keys. Only a clean exit writes `stopped`; after a crash or
a hang the last state stays. So the service screen takes a file whose
mtime is more than 180 s (three rewrites) behind the system clock as
stale and says the recorder does not report; both sides are the one
system clock, so it need not be confirmed.

```json
{
  "state": "recording",
  "live_scene": "aufbau-der-buehne",
  "interval_s": 30.0,
  "last_capture_wall": "2026-07-01T12:00:30+02:00",
  "last_capture_wall_confirmed": true,
  "last_capture_index": 1,
  "last_error": "camera: camera 0 did not open (v4l2)",
  "last_error_wall": "2026-07-01T11:58:02+02:00",
  "free_disk_mb": 41230,
  "camera_backend": "v4l2",
  "camera_width": 1920,
  "camera_height": 1080
}
```

| Key | Content |
| --- | ------- |
| `state` | `recording`, `no_live_scene`, `disk_low` (free space below `[recorder] min_free_mb`), `disk_error` (free space could not be read; retried each interval), `camera_error` (retried with backoff up to 60 s), `write_error`, `error` (an unforeseen error, logged with its traceback; retried after 1, 2, 4 s, then every 5 s), `stopped` (the service ended); `null` before the first step |
| `live_scene` | Slug of the scene the recorder captures into, `null` without one |
| `interval_s` | That scene's capture interval; one below 1 s is raised to 1 s, one above 86400 s (a day) lowered to 86400 s |
| `last_capture_wall` | System clock at the last stored frame, ISO 8601 with offset; trustworthy only with `last_capture_wall_confirmed` (L9) |
| `last_capture_wall_confirmed` | Whether network time confirmed that clock |
| `last_capture_index` | `index` of the last stored frame; changes with every frame, so a reader can time the age of the newest frame on its own monotonic clock, without trusting either wall clock |
| `last_error`, `last_error_wall` | Text and wall time of the latest problem; kept after it is resolved |
| `free_disk_mb` | Free space on the data file system at the last check, in MiB |
| `camera_backend`, `camera_width`, `camera_height` | OpenCV backend (`v4l2`, `avfoundation`) and the resolution the camera delivers |

Values not known yet are `null`.

The three `last_capture_*` keys describe a frame of `live_scene`: they are
`null` again whenever the recorder takes up another live scene, until its
first frame there.

The player takes the live scene as live (L6) while its newest frame is
younger than `live_frisch_intervalle` × the scene's `interval_s`, bounded
to 1 s … 86400 s as the recorder bounds it. It times that age on its own
monotonic clock from when it first sees the scene's frame count grow or
`last_capture_index` change (counted only while `live_scene` names the
scene); until then it takes the system time minus the mtime of
`frames.csv`.

## Compatibility

- A `VERSION` that is missing, not a number or not 1 is logged as a warning
  and the data is loaded anyway.
- **Rule for future format changes:** data written by version N must stay
  readable by the player of version N−1, because a code rollback does not
  roll back data migrations. So a change may add keys to `scene.toml` and
  add columns to `frames.csv` (readers find columns by header name and
  ignore unknown keys and columns), but must not rename, remove or change
  the meaning of existing ones.

## Demo data

`poetry run python tools/make_demo_scenes.py <data_dir>` writes `VERSION`
and three generated scenes (live, long, short) with the three kinds of time
info. It refuses to write into a `scenes/` folder that is not empty.
