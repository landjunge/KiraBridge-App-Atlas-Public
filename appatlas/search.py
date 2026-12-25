"""Search companion files "kb-cardsearch/1" for released cards.

One file per package plus an index, under <dist>/search/. They only add words for finding and
understanding an action; packages, receipts and digests are not touched. A reader binds an
entry by the package's sha256 and the action's digest and ignores it otherwise. Everything here
comes from the card, its receipts' plans and the code that resolves a route: what is not known
is null or left out.
"""

import json
import re
from collections import Counter
from pathlib import Path

from . import package, schema

FORMAT = "kb-cardsearch/1"
LIMIT = 1_000_000

# (German, English) for the classes and properties the released routes name.
CLASSES = dict((k, (de, en or k)) for k, de, en in (
    ("person", "Person", ""), ("group", "Gruppe", ""), ("email", "E-Mail-Adresse", "email address"),
    ("phone", "Telefonnummer", "phone number"), ("url", "Webadresse", "web address"),
    ("address", "Anschrift", "postal address"), ("custom date", "eigenes Datum", ""),
    ("related name", "verwandte Person", ""), ("social profile", "Social-Media-Profil", ""),
    ("source document", "Quelldokument", ""), ("file", "Datei", ""), ("folder", "Ordner", ""),
    ("calendar", "Kalender", ""), ("event", "Termin", ""), ("image", "Bild", ""),
    ("user playlist", "Wiedergabeliste", "playlist"), ("folder playlist", "Playlist-Ordner", ""),
    ("EQ preset", "Equalizer-Voreinstellung", ""), ("note", "Notiz", ""), ("album", "Album", ""),
    ("document", "Dokument", ""), ("list", "Liste", ""), ("reminder", "Erinnerung", ""),
    ("alias", "Alias", ""), ("disk item", "Dateisystemobjekt", ""), ("file package", "Paket", ""),
    ("property list file", "Property-List-Datei", ""),
    ("property list item", "Property-List-Eintrag", ""), ("XML attribute", "XML-Attribut", ""),
    ("XML element", "XML-Element", ""), ("XML file", "XML-Datei", ""),
    ("pane", "Einstellungsbereich", "settings pane"), ("media item", "Foto", "photo"),
    ("playlist", "Wiedergabeliste", ""), ("container", "Ablageort", ""),
    ("window", "Fenster", ""), ("tab", "Tab", ""),
    ("outgoing message", "E-Mail-Entwurf", "mail draft"),
    ("to recipient", "Empfänger", "recipient"), ("signature", "Mail-Signatur", "mail signature"),
    ("mailbox", "Postfach", ""),
))
PROPERTIES = dict((k, (de, en or k)) for k, de, en in (
    ("nickname", "Spitzname", ""), ("organization", "Organisation", ""),
    ("maiden name", "Geburtsname", ""), ("suffix", "Namenszusatz", "name suffix"),
    ("vcard", "vCard-Daten", "vCard"), ("home page", "Homepage", ""),
    ("birth date", "Geburtsdatum", ""), ("phonetic last name", "phonetischer Nachname", ""),
    ("title", "Titel", ""), ("phonetic middle name", "phonetischer zweiter Vorname", ""),
    ("department", "Abteilung", ""), ("name", "Name", ""), ("note", "Notiz", ""),
    ("company", "Firmeneintrag", "company flag"), ("middle name", "zweiter Vorname", ""),
    ("phonetic first name", "phonetischer Vorname", ""), ("job title", "Position", ""),
    ("last name", "Nachname", ""), ("first name", "Vorname", ""),
    ("modification date", "Änderungsdatum", ""), ("creation date", "Erstellungsdatum", ""),
    ("id", "Kennung", "identifier"), ("label", "Bezeichnung", ""), ("value", "Wert", ""),
    ("city", "Ort", ""), ("formatted address", "formatierte Anschrift", ""),
    ("street", "Straße", ""), ("zip", "Postleitzahl", "postal code"), ("country", "Land", ""),
    ("country code", "Ländercode", ""), ("state", "Bundesland", ""),
    ("service name", "Dienstname", ""), ("user name", "Benutzername", ""),
    ("user identifier", "Benutzerkennung", ""), ("url", "URL", "URL"), ("text", "Text", ""),
    ("modified", "geändert-Status", "modified flag"), ("path", "Pfad", ""),
    ("class", "Objektklasse", ""), ("comment", "Kommentar", ""),
    ("label index", "Etikettfarbe", ""), ("locked", "gesperrt-Status", "locked flag"),
    ("name extension", "Dateiendung", ""), ("physical size", "belegte Größe", ""),
    ("size", "Größe", ""), ("URL", "URL", ""), ("description", "Beschreibung", ""),
    ("writable", "beschreibbar-Status", "writable flag"),
    ("allday event", "ganztägig-Status", "all-day flag"), ("end date", "Endzeit", ""),
    ("location", "Veranstaltungsort", ""), ("recurrence", "Wiederholungsregel", ""),
    ("stamp date", "Zeitstempel", ""), ("start date", "Startzeit", ""),
    ("summary", "Titel", "summary"), ("uid", "eindeutige Kennung", "unique id"),
    ("bit depth", "Farbtiefe", ""), ("color space", "Farbraum", ""),
    ("dimensions", "Abmessungen", ""), ("file type", "Dateityp", ""),
    ("resolution", "Auflösung", ""), ("shared", "geteilt-Status", "shared flag"),
    ("smart", "intelligent-Status", "smart flag"), ("genius", "Genius-Status", "genius flag"),
    ("disliked", "Gefällt-nicht-Markierung", ""), ("duration", "Dauer", ""),
    ("favorited", "Favoriten-Markierung", "favorite flag"), ("parent", "übergeordneter Ordner", ""),
    ("modifiable", "änderbar-Status", "modifiable flag"), ("preamp", "Vorverstärkung", ""),
    ("body", "Inhalt", ""), ("container", "Ablageort", ""),
    ("password protected", "Passwortschutz-Status", "password protection flag"),
    ("plaintext", "reiner Text", "plain text"), ("data size", "Datengröße", ""),
    ("color", "Farbe", ""), ("emblem", "Symbol", ""),
    ("allday due date", "ganztägige Fälligkeit", ""), ("completed", "erledigt-Status", ""),
    ("completion date", "Erledigungsdatum", ""), ("due date", "Fälligkeit", ""),
    ("flagged", "Markierung", "flag"), ("priority", "Priorität", ""),
    ("busy status", "Beschäftigt-Status", ""), ("displayed name", "angezeigter Name", ""),
    ("package folder", "Paketordner-Status", ""), ("POSIX path", "POSIX-Pfad", ""),
    ("stationery", "Vorlagen-Status", "stationery flag"), ("type identifier", "Typkennung", ""),
    ("visible", "sichtbar-Status", "visible flag"), ("volume", "Volume", ""),
    ("creator type", "Erzeugerkennung", ""), ("kind", "Art", ""),
    ("source", "Quelltext", ""), ("subject", "Betreff", ""), ("content", "Inhalt", ""),
    ("unread count", "Anzahl ungelesen", ""),
    ("tty", "Terminalgerät (tty)", "tty"), ("busy", "beschäftigt-Status", "busy flag"),
    ("processes", "laufende Prozesse", ""), ("custom title", "eigener Titel", ""),
    *((f"band {n}", f"Equalizer-Band {n}", "") for n in range(1, 11)),
))
# command: (German verb, English verb, German synonyms, English synonyms)
COMMANDS = {
    "get": ("lesen", "read", ["anzeigen", "abfragen"], ["get", "show"]),
    "set": ("ändern", "set", ["setzen", "eintragen"], ["change", "update"]),
    "exists": ("prüfen, ob vorhanden", "check existence of", ["gibt es"], ["exists"]),
    "make": ("anlegen", "create", ["erstellen", "neu"], ["new", "add"]),
    "delete": ("löschen", "delete", ["entfernen"], ["remove"]),
    "move": ("verschieben", "move", ["umziehen"], ["relocate"]),
    "duplicate": ("duplizieren", "duplicate", ["kopieren"], ["copy"]),
    "add": ("hinzufügen", "add", ["zuordnen"], ["assign"]),
    "remove": ("aus Gruppe entfernen", "remove from group", ["herausnehmen"], ["unassign"]),
    "import": ("importieren", "import", ["einlesen"], ["load"]),
    "export": ("exportieren", "export", ["ausgeben", "speichern"], ["save"]),
}
ADAPTER = {  # operation: (German title, English title, German keywords, English keywords)
    "status": ("Fotos-Berechtigung prüfen", "Check Photos permission", ["Zugriff"], ["access"]),
    "album_assets": ("Fotos eines Albums auflisten", "List photos of an album",
                     ["Bilder", "Albuminhalt"], ["pictures", "album contents"]),
    "asset": ("Angaben zu einem Foto lesen", "Read details of a photo",
              ["Bild", "Metadaten"], ["picture", "metadata"]),
    "export": ("Foto als Datei exportieren", "Export a photo to a file",
               ["speichern", "Bild"], ["save", "picture"]),
    "album_create": ("Fotoalbum anlegen", "Create a photo album", ["neues Album"], ["new album"]),
    "album_add": ("Foto in ein Album legen", "Add a photo to an album",
                  ["zuordnen"], ["assign"]),
    "import": ("Bilddatei in Fotos importieren", "Import a picture file into Photos",
               ["hinzufügen"], ["add"]),
    "set_favorite": ("Foto als Favorit setzen oder entfernen", "Set or clear photo favorite",
                     ["Herz", "Lieblingsbild"], ["heart", "star"]),
    "edit": ("Bildinhalt eines Fotos ersetzen", "Replace the picture of a photo",
             ["bearbeiten"], ["edit"]),
    "revert": ("Bearbeitung eines Fotos zurücksetzen", "Revert photo edits",
               ["Original wiederherstellen"], ["restore original"]),
    "delete_assets": ("Fotos löschen", "Delete photos", ["entfernen"], ["remove"]),
    "delete_album": ("Fotoalbum löschen", "Delete a photo album", ["entfernen"], ["remove"]),
    "tempo": ("Tempo eines Logic-Projekts lesen", "Read the tempo of a Logic project",
              ["BPM", "Geschwindigkeit"], ["BPM", "beats per minute"]),
    "key": ("Tonart eines Logic-Projekts lesen", "Read the key of a Logic project",
            ["Dur", "Moll"], ["major", "minor", "scale"]),
    "time_signature": ("Taktart eines Logic-Projekts lesen",
                       "Read the time signature of a Logic project", ["Takt"], ["meter"]),
    "track_count": ("Spurzahl eines Logic-Projekts lesen",
                    "Read the track count of a Logic project", ["Anzahl Spuren"],
                    ["number of tracks"]),
    "sample_rate": ("Abtastrate eines Logic-Projekts lesen",
                    "Read the sample rate of a Logic project", ["Samplerate"], ["audio rate"]),
    "missing_files": ("Fehlende Dateien eines Logic-Projekts finden",
                      "Find missing files of a Logic project", ["Samples", "Vollständigkeit"],
                      ["samples", "completeness"]),
    "track_list": ("Spurliste eines Logic-Projekts lesen", "Read the track list of a Logic project",
                   ["Spurnummer", "Spurname", "Kanäle"], ["track number", "track name"]),
    "tracks": ("Spuren des offenen Logic-Projekts auflisten", "List tracks of the open Logic project",
        ["Spurliste"], ["track list"]),
    "mixer": ("Mixer des offenen Logic-Projekts lesen", "Read the mixer of the open Logic project",
        ["Kanalzug", "Pegel", "Effekte"], ["channel strip", "levels", "effects"]),
    "transport": ("Transport und Tempo in Logic lesen", "Read transport and tempo in Logic",
        ["Takt", "Wiedergabe"], ["bar", "playback"]),
    "parameters": ("Parameter eines Plug-ins lesen", "Read the parameters of a plug-in",
        ["Regler", "Instrument", "Synthesizer"], ["controls", "instrument", "synth"]),
    "set_parameter": ("Plug-in-Parameter setzen", "Set a plug-in parameter",
        ["Regler", "Sound"], ["control", "sound"]),
    "set_strip": ("Pegel, Pan, Mute oder Solo setzen", "Set level, pan, mute or solo",
        ["Lautstärke", "Panorama", "stumm"], ["volume", "panorama", "silence"]),
    "set_bypass": ("Effekt umgehen oder einschalten", "Bypass or enable an effect",
        ["Bypass"], ["insert"]),
    "insert_effect": ("Effekt in den nächsten freien Slot einfügen", "Insert an effect into the next free slot",
        ["Plug-in hinzufügen"], ["add plug-in"]),
    "remove_effect": ("Effekt aus einem Slot entfernen", "Remove an effect from a slot",
        ["löschen"], ["delete"]),
    "add_track": ("Instrumentenspur in Logic anlegen", "Add an instrument track in Logic",
        ["neue Spur"], ["new track"]),
    "rename_track": ("Spur in Logic umbenennen", "Rename a track in Logic",
        ["Name"], ["name"]),
    "create_automation": ("Automationspunkte für eine Spur anlegen", "Create automation points for a track",
        ["Automation"], ["automation"]),
    "automation_points": ("Automationspunkte einer Spur lesen", "Read the automation points of a track",
        ["Automationsliste"], ["automation list"]),
    "set_automation_value": ("Wert eines Automationspunkts setzen", "Set the value of an automation point",
        ["Kurve"], ["curve"]),
    "move_automation_point": ("Automationspunkt verschieben", "Move an automation point",
        ["Position"], ["position"]),
    "clear_automation": ("Automationsdaten einer Spur löschen", "Delete the automation of a track",
        ["entfernen"], ["remove"]),
    "delete_track": ("Spur in Logic löschen", "Delete a track in Logic",
        ["entfernen"], ["remove"]),
    "open_window": ("Instrumentenfenster in der Regleransicht öffnen", "Open an instrument window in controls view",
        ["Plug-in-Fenster"], ["plug-in window"]),
    "save_project": ("Offenes Logic-Projekt sichern", "Save the open Logic project",
        ["speichern"], ["store"]),
    "save_project_as": ("Logic-Projekt unter neuem Namen sichern", "Save the Logic project under a new name",
        ["Kopie", "speichern"], ["copy"]),
    "close_project": ("Offenes Logic-Projekt schließen", "Close the open Logic project",
        ["zumachen"], ["shut"]),
    "open_project": ("Logic-Projekt in Logic öffnen", "Open a project in Logic",
        ["laden"], ["load"]),
    "add_send": ("Send auf einen Bus anlegen", "Add a send to a bus",
        ["Hall", "Aux"], ["reverb", "aux"]),
    "set_send_level": ("Send-Pegel setzen", "Set the send level",
        ["Anteil"], ["amount"]),
    "set_send_mode": ("Send-Abgriff setzen", "Set the send tap point",
        ["Pre Fader", "Post Fader"], ["pre fader", "post fader"]),
    "set_send_bypass": ("Send umgehen oder aktivieren", "Bypass or enable a send",
        ["Bypass"], ["disable"]),
    "remove_send": ("Send entfernen", "Remove a send",
        ["löschen"], ["delete"]),
    "set_output": ("Ausgang eines Kanalzugs setzen", "Set the output of a channel strip",
        ["Routing", "Bus"], ["routing", "bus"]),
    "set_input": ("Eingang eines Aux-Kanals setzen", "Set the input of an aux channel",
        ["Routing", "Bus"], ["routing", "bus"]),
    "insert_effect_at": ("Effekt an einer Position einfügen", "Insert an effect at a position",
        ["Reihenfolge"], ["order"]),
    "replace_effect": ("Effekt in einem Slot ersetzen", "Replace the effect in a slot",
        ["austauschen"], ["swap"]),
    "open_effect_window": ("Effektfenster in der Regleransicht öffnen", "Open an effect window in controls view",
        ["Plug-in-Fenster"], ["plug-in window"]),
    "presets": ("Presets des offenen Plug-ins auflisten", "List presets of the open plug-in",
        ["Klänge"], ["sounds"]),
    "load_preset": ("Preset im offenen Plug-in laden", "Load a preset in the open plug-in",
        ["Klang", "wechseln"], ["sound", "change"]),
    "move_effect": ("Effekt auf eine andere Position verschieben", "Move an effect to another position",
        ["Reihenfolge", "Automation"], ["order", "automation"]),
    "regions": ("Regionen des offenen Projekts auflisten", "List regions of the open project",
        ["Arrangement"], ["arrangement"]),
    "split_region": ("Region an einem Takt teilen", "Split a region at a bar",
        ["schneiden"], ["cut"]),
    "move_region": ("Region an einen Takt verschieben", "Move a region to a bar",
        ["Arrangement"], ["arrangement"]),
    "delete_region": ("Region in Logic löschen", "Delete a region in Logic",
        ["entfernen"], ["remove"]),
    "markers": ("Marker des Projekts auflisten", "List the project markers",
        ["Abschnitte"], ["sections"]),
    "create_marker": ("Marker an einem Takt anlegen", "Create a marker at a bar",
        ["Abschnitt"], ["section"]),
    "delete_marker": ("Marker an einem Takt löschen", "Delete the marker at a bar",
        ["entfernen"], ["remove"]),
    "set_playhead": ("Abspielposition in Logic setzen", "Set the playhead in Logic",
        ["springen", "Takt"], ["jump", "bar"]),
    "set_cycle": ("Cycle in Logic ein- oder ausschalten", "Turn the Logic cycle on or off",
        ["Schleife"], ["loop"]),
    "set_playback": ("Wiedergabe in Logic starten oder stoppen", "Start or stop playback in Logic",
        ["abspielen", "anhalten"], ["play", "stop"]),
    "dialogs": ("Offene Dialoge von Logic lesen", "Read the open dialogs of Logic",
        ["Meldung"], ["message"]),
    "answer_dialog": ("Taste in einem Logic-Dialog drücken", "Press a button in a Logic dialog",
        ["bestätigen", "abbrechen"], ["confirm", "cancel"]),
    "export_midi": ("MIDI-Spuren als MIDI-Datei sichern", "Export the MIDI tracks as a MIDI file",
        ["Export", "SMF"], ["export", "SMF"]),
    "export_track": ("Spur als Audiodatei exportieren", "Export a track as an audio file",
        ["WAV"], ["WAV"]),
    "bounce_project": ("Projekt als Audiodatei bouncen", "Bounce the project to an audio file",
        ["Mixdown"], ["mixdown"]),
    "bounce_track": ("Spur in Audio umwandeln (Bounce in Place)", "Bounce a track in place",
        ["Audio"], ["audio"]),
}
BACKEND = {  # adapter: (how, German and English; app words; permissions)
    "macos.photos": ({"de": "über PhotoKit", "en": "using PhotoKit"},
                     {"de": "Fotos", "en": "Photos"}, ["photos"]),
    "macos.logic": ({"de": "aus den Projektdateien, ohne Logic zu öffnen",
                     "en": "from the project files, without opening Logic"},
                    {"de": "Logic Pro", "en": "Logic Pro"}, []),
    "macos.logic.live": ({"de": "im offenen Projekt, über die Bedienungshilfen",
                          "en": "in the open project, through Accessibility"},
                         {"de": "Logic Pro", "en": "Logic Pro"}, ["accessibility"]),
}
# Names that mean something else in the open project than in the tools and file routes.
LIVE_LABELS = {
    "window": ("Fenstertitel", "window title"), "plugin": ("Plug-in", "plug-in"),
    "parameter": ("Parameterkennung", "parameter id"), "raw": ("Rohwert", "raw value"),
    "strip": ("Kanalzug-Nummer", "channel strip number"),
    "name": ("Name des Ziels", "target name"), "control": ("Regler", "control"),
    "value": ("Wert", "value"), "slot": ("Slot", "slot"), "bypassed": ("umgangen", "bypassed"),
    "path": ("Pfad oder Menüweg", "path or menu path"), "track": ("Spurnummer", "track number"),
    "new_name": ("neuer Name", "new name"), "position": ("Position", "position"),
    "to": ("neue Position", "new position"), "bus": ("Bus", "bus"),
    "level_db": ("Pegel in dB", "level in dB"), "mode": ("Abgriff", "tap point"),
    "output": ("Ausgang", "output"), "source": ("Eingang", "input"),
    "region": ("Regionsname", "region name"), "start": ("Startposition", "start position"),
    "bar": ("Takt", "bar"), "beat": ("Zählzeit", "beat"), "on": ("eingeschaltet", "on"),
    "playing": ("Wiedergabe läuft", "playing"), "title": ("Dialogtitel", "dialog title"),
    "button": ("Taste", "button"), "file_name": ("Dateiname", "file name"),
    "preset": ("Preset", "preset"), "project": ("Logic-Projekt", "Logic project"),
}
LABELS = {  # parameter name: (German, English); property names fall back to PROPERTIES
    "address": ("E-Mail-Adresse", "email address"),
    "album": ("Album", "album"), "attribute": ("Attributname", "attribute name"),
    "bitrate": ("Bitrate", "bitrate"), "calendar": ("Kalendername", "calendar name"),
    "container": ("Zielort (übergeordnetes Objekt)", "container"),
    "count": ("Anzahl", "count"), "delimiter": ("Trennzeichen", "delimiter"),
    "digest": ("Prüfsumme", "digest"), "dpi": ("Auflösung in dpi", "resolution in dpi"),
    "due": ("Fälligkeit", "due date"), "edge": ("Kantenlänge", "edge length"),
    "element": ("Elementname", "element name"), "end": ("Endzeit", "end time"),
    "expression": ("Ausdruck", "expression"), "favorite": ("Favorit", "favorite"),
    "fields": ("Spaltenauswahl", "field list"), "files": ("Bilddatei", "picture file"),
    "folder": ("Ordner", "folder"), "frames": ("Anzahl Frames", "frame count"),
    "hashes": ("mit Prüfsummen", "include hashes"), "height": ("Höhe", "height"),
    "id": ("Foto-Kennung", "photo identifier"), "ids": ("Foto-Kennung", "photo identifier"),
    "image": ("Bilddatei", "picture file"), "item": ("Eintragsname", "item name"),
    "key": ("Schlüssel", "key"), "left": ("Abstand links", "left offset"),
    "limit": ("Höchstzahl", "limit"), "member": ("Person", "person"),
    "object": ("Zielobjekt", "target object"), "other": ("Vergleichsdatei", "other file"),
    "page": ("Seite", "page"), "path": ("Zieldatei", "target file"),
    "pattern": ("Suchmuster", "pattern"), "percent": ("Prozent", "percent"),
    "positions": ("Positionen", "positions"), "prefix": ("Präfix", "prefix"),
    "project": ("Logic-Projekt", "Logic project"),
    "profile": ("Farbprofil", "color profile"), "second": ("zweite Datei", "second file"),
    "size": ("Größe", "size"), "source": ("Quelldatei", "source file"),
    "start": ("Startzeit", "start time"), "target": ("Zieldatei", "target file"),
    "text": ("Text", "text"), "top": ("Abstand oben", "top offset"),
    "version": ("Fassung", "version"), "width": ("Breite", "width"),
}
# How the object named by an app_object parameter is found; taken from the route translators.
GERMAN_APPS = {"Contacts": "Kontakte", "Calendar": "Kalender", "Notes": "Notizen",
               "Reminders": "Erinnerungen", "Photos": "Fotos", "Shortcuts": "Kurzbefehle",
               "System Settings": "Systemeinstellungen", "Music": "Musik"}
