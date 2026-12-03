# Erster Lauf auf dem Pi – Checkliste

Was nur auf dem echten Pi geprüft werden kann. Jeder Punkt bekommt ein
Ergebnis (`ok`, `Fehler: …` oder die Messwerte). Befehle laufen als
`xstage` in `~/TimelapseRecorder`, wenn nicht anders gesagt. Anleitung zu
allem: [README](../README.md).

## 0. Kartenwechsel

- [ ] Alte SD-Karte am Mac sichern (Image) und danach nicht mehr
      beschreiben. Sie ist der Rückweg und die Quelle der alten Projekte.
- [ ] Auf der alten Karte nachsehen und notieren (per SSH oder Terminal):
  - [ ] `git -C ~/TimelapseRecorder remote -v`: Welches Repository
        verfolgt der Pi (`andreaheilrath/TimelapseRecorder` oder der Fork
        `xstageproject/TimelapseRecorder`)? Ergebnis: _offen_
  - [ ] `cat /etc/xdg/autostart/timelapse.desktop`: alter Autostart
        vorhanden? Ergebnis: _offen_
  - [ ] `grep -n gpio-key /boot/firmware/config.txt`: alte Tastenzeilen.
        Ergebnis: _offen_
- [ ] Alte Projekte auf einen exFAT-Stick kopieren (README, „Alte Bilder
      per USB-Stick übernehmen“).
- [ ] Neue Karte flashen: Raspberry Pi OS 64-bit Trixie (Desktop), Benutzer
      `xstage`, Hostname, SSH, WLAN, Zeitzone `Europe/Berlin`.
- [ ] `git clone`, `./zm install --dry-run`, `./zm install`, `sudo reboot`.
- [ ] `./zm status`: `origin` ist das Repository, das der Pi verfolgen soll.
      Ist es ein Fork: vor jedem `./zm update` auf GitHub synchronisieren.

## A. Am Pi 3 prüfbar

### Installation

- [ ] `./zm install` auf der frischen Karte: Preflight-Zeile `preflight ok`,
      keine Warnung außer erwarteten. Zweiter Lauf ändert nichts.
- [ ] Auf einer Bookworm- oder 32-bit-Karte (falls zur Hand): eine Zeile,
      nichts geändert.
- [ ] `mv -T` und `sha256sum` (coreutils) sind da: `zm` braucht sie für die
      venvs. `ls -l ~/.local/share/zeitmaschine/venvs/` zeigt eine venv und
      `current` als Link darauf.
- [ ] Editable Install in der venv: `~/.local/share/zeitmaschine/venvs/current/bin/python -c "import zeitmaschine; print(zeitmaschine.__file__)"`
      zeigt auf `~/TimelapseRecorder/src/…`.
- [ ] Die Wheels kommen aus der venv, nicht von Debian:
      `…/venvs/current/bin/python -c "import pygame; print(pygame.IS_CE)"`
      gibt `True`.
- [ ] Der KMSDRM-Treiber steckt im SDL des pygame-ce-Wheels (Player
      gestoppt, auf dem Pi):
      `SDL_VIDEODRIVER=kmsdrm ~/.local/share/zeitmaschine/venvs/current/bin/python -c "import pygame; pygame.display.init()"`
      ohne Fehler.
- [ ] Gruppen: `id xstage` enthält `video`, `render`, `input`.
- [ ] `config.txt`: Backup `/boot/firmware/config.txt.zm-backup-…` da,
      Block zwischen `# BEGIN zeitmaschine …` und `# END zeitmaschine`, keine
      Windows-Zeilenenden (`file /boot/firmware/config.txt` sagt nicht
      „CRLF“).
- [ ] Alter Autostart (falls vorhanden) heißt jetzt
      `timelapse.desktop.disabled-by-zm`.
- [ ] Watchdog: `systemctl show -p RuntimeWatchdogUSec` zeigt 15 s,
      `/dev/watchdog0` existiert. 15 s ist etwa das Maximum des
      bcm2835_wdt.

### Start in die Zeitmaschine (KMSDRM)

- [ ] Nach dem Neustart erscheint der Player im Vollbild, ohne Desktop,
      ohne Konsolentext, ohne blinkenden Cursor.
