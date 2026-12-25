# Kartenstandard `kb-appcard/2`

## Verbindlich: der Optimalweg

Jede Karte muss diesen Weg ermöglichen (`appatlas path APP ABSICHT`, `appatlas/pathway.py`):

1. App eindeutig finden und bei Bedarf starten.
2. Funktion aus der Absicht direkt finden.
3. Zielobjekt selbst auflösen (Standard, Name, ID); Mehrdeutigkeit melden.
4. Schnellsten hier nachgewiesenen Steuerweg ausführen.
5. Strukturiertes, unabhängig geprüftes Ergebnis mit Dauer oder den konkreten Blocker liefern.

Ein fehlender Schritt ist ein Befund des Bots (`path_gaps` im Bericht) oder ein gezielter
Kartenpatch. `tests/test_pathway.py` lässt keine Lücke zu, die nicht in `evidence/path-gaps.json`
steht.

Alles aus `kb-appcard/1` (`docs/IMPORT-INTERFACE.md`) gilt weiter. Neu in dieser Fassung:

| Feld | Regel | Befund |
|---|---|---|
| Aktion `capability` | Pflicht. Gleiche Fähigkeit, gleicher Name, programmübergreifend (`file.copy`) | nur Einzelrouten, keine Alternativen |
| Aktion `effect` | Pflicht | – |
| Aktion `on_existing` | Pflicht bei Ausgaben: `fail` oder `replace`. Bei `fail` wird nicht gestartet, wenn das Ziel existiert | Kopieren konnte überschreiben |
| Aktion `intents` | optional, `de`/`en` | keine Nutzerbegriffe |
| Parameter `kind` | Pflicht bei Dateien: `file` oder `directory` | Ordner als Datei bezeichnet |
| Parameter `min`, `max`, `unit` | optional für Ganzzahlen, wird vor dem Start geprüft | keine Einheiten und Grenzen |
| Beleg `path` | Fingerabdruck des Ausführungscodes (`appatlas/execpath.py`: Runner, Schalter, Übersetzung, gemeinsame Adapter) | Übersetzung nicht gebunden |
| Stufe „einmal geprüft“ | ein vollständig bestandener Lauf wird als `tested_once` veröffentlicht (Entscheidung 24.12.2026); weitere Läufe nur für offene oder geänderte Funktionen | stets fünf Läufe |
| Beleg `variants` | mindestens 3 verschiedene Situationen; Dateinamen mit Leerzeichen, Umlauten, Sonderzeichen und 80 Zeichen Länge | fünfmal derselbe Fall |
| Beleg `metrics` | Zeit vom Aufruf bis zum Ergebnis; `cold_ms` (erster Lauf) getrennt von `p50_ms`/`p95_ms` | Uhr begann zu spät |

Die Rangfolge der Routen wertet nach bestandener Mindestzahl keine zusätzlichen Läufe mehr, sondern die Zeit.

`/1`-Karten bleiben lesbar. Ein strenger `/1`-Leser weist `/2` ab.

## Umstellen und prüfen

```sh
python -m appatlas.migrate cards/macos/*        # card.json -> /2, Version + 1
python -m appatlas release cards/macos/* --version <macOS> --build <Build>
python -m appatlas build <App> --out <Ordner>   # Roboter erzeugt direkt /2
```

## Noch offen

Strukturierte Rückgabewerte statt Ergebnisdateien bei Leseaktionen, stabile Objektreferenzen (App Adapters 0.3.0, unveröffentlicht), Signatur und Belege `mode: "kirabridge"`.
