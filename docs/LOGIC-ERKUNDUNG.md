# Logic-Projektdateien: gelesenes Format

Gelesen wird ausschließlich aus den Dateien eines `.logicx`-Ordners; Logic ist nicht beteiligt und nichts wird geschrieben.

- `Alternatives/000/MetaData.plist`: Stand des letzten Sicherns (`BeatsPerMinute`, `SongKey`, `SongGenderKey`, `SongSignatureNumerator`, `SongSignatureDenominator`, `NumberOfTracks`, `SampleRate`, Dateiverweise).
- `ProjectData`: undokumentiertes Blockformat (36 Byte Kopf, Länge an Stelle 28). Spureinträge (`Trak`) einer Sequenz (`MSeq`) verweisen auf Kanalzug-Objekte (`Envi`), die den Namen tragen.

Grenzen: nicht gesicherte Änderungen fehlen; Projekte mit mehreren Alternativen werden abgelehnt; relative Dateiverweise gelten als `unresolved`. Das Format kann sich mit jeder Logic-Version ändern; passt es nicht, wird abgelehnt.