- [ ] Getippt auf einer USB-Tastatur landet nichts im Login von tty1.
- [ ] Kein Mauszeiger, auch mit angeschlossener Maus.
- [ ] `./zm logs` zeigt `buttons from …`.
- [ ] Der Player kann `git` als `xstage` lesen: `commit` in
      `~/zeitmaschine-data/player-heartbeat.json` ist ein Hash, nicht
      `unknown`. (Sonst rollt jedes Update zurück.)

### Tasten

- [ ] Jede Taste per Draht von GPIO an GND auslösen (Pi 3) bzw. echte
      Tasten (Pi 4). `sudo evtest` zeigt für das gpio-key-Gerät die Codes
      30, 31, 32, 17, 18.
- [ ] **GPIO 18 oder 27 für ▶|?** Am Pi 4 nachsehen, an welchem Pin die
      Taste hängt. Ergebnis: _offen_. Ist es 18: `NEXT_GPIO=18` oben in
      `zm`, `./zm install`, `sudo reboot`.
- [ ] **GPIO 22 (altes Esc) und GPIO 10 (alter Reboot):** Hängt dort eine
      Taste, die von außen erreichbar ist? Ergebnis: _offen_. `zm` belegt
      beide nicht mehr.

### Desktop und zurück (E7)

- [ ] Esc auf einer USB-Tastatur → Desktop. Recorder läuft weiter
      (`./zm status`).
- [ ] Servicemodus (|◀+▶| 5 s), „Desktop“, „Ja“ → Desktop.
- [ ] Auf dem Desktop: |◀+▶| 5 s → Zeitmaschine.
- [ ] Auf dem Desktop: Symbol „Zeitmaschine starten“ → Zeitmaschine. Fragt
      pcmanfm, ob er dem Starter vertrauen soll? Ergebnis: _offen_
- [ ] Auf dem Desktop: Neustart → Zeitmaschine.
- [ ] Auf dem Desktop tippen die Arcade-Tasten nichts (Texteditor offen).
- [ ] Kein Mauszeiger in der Zeitmaschine nach dem Rückweg.
- [ ] `systemctl isolate` in beide Richtungen ohne Passwortabfrage
      (polkit-Regel für den Player und den Watcher, die ohne Sitzung
      laufen); eine SSH-Verbindung überlebt den Wechsel.
- [ ] Der Desktop kommt über lightdm als Display-Manager.
- [ ] `./zm mode desktop`, Neustart → Desktop; `./zm mode festival`,
      Neustart → Zeitmaschine.
- [ ] Watcher ohne `python3-evdev`: Exit-Status 3, kein Neustart, im Journal
      `cannot read the buttons`. `systemctl show -p NRestarts zeitmaschine-watcher`
      bleibt stehen.

### Servicemodus und Herunterfahren

- [ ] Nach 1 s Halten erscheint der Ring „Servicemodus – weiter halten“;
      wer vorher loslässt, sieht nichts.
- [ ] Servicemodus zeigt Version, Szenen, freien Speicher, verlorene
      Frames, Uhrzeit (bestätigt/unbestätigt), WLAN-Modus und Adresse,
      Recorder und Kamera; alle Zeilen passen auf den Bildschirm.
- [ ] Menü: ◀◀/▶▶ wählen, ▶/❚❚ öffnet, |◀ oder ▶| schließt; 30 s ohne
      Eingabe schließt.
- [ ] Kamera ausrichten: Bild etwa einmal pro Sekunde neu, die Aufnahme
      läuft weiter (`frames.csv` wächst im Takt); nach dem Schließen
      endet die Vorschau binnen 10 s (`preview_active` in
      `recorder-status.json`). Recorder gestoppt → nach 5 s Hinweis und
      Bernstein-Rahmen.
- [ ] Tastentest zeigt jede Taste mit Namen und schließt nach 5 s Ruhe.
- [ ] Neue Live-Szene: startet sofort; Titel „Live“ mit Datum bei
      bestätigter Uhr, sonst „Live N“.
- [ ] „Herunterfahren“ → „Ja“ fährt herunter, auch bei offener
      SSH-Verbindung (polkit ohne Sitzung). Kein Inhibitor blockiert
      (`systemd-inhibit --list` vorher ansehen).
- [ ] „Pi neu starten“ → „Ja“ startet neu, ohne Passwortabfrage.
- [ ] WLAN, Hotspot an/aus, WLAN-Passwort neu: Punkte folgen mit Schritt
      5.4.

### Update und Rollback

