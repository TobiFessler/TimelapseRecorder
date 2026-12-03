# Zeitmaschine

Eine Timelapse-Installation für Festivals: Eine Kamera nimmt alle paar
Sekunden ein Bild auf, ein Display zeigt die Aufnahmen,
und Besucher drehen mit fünf Arcade-Tasten die Zeit vor und zurück. Läuft
auf einem Raspberry Pi 4.

- Was die Zeitmaschine tut: [docs/interaction.md](docs/interaction.md)
- Wie die Daten liegen: [docs/data-format.md](docs/data-format.md)
- Erster Lauf auf dem Pi: [docs/pi-checklist.md](docs/pi-checklist.md)

![](imgs/Zeitmaschine_Render.png)

## Hardware

- Raspberry Pi 4 mit SD-Karte, Micro-HDMI-auf-HDMI-Kabel und Netzteil
- USB-Kamera mit OV2710 (2 MP), z. B.
  [Heaveant USB-Kameramodul](https://www.amazon.de/Heaveant-Kameramodul-USB-Kameramodul-Weitwinkelobjektiv-OV2710-Chip/dp/B08N1L3P3X)
- Licht und Halter für die Kamera, z. B.
  [LogiLink AA0150 LED-Ringlicht](https://www.amazon.de/LogiLink-AA0150-Smartphone-3-Farbmodi-professionelle-Schwarz/dp/B09993B2PS)
- Fünf Arcade-Tasten, z. B.
  [Arcade Button 44 mm](https://www.berrybase.de/arcade-button-44mm-beleuchtet-led-12v-dc)

Das 3D-Modell des Aufbaus liegt in
[hardware/Zeitmaschine.f3d](hardware/Zeitmaschine.f3d), der Kamerahalter in
[hardware/Kamerahaltung.stl](hardware/Kamerahaltung.stl).

**Kamera:** in einen USB-2.0-Port stecken (schwarz), nicht in USB 3.0
(blau); dort kommt es zu Fehlern. Über USB 2.0 kommt 1920×1080 nur als
MJPG, das stellt der Recorder selbst ein.

### Tasten verkabeln

Jede Taste liegt zwischen einem GPIO-Pin und GND. Den Pull-up schaltet der
Pi selbst, Widerstände braucht es nicht.

| Taste | Aufgabe | GPIO | Taste auf der Tastatur |
| --- | --- | --- | --- |
| ◀◀ | Zeit zurück | 2 | a |
| ▶/❚❚ | Play/Pause | 3 | s |
| ▶▶ | Zeit vor | 4 | d |
| \|◀ | vorherige Szene | 17 | w |
| ▶\| | nächste Szene | 27 (oder 18, siehe unten) | e |

![](imgs/GPIO-Pinout-Diagram.png)

Die Zeilen in `/boot/firmware/config.txt`, die aus den Pins Tasten machen,
schreibt `./zm install`; nicht von Hand eintragen. Offen ist, ob ▶| an
GPIO 27 oder 18 hängt: Die alte README nannte 18, die alte `config.txt`
nutzte 27. `zm` nimmt 27 (`NEXT_GPIO=27` oben in `zm`); wenn die Taste am
Pi nicht reagiert, dort 18 eintragen und `./zm install` erneut laufen
lassen. Die alte Installation hatte außerdem Esc auf GPIO 22 und einen
Reboot auf GPIO 10. Beide schreibt `zm` nicht mehr: Der Desktop öffnet sich
nur von einer echten Tastatur aus.

## SD-Karte am Raspberry Pi 3 vorbereiten

Die Zeitmaschine braucht Raspberry Pi OS **Trixie, 64-bit** (Debian 13,
Python 3.12 oder neuer). Die alte Installation läuft auf einem älteren
System; `./zm install` bricht dort mit einer Zeile ab und ändert nichts.
Deshalb kommt eine **neue SD-Karte** rein. Die alte Karte bleibt
unangetastet: Sie ist der Rückweg und die Quelle der alten Aufnahmen.

Dieselbe Karte läuft auf dem Pi 3 und dem Pi 4. Vorbereiten kann man sie
also zu Hause am Pi 3 und dann in den Pi 4 der Zeitmaschine stecken.

1. Am Mac mit dem **Raspberry Pi Imager** flashen:
   - Gerät: Raspberry Pi 4 (läuft auch im Pi 3)
   - System: Raspberry Pi OS (64-bit), die Desktop-Variante, Trixie
   - Einstellungen: Benutzer `xstage`, Hostname (z. B. `zeitmaschine`),
     WLAN von zu Hause, Zeitzone `Europe/Berlin`, SSH an
2. Karte in den Pi 3, starten, per SSH einloggen:
   ```bash
   ssh xstage@zeitmaschine.local
   ```
3. Code holen und installieren (braucht Internet: apt und pip):
   ```bash
   sudo apt update && sudo apt install -y git
   git clone https://github.com/andreaheilrath/TimelapseRecorder.git ~/TimelapseRecorder
   cd ~/TimelapseRecorder
   ./zm install --dry-run   # zeigt nur, was passieren würde
   ./zm install
   sudo reboot
   ```
   `./zm install` läuft als `xstage` und ruft `sudo` selbst auf. Es prüft
   zuerst das System, installiert `python3-venv`, `python3-evdev` und `git`,
   baut die Python-Umgebung, schreibt die Tasten in `config.txt` (mit
   Sicherung, siehe unten), legt `~/zeitmaschine-data` an, richtet die
   Dienste ein und setzt den Festivalmodus als Start. Es startet nichts;
   das macht der Neustart. Ein zweiter Lauf ändert nichts mehr.

   Warnungen, die kein Abbruch sind: Zeitzone nicht `Europe/Berlin`;
   `cache_mb` größer als ein Viertel des RAM.

   Welches GitHub-Repository der Pi verfolgt, sagt `./zm status` (Zeile
   `origin`). `./zm update` holt von dort. Verfolgt der Pi einen Fork
   (z. B. `xstageproject/TimelapseRecorder`), muss der Fork auf GitHub erst
   mit `andreaheilrath/TimelapseRecorder` synchronisiert werden.
4. Am Pi 3 testen, was geht: Er startet in die Zeitmaschine,
   Servicemodus, Desktop und zurück, Update, Stromausfall, Tasten per
   Draht an GND, Import vom USB-Stick. Liste:
   [docs/pi-checklist.md](docs/pi-checklist.md).
5. Karte in den Pi 4 der Zeitmaschine stecken.

Der Pi 3 sagt nichts über die Leistung. `./zm bench` zählt erst am Pi 4.

Die Live-Szene erst an der Zeitmaschine anlegen (`./zm scene new`, nächster
Abschnitt). Sonst filmt der Recorder zu Hause das Zimmer.

## Neue Live-Szene aufnehmen

An der Zeitmaschine, per SSH:

```bash
cd ~/TimelapseRecorder
./zm scene new "Festival 2027" --interval 30
./zm scene list
```

`--interval` ist der Abstand zwischen zwei Bildern in Sekunden (mindestens
1, Standard 30). Die neue Szene ist ab sofort die einzige Live-Szene; eine
alte Live-Szene bleibt erhalten, ist aber nicht mehr live. Der Recorder
fängt innerhalb von etwa 5 s an, der Player zeigt die Szene an erster
Stelle. Ob er aufnimmt: `./zm status` (Zeile `recorder`).

Richtwerte für das Intervall:

- schnelle Bewegung (Menschen, Wolken im Wind): 8–15 s
- normale Bewegung (Raum, Pflanzen tagsüber): 15–60 s
- langsam (Pflanzenwachstum, Baustelle): 60–300 s
- sehr langsam, über Tage und Wochen: 300–1800 s

Einstellungen für Player und Recorder stehen, falls nötig, in
`~/zeitmaschine-data/config.toml` (Abschnitte `display`, `params`,
`loader`, `keys`, `camera`, `recorder`; ein Tippfehler bricht den Start
mit einer Meldung ab). Ohne die Datei gelten die Standardwerte. Nach einer
Änderung:

```bash
sudo systemctl restart zeitmaschine-player zeitmaschine-recorder
```

## Servicemodus

|◀ und ▶| gemeinsam 5 s halten; nach 1 s erscheint ein Ring „Servicemodus –
weiter halten“. Oben steht der Status: Version, Szenen, freier Speicher,
verlorene Frames, Uhrzeit (bestätigt oder unbestätigt), WLAN-Modus und
Adresse, Recorder und Kamera (letzte Aufnahme, letzter Fehler) und das
Ergebnis der letzten Aktion. Solange er offen ist, wirken die Tasten nicht
auf die Wiedergabe.

Darunter das Menü: ◀◀/▶▶ wählen, ▶/❚❚ öffnet, |◀ oder ▶| schließt den
Servicemodus, ebenso 30 s ohne Eingabe.

- **Kamera ausrichten:** das Kamerabild im Vollbild, etwa einmal pro
  Sekunde neu, mit seinem Alter. Ist es älter als 5 s, bekommt es einen
  Bernstein-Rahmen und den Hinweis, dass der Recorder nicht antwortet. Die
  Bilder werden nicht gespeichert, die Aufnahme läuft weiter.
- **WLAN:** Modus, Netzname, Adresse; im Hotspot auch das Passwort und zwei
  QR-Codes (WLAN verbinden, Webinterface öffnen).
- **Hotspot an/aus**, **WLAN-Passwort neu:** siehe „WLAN und Hotspot“.
- **Tastentest:** zeigt jede gedrückte Taste mit Namen; schließt erst nach
  5 s ohne Tastendruck.
- **Neue Live-Szene:** startet sofort eine neue Live-Szene, wie
  `zm scene new`. Titel „Live“ mit Datum, wenn die Uhrzeit bestätigt ist,
  sonst „Live 1“, „Live 2“ … (eins mehr als die höchste vorhandene Nummer).
- **Pi neu starten**, **Herunterfahren**, **Desktop** (nächster Abschnitt).

Aktionen fragen vorher nach, z. B. „Wirklich herunterfahren?“; „Abbrechen“
ist vorausgewählt, ◀◀/▶▶ wechseln, ▶/❚❚ bestätigt, |◀ oder ▶| bricht ab.
Ansichten schließt jede Taste, den Tastentest nur 5 s Ruhe.

## Desktop und zurück

Normal läuft der Pi im **Festivalmodus**: nur Player und Recorder, kein
Desktop. Für Wartung gibt es den Desktop.

Hin, bis zum nächsten Neustart:

- Esc auf einer angeschlossenen USB-Tastatur, oder
- im Servicemodus „Desktop“ wählen und bestätigen.

Der Player beendet sich, der Desktop startet. Der Recorder nimmt weiter
auf. Die Arcade-Tasten tippen auf dem Desktop nichts.

Zurück zur Zeitmaschine:

- |◀ und ▶| gemeinsam 5 s halten, oder
- das Symbol „Zeitmaschine starten“ auf dem Desktop (beim ersten Mal fragt
  der Dateimanager eventuell, ob er der Datei vertrauen soll), oder
- neu starten.

Dauerhaft umstellen (wirkt sofort und nach jedem Neustart):

```bash
./zm mode desktop     # startet von nun an in den Desktop
./zm mode festival    # wieder in die Zeitmaschine
```

`./zm install` setzt den Start wieder auf den Festivalmodus.

### Warum die Zeitmaschine ohne Desktop läuft

Gegen den Desktop im Betrieb:

- Beim Start erscheinen Meldungen und die Taskleiste, bevor die
  Zeitmaschine im Vollbild ist.
- Der Compositor des Desktops steht zwischen Player und Display und kann
  das gleichmäßige Bildtempo stören.
- Eine angeschlossene Tastatur bedient sofort den Desktop.
- Der Mauszeiger kann sichtbar werden.

Erwartete Vorteile ohne Desktop, **noch nicht gemessen**: kein Schritt
durch den Compositor, einige hundert MB mehr RAM für den Bild-Cache,
weniger Hintergrundlast auf der CPU.

`./zm bench` am Pi 4, in beiden Modi (Messung steht aus):

| Modus | RAM / cache_mb / Frames im Cache | P1 (1×, verlorene Frames) | P2 (Bilder/s bei SPUL_MAX) |
| --- | --- | --- | --- |
| Festival | _offen_ | _offen_ | _offen_ |
| Desktop | _offen_ | _offen_ | _offen_ |

Im Festivalmodus `./zm bench` per SSH starten: Es hält den Player an,
misst direkt auf dem Display und startet ihn danach wieder. Im
Desktopmodus läuft kein Player; dort `./zm bench` in einem Terminal auf dem
Desktop starten, nicht per SSH. Standard: 10 min P1, 30 s P2
(`--p1-seconds`, `--p2-seconds`, `--scene`).

## WLAN und Hotspot

Das WLAN hat zwei Modi:

- **Client:** Der Pi verbindet sich wie gewohnt mit bekannten WLANs, z. B.
  dem beim Flashen eingetragenen. So steht er nach `./zm install`.
- **Hotspot:** Der Pi macht ein eigenes WLAN „Zeitmaschine“ auf (WPA2).
  Seine Adresse dort ist immer `10.42.0.1`, das Webinterface also
  `http://10.42.0.1/`. Handys bekommen ihre Adresse vom Pi. Internet gibt es
  im Hotspot nicht.

Das Webinterface hat keinen eigenen Schutz: Im Client-Modus kann jeder im selben WLAN die Zeitmaschine steuern, im Hotspot jeder mit dem Hotspot-Passwort.

Umgeschaltet wird nur von Hand, im Servicemodus mit „Hotspot an/aus“ oder
per SSH:

```bash
./zm wlan hotspot   # Hotspot an
./zm wlan client    # Hotspot aus, zurück in die bekannten WLANs
./zm wlan status    # Modus jetzt und beim nächsten Start, Netzname, Adresse
```

Der gewählte Modus gilt auch nach einem Neustart. Die Wiedergabe läuft
beim Umschalten weiter. Eine SSH-Verbindung über das WLAN bricht beim
Umschalten ab, der Wechsel läuft trotzdem zu Ende. Im Hotspot geht es dann
mit `ssh xstage@10.42.0.1` weiter, mit dem Laptop im WLAN „Zeitmaschine“.

**Passwort:** `./zm install` erzeugt es einmal zufällig: 12 Zeichen aus
Kleinbuchstaben und Ziffern ohne l, o, 0 und 1, in Vierergruppen (etwa
`k7mx-p3qa-9vte`). Es bleibt gleich, auch bei jedem weiteren
`./zm install`. Zu sehen ist es nur im Servicemodus unter „WLAN“, als Text
und als QR-Code; `zm` und die Logs zeigen es nie. Ein neues Passwort gibt
es nur mit „WLAN-Passwort neu“ im Servicemodus oder mit:

```bash
./zm wlan new-password
```

Im Hotspot fliegen dabei alle verbundenen Handys raus; sie kommen nur mit
dem neuen Passwort wieder rein.

**WLAN aus:** Raspberry Pi OS lässt das WLAN aus, bis ein WLAN-Land
eingestellt ist. `./zm install` bricht dann ab und sagt, was zu tun ist:
`sudo raspi-config` → Localisation Options → WLAN Country, danach
`nmcli radio wifi on`. Kommt der Hotspot trotzdem nicht hoch, meldet die
Aktion „fehlgeschlagen“ und der Pi bleibt im Client-Modus, auch nach einem
Neustart.

**QR-Codes:** Im Hotspot zeigt Servicemodus → „WLAN“ zwei QR-Codes:
„WLAN verbinden“ (mit der Handykamera scannen, das Handy tritt dem
Hotspot bei) und „Webinterface öffnen“. Im Client-Modus steht dort nur die
Adresse.

**Captive Portal:** Im Hotspot löst der Pi jeden Namen zu seiner eigenen
Adresse auf. Ein Handy prüft nach dem Beitreten, ob es Internet gibt; das
Webinterface beantwortet diese Prüfung mit einer Weiterleitung auf sich
selbst, und das Handy öffnet es von selbst. Danach meldet das Handy „kein
Internet“, das ist so gewollt. Das braucht das installierte Webinterface
([docs/web-contract.md](docs/web-contract.md)); ohne es öffnet sich nichts.

Technik: Der Hotspot ist das NetworkManager-Profil „Zeitmaschine“
(`/etc/NetworkManager/system-connections/zeitmaschine-hotspot.nmconnection`),
die DNS-Regel steht in
`/etc/NetworkManager/dnsmasq-shared.d/zeitmaschine.conf`. Umgeschaltet
wird von den Diensten `zeitmaschine-wlan@hotspot`, `@client` und
`@new-password`, die als root `/usr/local/sbin/zeitmaschine-wlan`
ausführen; der Player darf genau diese drei starten (polkit-Regel).
Schlägt eine Umschaltung fehl, steht der Grund in `./zm logs -n 30`.

## Update und Rollback

```bash
cd ~/TimelapseRecorder
./zm update --dry-run   # zeigt nur, was passieren würde
./zm update
```

`./zm update` braucht: einen Branch mit Upstream (kein „detached HEAD“),
keine lokalen Änderungen im Checkout, den Festivalmodus (der Player muss
laufen) und Internet. Es holt per `git pull --ff-only` vom `origin`, baut
bei geänderten Abhängigkeiten eine neue Python-Umgebung, hält Recorder und
Player an, schaltet die Umgebung um, bringt die Daten auf das aktuelle
Format und startet beide wieder.

Danach prüft es 30 s lang: Der Player muss den neuen Commit laufen lassen,
nach dem Update gestartet sein und weiter schlagen (drei Herzschläge im
Abstand von etwa 5 s in `~/zeitmaschine-data/player-heartbeat.json`; der
erste kommt nach dem ersten Bild). Sonst rollt `zm` von selbst auf den
Commit davor zurück und sagt, was gefehlt hat.

Von Hand zurück auf den Stand vor dem letzten Update:

```bash
./zm rollback
```

Das setzt den Code auf den Commit vor dem letzten Update zurück und schaltet
die Python-Umgebung zurück. Es braucht kein Internet und lässt `config.txt`
in Ruhe. Es lehnt ab, wenn der Checkout seit dem Update weitergegangen ist
oder nach einem automatischen Rollback (dann ist der alte Stand schon da).
Datenformat-Migrationen bleiben; die ältere Version liest sie.

Ändert ein Update etwas in `deploy/` (Dienste, Tasten-Block) oder an `zm`
selbst, sagt `zm` das am Ende: dann `./zm install` erneut laufen lassen, bei geändertem
Tasten-Block danach `sudo reboot`. `zm update` und `zm rollback` schreiben
weder Dienste noch `config.txt`.

Die Python-Umgebungen liegen in `~/.local/share/zeitmaschine/venvs/`, die
Dienste nutzen `venvs/current`. Zwei werden behalten. Ein altes `.venv`
im Checkout wird nicht mehr benutzt und kann weg.

### config.txt von Hand zurückholen

`./zm install` sichert `config.txt` vor jeder Änderung als
`/boot/firmware/config.txt.zm-backup-YYYYmmdd-HHMMSS`. Alte
`gpio-key`-Zeilen bleiben stehen, auskommentiert mit `# disabled by zm: `.
Der Block von `zm` steht zwischen
`# BEGIN zeitmaschine (written by zm, do not edit)` und
`# END zeitmaschine`. Zurück zur Sicherung:

```bash
ls /boot/firmware/config.txt.zm-backup-*
sudo cp -p /boot/firmware/config.txt.zm-backup-<stamp> /boot/firmware/config.txt && sync && sudo reboot
```

Danach sind der Block und die `# disabled by zm: `-Zeilen weg, bis
`./zm install` wieder läuft. Ein `zm uninstall` gibt es nicht. Hat
`./zm install` einen alten Autostart gefunden, liegt er als
`/etc/xdg/autostart/timelapse.desktop.disabled-by-zm` daneben;
zurück mit:

```bash
sudo mv /etc/xdg/autostart/timelapse.desktop.disabled-by-zm /etc/xdg/autostart/timelapse.desktop
```

Ganz zurück zur alten Installation: die alte SD-Karte einstecken.

## Alte Bilder per USB-Stick übernehmen

Der Stick muss **exFAT** formatiert sein, nicht FAT32: FAT32 hält nur etwa
65.000 Dateien pro Ordner, bei 30 s Intervall sind das rund 22 Tage
Aufnahme.

1. Alte Karte im Pi: Esc drücken, das alte Programm beendet sich, der
   Desktop ist da. Im Dateimanager den Ordner
   `TimelapseRecorder/projects` auf den Stick kopieren. Neu starten.
2. Neue Karte im Pi (am Pi 4 an der Zeitmaschine oder zu Hause am Pi 3):
   Desktop öffnen (Esc), Stick einstecken, Terminal öffnen:
   ```bash
   cd ~/TimelapseRecorder
   ./zm import-legacy --dry-run /media/xstage/<STICK>/projects
   ./zm import-legacy /media/xstage/<STICK>/projects
   ./zm scene list
   ```
   Jedes alte Projekt wird eine Szene, die nicht live ist, mit dem
   Ordnernamen als Titel. Die Bilder werden kopiert, der Stick nur
   gelesen. Pro Projekt steht in der Ausgabe, wie viele Bilder übernommen
   und wie viele übersprungen wurden, auch wie viele keinen lesbaren
   Zeitstempel hatten. Bilder von vor dem 27.02.2024 haben einen anderen
   Stempel und werden übersprungen.
3. Sind auf der alten Karte inzwischen neue Bilder dazugekommen: wieder
   kopieren, wieder importieren. Es kommen nur die neuen dazu.
4. Zurück zur Zeitmaschine (Symbol, |◀+▶| 5 s oder Neustart).

Ohne Pfad sucht `./zm import-legacy` in `~/TimelapseRecorder/projects`.
Alte Karte und Stick als Sicherung aufheben.

Die alten Bilder kennen nur die Zeit seit Aufnahmebeginn; die Uhrzeit
aus dem Dateidatum gilt als unbestätigt. Alte Szenen zeigen deshalb
`Tag 03 · 14 h` statt einer Uhrzeit. Ab Tag 128 einer Aufnahme liest der
alte Stempel die Tage falsch.

## Fehlersuche

```bash
./zm status          # Version, origin, Modus, Dienste, letzte Aufnahme, freier Speicher
./zm logs -f         # Logs von Player, Recorder und Watcher, laufend
./zm logs -b         # alles seit dem letzten Start
```

- **`./zm install` bricht mit „zm needs a fresh Raspberry Pi OS 64-bit
  Trixie“ ab:** falsches System (Bookworm, 32-bit). Neue Karte flashen, siehe
  oben. Es wurde nichts geändert.
- **Schwarzer Bildschirm, Player startet immer neu:** `./zm logs -f`. Ein
  Fehler in `config.toml` steht dort mit Abschnitt und Schlüssel.
- **Tasten reagieren nicht:** Nach `./zm install` neu gestartet? Im Log
  steht nach jedem Start des Players `buttons from …`. Reagiert nur ▶|
  nicht: GPIO 18 statt 27, siehe „Tasten verkabeln“.
- **Desktop: Tasten tippen in Fenster, |◀+▶| führt nicht zurück:** Der
  Watcher läuft nicht. Steht im Log `cannot read the buttons`, fehlt
  `python3-evdev`; systemd startet ihn dann nicht neu. `./zm install`
  installiert es, danach neu starten.
- **Update rollt immer zurück, der Player meldet den Commit `unknown`:**
  Der Player kann `git` im Checkout nicht lesen, meist weil der Checkout
  einem anderen Benutzer gehört. `ls -ld ~/TimelapseRecorder` muss `xstage`
  zeigen.
- **Recorder nimmt nicht auf:** `./zm status`. Steht dort
  `no_live_scene`: erst `./zm scene new`. Kamera im USB-2.0-Port? Unter 500 MB freiem Speicher
  hört er auf (`[recorder] min_free_mb`).
- **Uhrzeit fehlt im Overlay:** Ohne Netz kennt der Pi die Uhrzeit nach
  einem Neustart nicht; die Zeit seit Aufnahmebeginn läuft trotzdem
  richtig weiter.

## Entwicklung am Mac

```bash
./tool.sh init                                 # Abhängigkeiten, pre-commit
./tool.sh test                                 # Tests
./tool.sh lint                                 # black, isort, pylint
./tool.sh run scene new "Test" --interval 2    # Live-Szene, alle 2 s ein Bild
./tool.sh run record                           # Fenster 1: Recorder
./tool.sh run play --windowed                  # Fenster 2: Player
```

Der Player läuft im Fenster mit 540×960; die Tasten sind a, s, d, w, e wie
am Pi. Einen Stromausfall simuliert man, indem man den Recorder mitten im
Lauf hart beendet (`kill -9`) und neu startet: Die Szene lädt weiter, die
Lücke wird markiert. Beim ersten Start fragt macOS einmal nach der
Kamera-Erlaubnis für die Terminal-App.

Ein Ordner mit JPEG-Einzelbildern von anderswo wird so zu einer Szene, die
nicht live ist:

```bash
./tool.sh run scene import-frames ~/Bilder/Baustelle --title "Baustelle" --interval 30
```

Die Bilder werden nach Dateinamen sortiert und hart verlinkt (auf einem
anderen Laufwerk kopiert); die Quelle bleibt unverändert. Ein zweiter Lauf
mit demselben Titel übernimmt nur neu hinzugekommene Bilder.
