# 📱 Die Herbarium-App aufs Handy bringen

Die App ist eine **Web-App (PWA)**: Du öffnest eine Adresse im Handy-Browser, legst sie auf den Homescreen,
und ab dann startet sie wie eine normale App – direkt mit dem großen Kamera-Button.

```
Handy (PWA)  ──Foto + GPS──▶  App-Server (Fly.io)  ──▶  Pl@ntNet/Plant.id + GBIF/Kew/WFO/iNaturalist/Wikipedia
                                     │                    (Claude nur für deine Rückfragen)
                                     └──commit & push──▶  dein privates GitHub-Repo (herbarium/)
```

- **Bestimmen (ohne KI):** Foto(s) machen, Organ wählen (Blüte, Blatt …), los. Die Erkennungsdienste bestimmen,
  danach baut sich die Ergebnis-Seite abschnittsweise auf: Urteil (sicher/wahrscheinlich/möglich/unsicher),
  Steckbrief mit Vergleichsbild, Blüh- und Fruchtkalender, Wissen aus Wikipedia, Verbreitung, Doppelgänger.
- **Nicht sicher?** Kandidaten mit Vergleichsbildern („Das ist sie") und Buttons wie „+ Blatt" – ein weiteres
  Foto, und die App bestimmt mit allen Fotos neu.
- **Frag Claude:** Nur das Fragefeld nutzt KI – eine Anfrage pro Frage, mit Fotos und Steckbrief als Kontext.
- **Herbarium:** „Ins Herbarium aufnehmen" speichert Fotos, Steckbrief-Texte (mit Quellen) und deine Fragen und
  landet automatisch als Commit in deinem privaten Repo.

## Was du brauchst

| Was | Wofür | Wo |
|---|---|---|
| Privates GitHub-Repo mit diesem Code | Code + Herbarium | github.com/new (privat) |
| **Anthropic API-Key** | Claude in der App | console.anthropic.com → API Keys (dort auch ein **Ausgabelimit** setzen!) |
| GitHub-Token (fine-grained) | App darf ins Herbarium-Repo schreiben | github.com/settings/personal-access-tokens → nur dieses Repo, *Contents: Read and write* |
| Pl@ntNet-Key (empfohlen) | Bild-Erkennung | my.plantnet.org (kostenlos, 500/Tag) |
| Fly.io-Konto | Server | fly.io (Kreditkarte nötig, Kosten siehe unten) |
| App-Passwort | Schutz der App | denk dir eins aus |

## Einrichtung (einmalig, ca. 15 Minuten am PC)

```bash
# 1. Fly-CLI installieren und anmelden
curl -L https://fly.io/install.sh | sh
fly auth login

# 2. Im Repo-Ordner: App anlegen (Name in fly.toml ggf. ändern), Speicher anlegen
fly launch --no-deploy --copy-config
fly volumes create herbarium_data --size 1 --region fra

# 3. Geheimnisse setzen (werden verschlüsselt bei Fly gespeichert, nie im Repo)
fly secrets set \
  ANTHROPIC_API_KEY=sk-ant-... \
  APP_PASSWORD='dein-app-passwort' \
  HERBARIUM_GIT_URL=https://github.com/ChefNoah007/Biotonics.git \
  GITHUB_TOKEN=github_pat_... \
  PLANTNET_API_KEY=...

# 4. Starten
fly deploy
```

Danach ist die App unter `https://<app-name>.fly.dev` erreichbar.

## Updates automatisch einspielen (einmalig einrichten)

Neuer App-Code auf `main` wird von GitHub Actions getestet und automatisch auf Fly.io eingespielt
(`.github/workflows/deploy.yml`). Neue Funde im Herbarium lösen keinen Deploy aus.

1. fly.io → App → **Tokens** → **Create deploy token** (lange Laufzeit wählen) → kopieren.
2. GitHub-Repo → **Settings → Secrets and variables → Actions → New repository secret**:
   Name `FLY_API_TOKEN`, Wert = der Token.

## Aufs Handy

- **iPhone (Safari):** Adresse öffnen → Teilen-Symbol → *Zum Home-Bildschirm*.
- **Android (Chrome):** Adresse öffnen → Menü ⋮ → *App installieren*.
- Einmal mit dem App-Passwort anmelden (bleibt 90 Tage gespeichert), Kamera- und Standortzugriff erlauben.

## Kosten (Schätzung – bitte selbst beobachten)

- **Fly.io:** Der Server schläft, wenn du ihn nicht nutzt, und wacht beim Öffnen in ein paar Sekunden auf.
  Für eine Person meist im Bereich von wenigen Euro pro Monat (1 GB Speicher + Laufzeit beim Benutzen).
- **Claude:** Nur wenn du im Fragefeld etwas fragst – eine Anfrage pro Frage (bis zu 3 Fotos + Steckbrief-Auszüge).
  Standardmodell ist Claude Opus 5.5 mit niedrigem Effort (`BOTANICAL_ASK_MODEL`); günstiger geht es mit
  `fly secrets set BOTANICAL_ASK_MODEL=claude-sonnet-5-5`. Ohne `ANTHROPIC_API_KEY` läuft die App, nur ohne Fragefeld.
  Die tatsächlichen Kosten siehst du in der Anthropic Console – setz dort ein Monatslimit.
- **Pl@ntNet:** kostenlos (500 Bestimmungen/Tag). **Plant.id:** optional, kostenpflichtig.

## Lokal ausprobieren (ohne Hosting)

```bash
uv pip install -e ".[app]"
APP_PASSWORD=test ANTHROPIC_API_KEY=sk-ant-... uv run botanical-app   # http://127.0.0.1:8080
```

Am Handy im gleichen WLAN klappt das mit `BOTANICAL_APP_HOST=0.0.0.0` und der IP deines Rechners – aber ohne HTTPS
erlaubt das Handy keinen Standortzugriff. Für den echten Einsatz unterwegs deshalb Fly.io (HTTPS inklusive).

## Sicherheit

- Login mit App-Passwort (signiertes Token, Sperre nach 10 Fehlversuchen in 10 Minuten).
- Alle Schlüssel nur als Fly-Secrets; der GitHub-Token wird nur im Speicher an Git übergeben.
- Fotos im Herbarium werden ohne EXIF/GPS gespeichert; Fundorte gerundet (~100 m).
- Content-Security-Policy, keine Drittanbieter-Skripte, Bilder nur nach Login abrufbar.
