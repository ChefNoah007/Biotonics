# 🌿 Anleitung – dein botanischer Begleiter

Flora Incognita sagt dir, *was* vor dir steht. Dieses Projekt sorgt dafür, dass du *mehr* darüber erfährst –
und dass nichts verloren geht: Jede Pflanze bekommt eine eigene Seite in deinem **Herbarium** mit deinen
Fotos, Fun Facts, Geschichte, Verwendung, „essbar oder giftig?", deinen Fundorten und all deinen Fragen.

## So läuft ein Fund ab

1. **Fotografieren** – 2–4 Fotos derselben Pflanze: ganze Pflanze, Blüte nah, Blatt (oben + unten), Frucht.
   Standort am Handy anlassen.
2. **Ab in die Inbox** – Fotos nach `herbarium/inbox/` legen:
   - am Handy: GitHub-App → Repo → `herbarium/inbox` → *Add file → Upload files*, oder
   - am Rechner: Datei in den Ordner kopieren.
3. **Claude Bescheid sagen** – z. B. *„Neue Pflanze in der Inbox! Flora Incognita meint Wiesen-Salbei."*
4. Claude
   - schaut sich die Fotos selbst an und bildet sich eine eigene Meinung,
   - fragt Pl@ntNet / Plant.id (wenn Keys hinterlegt sind) und vergleicht mit Flora Incognita,
   - prüft den Namen bei GBIF, World Flora Online und Kew,
   - prüft, ob die Art dort, wo du sie gefunden hast, überhaupt vorkommt,
   - sagt dir ehrlich, wie sicher die Bestimmung ist (**sicher / wahrscheinlich / möglich / unsicher**) und
     welche Doppelgänger es gibt,
   - erzählt dir **Fun Facts, Geschichte, Namensherkunft, Verwendung und ob sie essbar/giftig ist** – mit Quellen,
   - legt die Seite in `herbarium/entries/<art>/README.md` an und aktualisiert `herbarium/INDEX.md`.
5. **Rückfragen wie im Bestimmungsbuch** – ist die Bestimmung nicht sicher, stellt Claude dir Fragen, die du
   direkt an der Pflanze prüfen kannst: *„Kriechen die Triebe am Boden und wurzeln an den Knoten? → ja: Weißklee,
   nein: Rotklee"*. Eine Frage nach der anderen, bis nur noch eine Art übrig ist. Eine angefangene Bestimmung
   kannst du später fortsetzen.
6. **Fragen stellen** – *„Kann man daraus Tee machen?"* – gute Fragen + Antworten landen auf der Artseite.

Findest du dieselbe Art wieder, kommt einfach ein weiterer **Fund** mit Datum und Ort dazu. Im Index siehst du
Statistiken, Meilensteine (🏆 5, 10, 25 … Arten) und welche deiner Arten **gerade blühen**.

## Was du sagen kannst

- „Was ist das für eine Pflanze?" (mit Foto in der Inbox)
- „Erzähl mir was Spannendes über das Gänseblümchen."
- „Wie unterscheide ich Bärlauch von Maiglöckchen?"
- „Was blüht gerade rund um den Englischen Garten?"
- „Zeig mir mein Herbarium." / „Wie viele Arten habe ich schon?"
- „Die Bestimmung war falsch, es ist *Leucanthemum ircutianum*." (Eintrag wird umbenannt)
- „Markiere das Gänseblümchen als bestätigt."

## Unterwegs: die Handy-App

Siehe [APP.md](APP.md): Web-App für den Homescreen mit großem Kamera-Button, Rückfragen per Antwort-Buttons und
automatischem Speichern in dein privates Repo.

## Einrichtung

1. `uv venv && uv pip install -e ".[dev]"`
2. `.env` aus `.env.example` anlegen. Für Foto-Bestimmung mindestens einen Key eintragen:
   - **Pl@ntNet** (kostenlos, 500/Tag): <https://my.plantnet.org> → Konto → API-Key
   - **Plant.id** (kostenpflichtig, Testguthaben): <https://admin.kindwise.com>
3. **Claude Code**: Ordner öffnen, Server `botanical` aus `.mcp.json` freigeben – fertig.
   **Claude Desktop**: siehe README → „Claude Desktop setup".

Ohne Keys funktioniert alles andere trotzdem (Steckbriefe, Geschichten, Verbreitung, Blütezeit, Herbarium);
die Bestimmung stützt sich dann auf Claudes eigenen Blick und dein Flora-Incognita-Ergebnis – und sagt das auch.

## Wichtig

- **Nie etwas essen oder als Heilmittel verwenden, nur weil eine App (oder Claude) es bestimmt hat.**
- **Privatsphäre:** Ist das Repo öffentlich, sind auch Fotos und (auf ~100 m gerundete) Fundorte öffentlich.
  Repo privat halten oder `BOTANICAL_LOCATION_PRECISION=2` (~1 km) setzen.
- Flora Incognita hat keine öffentliche API – deshalb gibst du dessen Ergebnis einfach im Chat mit an.