# Card titles written without umlauts. The cards stay as released; only the words shown here
# are corrected. Listed one by one: "neue", "Dauer" or "Quelle" must not change.
UMLAUTS = dict(pair.split(":") for pair in (
    "Aenderungszeit:Änderungszeit Ausfuehrliche:Ausführliche Binaerformat:Binärformat "
    "Binaermodus:Binärmodus Bloecken:Blöcken Dateigroesse:Dateigröße "
    "Einrueckung:Einrückung Gross:Groß Groesse:Größe Groessen:Größen Laenge:Länge "
    "Pruefsumme:Prüfsumme Woerter:Wörter anhaengen:anhängen einfuegen:einfügen "
    "einruecken:einrücken ergaenzen:ergänzen grosse:große herausloesen:herauslösen "
    "laengsten:längsten pruefen:prüfen regulaeren:regulären ueber:über "
    "vollstaendig:vollständig zaehlen:zählen zusammenfuegen:zusammenfügen").split())


def german(text_):
    return re.sub(r"[A-Za-z]+", lambda m: UMLAUTS.get(m[0], m[0]), text_)


BY_NAME_APPS = ("com.apple.imageevents", "com.apple.QuickTimePlayerX", "com.apple.TextEdit",
                "com.apple.dt.Xcode", "com.apple.shortcuts")