- [ ] `./zm update --dry-run` ändert nichts.
- [ ] `./zm update` auf einen neuen Commit: Health-Check mit echten
      Herzschlägen besteht. `systemctl show -p NRestarts zeitmaschine-player`
      vorher und nachher notieren.
- [ ] `./zm update` auf einen Commit, dessen Player nicht startet (Test-
      Branch): automatischer Rollback, Meldung nennt den Grund.
- [ ] `./zm rollback` nach erfolgreichem Update: alter Commit, alte venv,
      ohne Netz. Lehnt danach ein zweites Mal ab.
- [ ] Neue venv bei geändertem `requirements.lock`: editable install drin;
      höchstens zwei venvs bleiben.
- [ ] Alle gepinnten Pakete haben Wheels für cp313/aarch64 (`./zm install`
      baut nichts aus Quellen).

### Stromausfall (P7)

- [ ] Stecker ziehen während der Aufnahme, wieder einstecken: Pi startet
      ohne Bedienung in die Zeitmaschine, Recorder nimmt weiter auf, die
      Lücke ist markiert, keine kaputten Dateien.
- [ ] Stecker ziehen direkt nach `./zm install` (vor dem Neustart):
      `config.txt` ist alt oder neu, nicht halb.

### Import vom USB-Stick

- [ ] exFAT-Stick wird auf dem Desktop unter `/media/xstage/<STICK>`
      eingehängt.
- [ ] `./zm import-legacy --dry-run /media/xstage/<STICK>/projects`, dann
      ohne `--dry-run`. Ausgabe je Projekt notieren (Bilder, übersprungen,
      ohne lesbaren Stempel). Ergebnis: _offen_
- [ ] Zweiter Lauf ändert nichts.
- [ ] Projekte, die länger als 127 Tage liefen? Dann lesen die Tage
      danach falsch. Ergebnis: _offen_

## B. Erst am Pi 4

### RAM und Cache

- [ ] `./zm bench` druckt eine Zeile `RAM … MB, cache_mb …: … decoded frames
      of … MB fit`. Auf Pi 3 und Pi 4 notieren:
  - Pi 3: _offen_
  - Pi 4: _offen_
- [ ] Reicht `cache_mb` (Standard 512)? Warnt `./zm install`, weil
      `cache_mb` mehr als ein Viertel des RAM ist? Entscheidung: _offen_

### Bench P1/P2

- [ ] Festivalmodus: `./zm bench` per SSH (stoppt den Player, misst auf dem
      Display, startet ihn wieder). P1 (10 min 1×, keine verlorenen Frames)
      und P2 (mindestens `GRUND_FPS` Bilder/s bei `SPUL_MAX`), Exit-Code 0.
- [ ] Desktopmodus: `./zm bench` in einem Terminal auf dem Desktop.
- [ ] Beide Ergebnisse in die Tabelle im README („Warum die Zeitmaschine
      ohne Desktop läuft“) eintragen.

### Latenz P3/P4 (von Hand)

Mit der Handykamera in Zeitlupe (240 fps) Taste und Display zusammen
filmen, Frames zwischen Druck und sichtbarer Änderung zählen.

- [ ] P3: Tastendruck bis sichtbare Änderung ≤ 50 ms. Ergebnis: _offen_
- [ ] P4: Szenentaste bis Vorschau ≤ 100 ms. Ergebnis: _offen_

### Kamera und Recorder (P5)

- [ ] Kamera im USB-2.0-Port, `v4l2-ctl --list-formats-ext` zeigt MJPG
      1920×1080. Kein Log `camera format …, not MJPG`.
- [ ] `./zm scene new "Test" --interval 2`, Recorder nimmt auf.
- [ ] Bench während der Aufnahme: P1/P2 wie ohne Aufnahme. Ergebnis: _offen_
- [ ] Recorder läuft mit Nice 10 und IO best-effort 7: PID aus
      `systemctl show -p MainPID zeitmaschine-recorder`, dann
      `ps -o ni -p <pid>` und `ionice -p <pid>`.

### 24 h Dauerlauf (P6)

- [ ] 24 h mit zufälligen Tastendrücken und laufendem Recorder (ein
      Werkzeug für die Tastendrücke am Pi gibt es noch nicht: offen). Kein
      Absturz (`systemctl show -p NRestarts zeitmaschine-player` bleibt
      0), Speicher wächst nicht (`ps -o rss -p <pid>` am Anfang und am
      Ende). Ergebnis: _offen_
