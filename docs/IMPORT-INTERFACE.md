# Paketformat und Importschnittstelle für KiraBridge

Stand: Vertrag von App Atlas. In KiraBridge ist noch kein Importer umgesetzt.

## Paket `.kbcard` (`kb-appcard/1`)

Zip mit ausschließlich:

- `manifest.json`: Karte (Felder siehe `appatlas/schema.py`, Beispiel `cards/macos/textutil/card.json`)
- `receipts/<sha256>.json`: Prüfbelege `kb-receipt/1`, Dateiname = Prüfsumme des Inhalts
- `icon.png`: optional

Grenzen: 1 MB je Datei, 8 MB gesamt, höchstens 1000 Einträge. Andere Einträge oder unbekannte Felder führen zur Ablehnung.

## Katalog (`kb-catalog/1`)

Je Plattform getrennt: `<plattform>/index.json`, `index.json.sig` (OpenSSH, Namespace `kb-appatlas`), `cards/<sha256>.kbcard`. Der Index trägt eine fortlaufende Nummer, ein Ablaufdatum, die Paketprüfsummen und die Sperrliste. Veröffentlichte Versionen sind unveränderlich. Ein Client lädt nur den Index und die Karten der gewählten Apps. Veröffentlicht wird nur, wenn jede Aktion einen nativen Beleg hat.

## Pflichten des Importers

1. Paket nur im Speicher lesen und wie `appatlas.package.load` prüfen.
2. Vertrauen nur aus einem gültig signierten Katalog ableiten, mit vom Nutzer hinterlegtem Prüferschlüssel. Ein Direktimport ist nie vertrauenswürdig.
3. Status berechnen, nie aus dem Paket übernehmen (`appatlas/status.py`).
4. Eine Route nur über die eigenen, vorhandenen Werkzeuge und Berechtigungen ausführen. `tool` ist ein Name, den KiraBridge selbst einem geprüften Programm zuordnet. Unbekannter Name oder unbekannte Art: nicht ausführen.
5. Parameter als einzelne Argumente übergeben, nie über eine Shell. Dateipfade absolut verlangen und an den freigegebenen Bereich binden. Feste Argumente einer Karte dürfen keine Pfade enthalten (`appatlas/schema.py`); Programme in einem leeren Arbeitsordner starten. Nur Schalter aus `appatlas/flags.py` zulassen, Pflichtschalter verlangen, Werte mit führendem `-` wie in `runners.check_values` abweisen und keine Ziele mit symbolischen Verknüpfungen beschreiben. System-Events-Aktionen brauchen die Übersetzung in `appatlas/jxa.py` (`translate`); `delete` löscht dort sofort, nicht in den Papierkorb, und ist wie jede `destructive`-Aktion nur nach Bestätigung auszuführen. `unzip` lässt bei Prüfsummenfehlern die defekte Datei liegen.
6. Bei `ack_reliable: false` das Ergebnis selbst prüfen. Bei unklarem Ausgang weder wiederholen noch einen zweiten Weg nehmen.

## Route `apple_event`

Felder: `command` (`get`, `set`, `exists`, `make`, `delete`, `duplicate`, `move`), `class`, bei `get`/`set` zusätzlich `property`, jeweils Begriffe aus dem Skriptwörterbuch der App. Parameter: `object` und `container` (Finder: absoluter Pfad; Notizen: Objekt-ID), `value`, weitere Namen sind Eigenschaften des neu anzulegenden Objekts. `effect` und Aktions-ID müssen zum Befehl passen.

Ausgeführt wird ausschließlich mit KiraBridge App Adapters: `from_atlas_route(route, values)` liefert Operation und Parameter für `AppleEventsAdapter`, `invoke` führt sie einmal mit genau der benötigten Freigabe aus. Zwei Pflichten des Aufrufers (Vorbild `appatlas/jxa.py`):

- Vor `make` und `move` mit `exists` prüfen, dass der Zielordner da ist; der Treiber prüft ihn erst beim Schreiben, ein fehlender Ordner endet sonst als `unknown`.
- `invalid_parameter` und fehlende Freigaben sind „nicht ausgeführt“, keine Ablehnung durch die App.

Belege tragen unter `adapter` Bibliotheksversion, Adapter-ID und den SHA-256 über die verwendeten Adapterdateien. Weicht der installierte Code ab, gilt der Beleg nicht (`unverified`), bis neu geprüft wurde.

## Status

| Status | Bedeutung |
|---|---|
| `blocked` | vom Katalog gesperrt |
| `incompatible` | Plattform, App, Architektur oder Sprache passt nicht |
| `recheck` | anderer App-Build |
| `unverified` | kein passender nativer Beleg |
| `tested_once` | „einmal geprüft“: Positiv-, Negativ- und Kontrollfall bestanden, aber weniger als 5 Läufe oder (Fassung 2) weniger als 3 Situationen (`runs` ≥ 1, `passed` = `runs`, `variants` ≥ 1); Rang über `unverified`, unter `reported`, auch mit Signatur |
| `reported` | Belege mit 5 Läufen vorhanden, aber von niemandem signiert |
| `native_verified` | signiert, nativ belegt |
| `approved` | zusätzlich über die installierte KiraBridge belegt |

## Zweite Abnahmestufe

KiraBridge ruft dieselbe Funktion über die für Kira verfügbaren Werkzeuge auf, prüft das Ergebnis unabhängig und schreibt einen Beleg `kb-receipt/1` mit `mode: "kirabridge"` und denselben Feldern wie der native Beleg (`digest` = `appatlas.schema.action_digest`). Erst damit und mit signiertem Katalogeintrag wird `approved` erreicht.

## Search companion files (kb-cardsearch/1)

`<dist>/search/<package name>.json` plus `index.json`, written by `python -m appatlas.search`.
They add words for finding an action: title, description and keywords (de/en), parameter labels,
how an object parameter is resolved (`posix_path`, `name`, `id`, `adapter_id`, `reference` = a `kbref:` object path of the
shared driver, as Terminal needs it), the result kind,
permissions and examples. Bind an entry by `package_sha256` and the action's `digest`, ignore it
otherwise. Everything that drives execution (route, types, effect, status) is read from the card
only. `value_type: null` and an empty `examples` mean not proven; an example is listed only when
the check plan it comes from is the one named in the receipt.

## Adapter `macos.logic`

Route: `{"kind": "adapter", "adapter": "macos.logic", "operation": ..., "params": {"project": "{project}"}}`.
`project` ist der Pfad eines `.logicx`-Ordners. Ausführer ist `appatlas/logic.py` (`run(route,
values)`); er liest nur Dateien und startet Logic nicht. Operationen und Werte: `tempo` Zahl,
`key` `{key, mode}`, `time_signature` `{numerator, denominator}`, `track_count` und
`sample_rate` Ganzzahl, `missing_files` `{missing[], unresolved[], checked}`, `track_list`
`[{number, name}]` (ab Kartenversion 2; Spurnamen sind Inhalte des Nutzers und gehören nicht in
Belege oder Protokolle). Der Belegwert des
Adapters ist `logic.fingerprint()`, der Pfadwert `execpath.fingerprint("adapter",
"macos.logic")`. Ein Verbraucher ohne diesen Adapter darf die Karte nicht ausführen.