PATH_APPS = ("com.apple.finder", "com.apple.systemevents")


def target(app, route, name):
    if route["kind"] == "adapter":
        found = {"by": "adapter_id"}
        if name in ("id", "ids"):
            found["from_action"] = "album-assets"
        return found
    cls = route.get("class")
    if app == "com.apple.Photos" and route["command"] == "import" and name == "object":
        return {"by": "posix_path"}
    if app == "com.apple.iCal" and (name == "calendar" or name == "container" or cls == "calendar"):
        return {"by": "name"}
    if app == "com.apple.Terminal":  # a tab has no identifier: the driver's object reference
        return {"by": "reference"}
    if app == "com.apple.Safari":
        return {"by": "name"}
    if app == "com.apple.mail":
        draft = cls == "outgoing message" or route["command"] == "make"
        return {"by": "id" if draft else "name"}
    if app in PATH_APPS:
        return {"by": "posix_path"}
    return {"by": "name" if app in BY_NAME_APPS else "id"}


def result(action, route):
    kinds = {p["type"] for p in action["params"].values()}
    if route["kind"] == "apple_event":
        command = route["command"]
        if command == "get":
            return {"kind": "value", "value_type": None}
        if command == "exists":
            return {"kind": "value", "value_type": "boolean"}
        if command == "make":
            made = None if route["class"] == "to recipient" else "object_id"
            return {"kind": "value", "value_type": made}
        if command == "export":
            return {"kind": "file", "value_type": None}
    elif route["kind"] == "adapter":
        known = {"status": ("value", "object"), "asset": ("value", "object"),
                 "album_assets": ("list", "object"), "album_create": ("value", "object_id"),
                 "import": ("list", "object_id"), "export": ("file", None),
                 "tempo": ("value", "number"), "key": ("value", "object"),
                 "time_signature": ("value", "object"), "track_count": ("value", "integer"),
                 "sample_rate": ("value", "integer"), "missing_files": ("value", "object"), "track_list": ("list", "object")}
        kind, value = known.get(route["operation"], ("state_change", None))
        return {"kind": kind, "value_type": value}
    elif "output_file" in kinds:
        return {"kind": "file", "value_type": None}
    return {"kind": "state_change", "value_type": None}


