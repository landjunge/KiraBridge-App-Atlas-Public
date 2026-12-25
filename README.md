# KiraBridge App Atlas

Werkzeug, das Bedienwege installierter Apps ermittelt, am echten Ergebnis prüft und als
deklarative, importierbare App-Karten für KiraBridge bereitstellt. Getestet unter macOS; der Kern
ist plattformneutral.

- **App-Paket:** Name, Version und Kompatibilität, Aktionen mit alternativen Bedienwegen, Belege, Herkunft, Prüfstatus. Nach dem Import lokal und offline nutzbar.
- **Prüfung:** exakte Objekt- und Fensteridentität, eigene Testdaten, Gegenproben. Karten werden nur mit belegter Abnahme freigegeben, offene Fälle sind gekennzeichnet.
- **Sicherheit:** Karten sind deklarativ; ein Import gewährt keine zusätzlichen Rechte.

## Benutzung

Python ab 3.11; `ssh-keygen` für Katalogsignaturen. Paketformat, Bibliothek und Katalog brauchen keine Zusatzpakete. Apple Events (bauen und ausführen) laufen über die gemeinsame Bibliothek [KiraBridge App Adapters](https://github.com/landjunge/KiraBridge-App-Adapters-Public); der genaue Stand ist in `pyproject.toml` festgelegt.

```sh
uv venv -p 3.11 build/venv && uv pip install -p build/venv/bin/python -e ".[apple]"
alias python3="$PWD/build/venv/bin/python"
```

## Fertige Karten

`dist/macos/` enthält die geprüften Pakete für Finder und Notizen mit `SHA256SUMS`. Sie sind unsigniert (Status `reported`) und gelten nur für den in den Belegen genannten App-Build, Architektur, Sprache und Adaptercode.

Selbstständiger Lauf für alle unterstützten Apps (macOS, derzeit Finder und Notizen). Er legt eigene Testordner und Testnotizen an und entfernt sie wieder:

```sh
python3 -m appatlas auto --out build/cards
python3 -m appatlas run macos.com.apple.finder get.file.comment --param object=/Pfad/zur/Datei
```

Der Prozess braucht die macOS-Freigabe „Automation“ für die jeweilige App. Einzelschritte:

```sh
python3 -m appatlas inventory /System/Applications/Notes.app
python3 -m appatlas verify cards/macos/textutil/card.json cards/macos/textutil/plan.json --version 15.7.4 --build 24G517 --out out/receipts
python3 -m appatlas pack cards/macos/textutil/card.json --receipts out/receipts --out out/textutil.kbcard
python3 -m appatlas import out/textutil.kbcard
python3 -m appatlas select --app-id com.apple.textutil --version 15.7.4 --build 24G517
python3 -m unittest discover -s tests
```

`path` geht den ganzen Weg von App und Absicht bis zum geprüften Ergebnis: App und Funktion finden, Ziel auflösen, geprüfte Route ausführen, Änderung getrennt zurücklesen. Ändern und Löschen verlangen ein genanntes Ziel. Die Wege über Apple Events sind bisher mit Stellvertretern getestet, nicht an den Apps.

```sh
python3 -m appatlas path com.apple.base64 encode-to-file --param source=/Pfad/a.txt --param target=/Pfad/a.b64
```

## Logic Pro: offenes Projekt

`appatlas/logic_*.py` steuert das in Logic Pro offene Projekt über die macOS-Bedienungshilfen; die Karte `macos.com.apple.logic10.live` liegt in `dist/macos/`. Geprüft sind 48 von 51 Aktionen mit Logic Pro 12.2 (6644), Intel, deutsche Oberfläche; `export_track`, `bounce_project` und `bounce_track` sind nicht belegt und nicht im Paket. Ausgeführt wird die Karte von KiraBridge, `appatlas path` führt Adapter-Routen nicht aus. Jede Änderung an einem der Module macht die Belege ungültig.

`publish` und `update` verwalten signierte Kataloge (`--help`). Format und Importvertrag: [docs/IMPORT-INTERFACE.md](docs/IMPORT-INTERFACE.md).