def words(*groups):
    """Keywords in order, without repeats or empty ones."""
    seen = {}
    for word in (w for group in groups for w in group):
        if word:
            seen.setdefault(word.casefold(), word)
    return list(seen.values())


def texts(card, action, route):
    """(title, description, keywords) each as {"de": ..., "en": ...}."""
    app = card["app"]["name"]
    short = app.split(" (")[0]
    params = action["params"]

    def listed(language, output):
        index = 0 if language == "de" else 1
        return ", ".join(label(name, route)[index] for name, spec in params.items()
                         if (spec["type"] == "output_file") is output)

    given = {lang: (listed(lang, False), listed(lang, True)) for lang in ("de", "en")}
    needs = {"de": f" Angaben: {given['de'][0]}." if given["de"][0] else "",
             "en": f" Input: {given['en'][0]}." if given["en"][0] else ""}
    writes = {"de": f" Schreibt: {given['de'][1]}." if given["de"][1] else "",
              "en": f" Writes: {given['en'][1]}." if given["en"][1] else ""}
    if route["kind"] == "apple_event":
        command, cls, prop = route["command"], route["class"], route.get("property")
        de_verb, en_verb, de_more, en_more = COMMANDS[command]
        de_cls, en_cls = CLASSES[cls]
        if command in ("get", "set"):
            de_prop, en_prop = PROPERTIES[prop]
            title = {"de": f"{de_cls}: {de_prop} {de_verb}",
                     "en": f"{en_verb.capitalize()} {en_cls} {en_prop}"}
        else:
            de_prop = en_prop = ""
            title = {"de": f"{de_cls} {de_verb}", "en": f"{en_verb.capitalize()} {en_cls}"}
        lead = {"de": f"In {app}: {title['de']}.", "en": f"In {app}: {title['en']}."}
        keys = {"de": words([de_cls, de_prop, de_verb], de_more,
                            [GERMAN_APPS.get(short, short), short]),
                "en": words([en_cls, en_prop, en_verb], en_more, [short])}
    elif route["kind"] == "adapter":
        de, en, de_more, en_more = ADAPTER[route["operation"]]
        title = {"de": de, "en": en}
        how, name, _ = BACKEND[route["adapter"]]
        lead = {"de": f"{de} {how['de']}.", "en": f"{en} {how['en']}."}
        keys = {"de": words([name["de"]], de.split(), de_more),
                "en": words([name["en"]], en.split(), en_more)}
    else:
        tool = route["tool"]
        plain = action["id"].replace("-", " ").replace("_", " ")
        shown = german(action["title"])
        title = {"de": shown, "en": f"{plain[0].upper()}{plain[1:]} ({tool})"}
        lead = {"de": f"{shown} mit dem Werkzeug {tool}.",
                "en": f"Runs {tool}: {plain}."}
        # Both spellings, so that a search typed without umlauts still finds it.
        keys = {"de": words(re.findall(r"[\w-]{3,}", shown),
                            re.findall(r"[\w-]{3,}", action["title"]), [tool]),
                "en": words(plain.split(), action.get("capability", "").split("."), [tool])}
    description = {lang: lead[lang] + needs[lang] + writes[lang] for lang in ("de", "en")}
    return title, description, keys


def label(name, route=None):
    if route and route.get("adapter") == "macos.logic.live" and name in LIVE_LABELS:
        return LIVE_LABELS[name]
    if name in LABELS:
        return LABELS[name]
    return PROPERTIES[name.replace("_", " ")]


def examples(action, receipt, plans):
    """Only the positive case of the very plan the receipt was made with."""
    plan = plans.get(receipt["plan_sha256"])
    if not plan:
        return []
    positive = plan["positive"]
    case = positive[0] if isinstance(positive, list) else positive
    values = {k: v for k, v in case.get("values", {}).items() if k in action["params"]}
    if not values:
        return []
    return [{"params": values, "source": "plan", "plan_sha256": receipt["plan_sha256"]}]


def load_plans(cards):
    found = {}
    for path in sorted(Path(cards).rglob("plan.json")):
        for plan in json.loads(path.read_text(encoding="utf-8")).values():
            found[schema.digest(plan)] = plan
    return found


def permissions(card, route):
    if route["kind"] == "apple_event":
        return [f"automation:{card['app']['id']}"]
    return list(BACKEND[route["adapter"]][2]) if route["kind"] == "adapter" else []


def actions(item, plans):
    card = item["card"]
    receipts = {(r["action"], r["route"]): r for r in item["receipts"]}
    found = []
    for action in card["actions"]:
        route = action["routes"][0]
        title, description, keywords = texts(card, action, route)
        params = []
        for name, spec in action["params"].items():
            imported = name == "object" and route.get("command") == "import"
            shown = label("files" if imported else name, route)
            entry = {"name": name, "label": dict(zip(("de", "en"), shown))}
            if spec["type"] == "app_object":
                entry["target"] = target(card["app"]["id"], route, name)
            params.append(entry)
        found.append({
            "id": action["id"], "digest": schema.action_digest(card, action, route),
            "title": title, "description": description, "keywords": keywords, "params": params,
            "result": result(action, route),
            "requires": {"permissions": permissions(card, route)},
            "examples": examples(action, receipts[action["id"], route["id"]], plans)})
    return found


def distinct_titles(entries):
    """Make every title name one action of the whole catalogue."""
    for language in ("de", "en"):
        for extra in (lambda e, a: e["app"]["name"], lambda e, a: a["id"]):
            count = Counter(a["title"][language] for e in entries for a in e["actions"])
            for entry in entries:
                for action in entry["actions"]:
                    if count[action["title"][language]] > 1:
                        action["title"][language] += f" · {extra(entry, action)}"


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n").encode()


def files(dist, cards):
    """{file name under <dist>/search: bytes} for every package in <dist>."""
    plans = load_plans(cards)
    entries = []
    for path in sorted(Path(dist).glob("*.kbcard"), key=lambda p: p.name):
        item = package.read(path)
        card = item["card"]
        entries.append({
            "format": FORMAT,
            "card": {"id": card["id"], "version": card["version"], "platform": card["platform"],
                     "package_sha256": item["sha256"]},
            "app": {"id": card["app"]["id"], "name": card["app"]["name"]},
            "package": path.name, "actions": actions(item, plans)})
    distinct_titles(entries)
    out, index = {}, []
    for entry in entries:
        name = entry.pop("package")
        target_name = name.removesuffix(".kbcard") + ".json"
        out[target_name] = encode(entry)
        if len(out[target_name]) > LIMIT:
            raise schema.CardError(f"{target_name}: larger than {LIMIT} bytes")
        index.append({"package": name, "package_sha256": entry["card"]["package_sha256"],
                      "search": target_name,
                      "search_sha256": schema.digest(out[target_name])})
    out["index.json"] = encode({"format": FORMAT, "entries": index})
    return out


def write(dist, cards):
    """Write only what changed and remove files of packages that are gone. Returns the changes."""
    folder = Path(dist) / "search"
    folder.mkdir(exist_ok=True)
    wanted = files(dist, cards)
    changed = []
    for name, data in wanted.items():
        path = folder / name
        if not path.exists() or path.read_bytes() != data:
            path.write_bytes(data)
            changed.append(name)
    for path in folder.glob("*.json"):
        if path.name not in wanted:
            path.unlink()
            changed.append(path.name)
    return changed


if __name__ == "__main__":
    print(len(write("dist/macos", "cards")), "search files changed")
