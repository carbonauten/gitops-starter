# Railway Deployment — Unified Carbonauten Platform

Kostenloser Start zum Testen auf Railway.

## Checkliste (ca. 15 Minuten)

- [ ] 1. Repo auf GitHub pushen
- [ ] 2. Railway-Projekt erstellen
- [ ] 3. PostgreSQL hinzufügen
- [ ] 4. Umgebungsvariablen setzen
- [ ] 5. Volume für Datei-Uploads
- [ ] 6. Öffentliche Domain generieren
- [ ] 7. Testen mit Mock-Login

---

## 1. Repo auf GitHub pushen

Railway deployt aus GitHub. Das Repo muss dort liegen (z. B. `carbonauten/gitops-starter`).

---

## 2. Railway-Projekt erstellen

1. Öffne [railway.app](https://railway.app) → **Login with GitHub**
2. **New Project** → **Deploy from GitHub repo**
3. Repository auswählen
4. **Settings → Build:**
   - **Builder:** Dockerfile
   - **Dockerfile Path:** `/services/content-hub/Dockerfile`

5. Optional: **Settings → Source → Root Directory:** `services/content-hub`

> Das Dockerfile funktioniert auch **ohne** Root Directory (Monorepo-Pfad ist eingebaut).

---

## 3. PostgreSQL hinzufügen

1. Im Projekt: **+ New** → **Database** → **PostgreSQL**
2. Warten bis Postgres läuft (grüner Status)
3. **content-hub** Service → **Variables** → **+ New Variable** → **Add Reference**
4. Postgres-Service wählen → Variable **`DATABASE_URL`** verknüpfen

Die App wandelt `postgres://` automatisch für SQLAlchemy um.

---

## 4. Umgebungsvariablen

**content-hub** → **Variables** → diese Werte setzen:

| Variable | Wert | Pflicht |
|----------|------|---------|
| `SESSION_SECRET` | z. B. `openssl rand -hex 32` | ✅ |
| `ENTRA_MOCK_AUTH` | `false` | ✅ |
| `UPLOAD_DIR` | `/app/data/uploads` | ✅ |
| `IT_ADMIN_EMAILS` | z. B. `mike.mueller@carbonauten.com` | ✅ |
| `INITIAL_ADMIN_EMAIL` | dieselbe E-Mail wie IT-Admin | ✅ |
| `INITIAL_ADMIN_PASSWORD` | sicheres Startpasswort (min. 8 Zeichen) | ✅ |
| `INITIAL_ADMIN_NAME` | optional, z. B. `Mike Mueller` | optional |

**Login:** E-Mail + Passwort auf `/login` (kein Auto-Login mehr).

**Microsoft SSO (später optional):**

| Variable | Wert |
|----------|------|
| `ENTRA_MOCK_AUTH` | `false` |
| `AZURE_TENANT_ID` | Entra App Registration |
| `AZURE_CLIENT_ID` | Entra App Registration |
| `AZURE_CLIENT_SECRET` | Entra App Registration |
| `IT_ADMIN_EMAILS` | z. B. `it@carbonauten.com,admin@carbonauten.com` |
| `DEFAULT_USER_ROLE` | `editor` (Standard für neue Mitarbeiter) |
| `REDIRECT_URI` | `https://app.carbonauten.com/api/auth/callback` (bei Custom Domain) |

`IT_ADMIN_EMAILS` erhält **immer** die Master-Rolle (`it_master`).

Prüfen ob die Variable aktiv ist: `https://app.carbonauten.com/api/health` → `"it_admin_configured": true`

Prüfen: `https://app.carbonauten.com/api/health` → `"password_auth": true`, `"bootstrap_admin_configured": true`

> `INITIAL_ADMIN_PASSWORD` wird bei jedem Deploy für `INITIAL_ADMIN_EMAIL` synchronisiert (Passwort-Reset). Nach dem ersten Login kann die Variable in Railway entfernt werden.

**E-Mail-Einladungen (Mitarbeiterverwaltung → Tab „Einladungen“):**

> **Wichtig:** Railway **Hobby/Free blockiert SMTP** (Port 587). Nutze **Resend** (HTTPS-API) — das ist der empfohlene Weg.

| Variable | Wert | Pflicht |
|----------|------|---------|
| `APP_PUBLIC_URL` | z. B. `https://app.carbonauten.com` | ✅ (für korrekten Einladungslink) |
| `RESEND_API_KEY` | API-Key von [resend.com](https://resend.com) | ✅ (empfohlen auf Railway) |
| `SMTP_FROM_EMAIL` | z. B. `noreply@carbonauten.com` (Domain in Resend verifizieren) | ✅ |
| `SMTP_FROM_NAME` | z. B. `Carbonauten Platform` | optional |
| `INVITE_EXPIRY_DAYS` | `7` (Standard) | optional |

**Resend einrichten (5 Min):**
1. Account auf [resend.com](https://resend.com) anlegen
2. Domain `carbonauten.com` hinzufügen → DNS-Einträge setzen (SPF, DKIM)
3. API Key erstellen → als `RESEND_API_KEY` in Railway
4. `SMTP_FROM_EMAIL` = verifizierte Absender-Adresse (z. B. `noreply@carbonauten.com`)
5. Redeploy → `/api/health` sollte `"email_provider": "resend"` zeigen

### KI-Suche (optional, empfohlen)

Die zentrale Suche funktioniert auch ohne KI (Textsuche + Zusammenfassung). Für **KI-Antworten** und **intelligente Suchbegriffe**:

| Variable | Wert | Beschreibung |
|----------|------|--------------|
| `AZURE_OPENAI_ENDPOINT` | z. B. `https://<resource>.openai.azure.com` | Azure OpenAI Endpoint |
| `AZURE_OPENAI_API_KEY` | API-Key | Azure OpenAI |
| `AZURE_OPENAI_DEPLOYMENT` | z. B. `gpt-4o-mini` | Deployment-Name |

**Alternative (OpenAI direkt):**

| Variable | Wert |
|----------|------|
| `OPENAI_API_KEY` | sk-… |
| `OPENAI_MODEL` | `gpt-4o-mini` (optional) |

**Optional (xAI Grok für Ask-elphen-Modellwahl):**

| Variable | Wert |
|----------|------|
| `XAI_API_KEY` | xai-… |
| `XAI_MODEL` | `grok-3-mini` (optional) |
| `ASK_DEFAULT_MODEL` | `gpt` oder `grok` (Default `gpt`) |
| `ASK_WEB_SEARCH_ENABLED` | `true` (Default) — wenn Plattform leer ist, sucht Ask auch im Internet |
| `OPENAI_ADMIN_API_KEY` | optional, Admin-Key für Kosten-API |
| `OPENAI_MONTHLY_BUDGET_USD` | z. B. `50` — ab Schwellwert Warnung in der Suche (IT-Master) |
| `OPENAI_CREDIT_ALERT_THRESHOLD` | `0.8` (80 % des Budgets, Default) |

Sind GPT und Grok konfiguriert, erscheint unter Ask elphen ein kleines **Modell**-Dropdown (nicht als eigener Tab).

**Internet-Suche:** Findet Ask keine Plattform-Quellen, holt es Web-Snippets und lässt GPT/Grok antworten (Badge „Internet“ + Webquellen-Links). Provider-eigene Suche (OpenAI Responses `web_search` / Grok `search_parameters`) wird bevorzugt, falls der Key das unterstützt.

**ChatGPT-Credits-Alert:** Bei Quota-/Billing-Fehlern von OpenAI erscheint für IT-Master ein Warnbanner. Zusätzlich kann mit Admin-Key + `OPENAI_MONTHLY_BUDGET_USD` proaktiv vor knappem Budget gewarnt werden (OpenAI liefert keinen Restguthaben-Endpunkt für normale Project-Keys).

`/api/health` → `"ai_search_configured": true` wenn gesetzt.

Danach verfügbar:
- **Ask elphen** in der Suche (optional GPT / Grok)
- **Übersetzen** DE / EN / 中文 im Artikel-Editor
- **Zusammenfassen** im Artikel-Editor

Für **semantische Suche** (findet Inhalte auch bei anderer Wortwahl/Sprache als im Original, siehe [ROADMAP.md](./ROADMAP.md#sprint-p--semantische-suche-embeddings--mvp)) zusätzlich:

| Variable | Wert | Beschreibung |
|----------|------|--------------|
| `AZURE_OPENAI_EMBEDDING_DEPLOYMENT` | z. B. `text-embedding-3-small` | eigenes Embedding-Deployment, getrennt vom Chat-Deployment |

**Alternative (OpenAI direkt):** `OPENAI_API_KEY` genügt bereits (s. o.); optional `OPENAI_EMBEDDING_MODEL` (Default `text-embedding-3-small`).

Nach dem Setzen einmal als IT-Master auf **Suche → Suchindex aktualisieren** klicken, um bestehende Inhalte nachzuindexieren — neue/bearbeitete Inhalte werden danach automatisch indexiert.

**SMTP (nur Railway Pro oder anderer Host):**

| Variable | Wert |
|----------|------|
| `SMTP_HOST` | z. B. `smtp.office365.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` / `SMTP_PASSWORD` | Postfach-Zugangsdaten |

Ohne E-Mail-Konfiguration wird die Einladung trotzdem erstellt; der Link erscheint in der Admin-Oberfläche zum manuellen Teilen. Prüfen: `/api/health` → `"email_delivery_configured": true`

**LibreOffice in elphen** (Online-Bearbeitung + Desktop-Downloads):

| Variable | Wert | Beschreibung |
|----------|------|--------------|
| `COLLABORA_URL` | z. B. `https://collabora-….up.railway.app` | Collabora CODE öffentlich — live LibreOffice im Browser (siehe [services/collabora-code/README.md](../collabora-code/README.md)) |
| `LIBREOFFICE_DOWNLOAD_VERSION` | z. B. `26.8.3` | Version der Desktop-Installer-Links auf der LibreOffice-Seite |

Ohne `COLLABORA_URL` bleibt die **LibreOffice**-Seite nutzbar für Desktop-Downloads und das Anlegen leerer ODT/ODS/ODP-Dateien; Online-Bearbeitung in Dateien fällt auf die schreibgeschützte Office-Online-Vorschau zurück.

**Eigener Mail-Server (Mailcow)**, für das Anlegen echter E-Mail-Postfächer/Adressen unter Administration → Mail-Server (siehe [infra/mailcow/README.md](../../infra/mailcow/README.md) zum Aufsetzen):

| Variable | Wert | Beschreibung |
|----------|------|--------------|
| `MAILCOW_API_URL` | z. B. `https://mail.carbonauten.com` | Basis-URL der Mailcow-Instanz |
| `MAILCOW_API_KEY` | API-Key aus Mailcow (Configuration → Access → API) | |
| `MAILCOW_DEFAULT_DOMAIN` | z. B. `carbonauten.com` | Vorausgewählte Domain beim Anlegen neuer Postfächer |

Ohne diese Variablen (und ohne von einem IT-Master in der UI gespeicherte Werte) zeigt die Seite Beispiel-Postfächer im Demo-Modus, damit die UI schon vor dem Server-Setup nutzbar ist.

`DATABASE_URL` kommt aus Schritt 3 (Reference).

---

## 5. Volume für Datei-Uploads

Ohne Volume gehen hochgeladene Dateien bei jedem Redeploy verloren.

1. **content-hub** → **Settings** → **Volumes**
2. **Add Volume**
3. Mount Path: `/app/data/uploads`
4. Redeploy auslösen

---

## 6. Öffentliche Domain

1. **content-hub** → **Settings** → **Networking**
2. **Generate Domain**
3. URL notieren, z. B. `content-hub-production-a1b2.up.railway.app`
4. Im Browser öffnen: `https://content-hub-production-a1b2.up.railway.app`

Health-Check: `https://DEINE-DOMAIN/api/health` → sollte `{"status":"ok"}` zurückgeben.

---

## 7. Erster Test

1. `ENTRA_MOCK_AUTH=false` und Initial-Admin-Variablen gesetzt?
2. Domain öffnen → `/login`
3. Mit `INITIAL_ADMIN_EMAIL` + `INITIAL_ADMIN_PASSWORD` anmelden
4. Oben rechts sollte **IT-Master** stehen
5. Dashboard, Mitarbeiterverwaltung und Abteilungen testen

---

## 8. Microsoft SSO aktivieren

E-Mail/Passwort und Microsoft-Login funktionieren **parallel**. Bestehende Konten werden per E-Mail verknüpft.

### 8.1 Entra App Registration

1. [Entra Admin](https://entra.microsoft.com) → **App registrations** → **New registration**
2. Name: `Unified Carbonauten Platform`
3. Supported account types: **Single tenant** (nur eure Organisation)
4. Redirect URI (Web):

```text
https://app.carbonauten.com/api/auth/callback
https://app.carbonauten.com/api/integrations/microsoft/callback
https://app.carbonauten.com/api/integrations/outlook/callback
```

5. **Register** klicken und notieren:
   - **Application (client) ID**
   - **Directory (tenant) ID**

### 8.2 Client Secret

1. App → **Certificates & secrets** → **New client secret**
2. Secret-Wert kopieren (wird nur einmal angezeigt)

### 8.3 API Permissions

1. App → **API permissions** → **Add a permission** → **Microsoft Graph** → **Delegated**
2. Hinzufügen (Delegated): `openid`, `profile`, `email`, `User.Read`
3. Für **M365-Verwaltung** zusätzlich **Application**: `User.Read.All`, `User.ReadWrite.All`, `Directory.Read.All`, `Organization.Read.All`
4. **Grant admin consent** für die Organisation

### 8.4 Railway Variables (zusätzlich)

| Variable | Wert |
|----------|------|
| `AZURE_TENANT_ID` | Directory (tenant) ID |
| `AZURE_CLIENT_ID` | Application (client) ID |
| `AZURE_CLIENT_SECRET` | Client Secret |
| `APP_PUBLIC_URL` | `https://app.carbonauten.com` |
| `ENTRA_MOCK_AUTH` | `false` |
| `IT_ADMIN_EMAILS` | `mike.mueller@carbonauten.com` |

> `APP_PUBLIC_URL` ist wichtig bei Custom Domain. Die Redirect-URI wird daraus automatisch gebildet.

Alternativ statt `APP_PUBLIC_URL`:

```text
REDIRECT_URI=https://app.carbonauten.com/api/auth/callback
```

### 8.5 Testen

1. Redeploy abwarten
2. `https://app.carbonauten.com/api/health` prüfen:
   - `"microsoft_auth": true`
   - `"sso_redirect_uri": "https://app.carbonauten.com/api/auth/callback"`
3. `/login` öffnen → **Mit Microsoft anmelden**
4. Mit M365-Konto anmelden
5. IT-Master-E-Mails erhalten automatisch die Master-Rolle

Beim ersten Microsoft-Login wird das Konto **automatisch angelegt** (Self-Service). Existiert bereits ein Konto mit derselben E-Mail (Passwort-Login), wird es **verknüpft** — Passwort-Login bleibt optional nutzbar.

---

## 9. Multichannel-Veröffentlichung (Sprint 4)

Unter `/publish` können veröffentlichte Artikel an **Teams**, **Outlook** und **Notion** gesendet werden.

### Mock-Modus (Standard ohne Graph/Notion)

| Variable | Wert |
|----------|------|
| `PUBLISH_MOCK_MODE` | `true` |

Kanäle werden simuliert — gut zum Testen der UI und Historie.

### Produktion (Microsoft Graph + Notion)

**Graph Application Permissions** (Admin Consent):

| Permission | Zweck |
|------------|-------|
| `ChannelMessage.Send` | Teams-Kanal-Nachrichten |
| `Mail.ReadWrite` | Outlook-Entwürfe + persönliches Postfach |
| `Files.Read` | Persönliches OneDrive (Dateien-Tab) |
| `Calendars.ReadWrite` | Persönlicher Outlook-Kalender (Kalender-Tab) |

| Variable | Wert |
|----------|------|
| `PUBLISH_MOCK_MODE` | `false` |
| `AZURE_TENANT_ID` / `AZURE_CLIENT_ID` / `AZURE_CLIENT_SECRET` | wie SSO |
| `TEAMS_TEAM_ID` | Teams Team-ID |
| `TEAMS_CHANNEL_ID` | Teams Kanal-ID |
| `OUTLOOK_SENDER_ID` | User-ID oder E-Mail des Absenders |
| `NOTION_API_KEY` | Notion Integration Token |
| `NOTION_DATABASE_ID` | Notion Datenbank-ID |

Kanäle können zusätzlich in der App unter **Veröffentlichen** (IT-Master) konfiguriert werden.

`/api/health` zeigt: `publish_mock_mode`, `graph_publish_configured`, `notion_configured`

---

## 10. Dateien: SharePoint + OneDrive

Unter `/files` gibt es drei Quellen: **Plattform**, **SharePoint**, **OneDrive**.

### OneDrive (empfohlen, pro User)

1. Entra → Delegated Permission: `Files.Read` (+ Admin Consent)
2. Redirect URI (falls noch nicht): `…/api/integrations/outlook/callback`
3. In der App unter **Dateien → OneDrive** oder **Kalender** → **OneDrive & Outlook verbinden**
4. Danach erscheinen echte OneDrive-Ordner/Dateien
5. Bei Word/Excel/PowerPoint: **Öffnen** → Office Online Panel (Vorschau + **In Office Online bearbeiten**)

Keine extra Railway-Variable nötig (nutzt `AZURE_*` + `APP_PUBLIC_URL`).

### Office Online

- OneDrive/SharePoint: Graph Embed-Link für Vorschau, `webUrl` zum Bearbeiten in Microsoft 365
- Plattform-Uploads: kurzlebige Public-Preview-URL (`/api/files/public-preview`) + Office Online Viewer (nur Ansicht, kein Speichern zurück)
- `APP_PUBLIC_URL` muss öffentlich erreichbar sein, sonst funktioniert die Viewer-Vorschau für Plattform-Dateien nicht

### SharePoint (Firmenbibliothek)

| Variable | Wert |
|----------|------|
| `FILES_BROWSE_MOCK_MODE` | `false` |
| `SHAREPOINT_SITE_URL` | z. B. `https://carbonauten.sharepoint.com/sites/Firmendokumente` |
| `SHAREPOINT_DISPLAY_NAME` | `Firmendokumente` |
| `SHAREPOINT_DRIVE_ID` | optional |
| `AZURE_*` | wie SSO |

**Graph Application Permission:** `Files.Read.All` (+ Admin Consent)

Unter **Zertifikate** können Dateien aus dieser Bibliothek importiert werden (`/api/certificates/import-from-sharepoint`). Im Mock-Modus gibt es den Demo-Ordner „Zertifikate“.

**CA Auto-Import:** PEM/CRT über **SSL-Datei importieren**; optional `LETSENCRYPT_LIVE_DIR`, `AZURE_KEY_VAULT_URL` (+ Entra) oder `KEY_VAULT_MOCK_MODE=true`.

### Mock / Vorschau

Wenn OneDrive nicht verbunden ist bzw. SharePoint nicht konfiguriert:

| Variable | Wert |
|----------|------|
| `FILES_BROWSE_MOCK_MODE` | `true` (Default) |

Ordner und Dateien sind klickbar (Demo). Für Produktion OneDrive verbinden / SharePoint-Variablen setzen.

`/api/health` → `sharepoint_configured`, `files_browse_mock_mode`

---

## 11. China-Sync (Sprint 5, EU-Seite)

Für den Datenaustausch mit der China-Instanz auf der **EU**-Railway-App:

| Variable | Beispiel | Zweck |
|----------|----------|-------|
| `DEPLOYMENT_REGION` | `eu` | Regionskennung |
| `STORAGE_BACKEND` | `local` | Dateispeicher (EU: lokal/Volume) |
| `SYNC_PEER_URL` | `https://platform.cn.carbonauten.com` | China-Instanz |
| `SYNC_PEER_REGION` | `cn` | Partner-Region |
| `SYNC_API_KEY` | gemeinsames Geheimnis | Sync-Auth (gleicher Wert in CN) |

IT-Master: **Dashboard** → **Regionalsync** → manuell starten.

Details: [DEPLOY-CHINA.md](./DEPLOY-CHINA.md)

`/api/health` → `deployment_region`, `sync_configured`, `sync_peer_region`

---

## 12. Workflow & Audit (Sprint 6)

Artikel-Freigabe und Audit-Log sind ohne Extra-Konfiguration aktiv.

- Redakteure: Entwurf → **Zur Prüfung einreichen**
- IT-Master: **Freigaben** (`/workflow`) — sofort oder mit Termin veröffentlichen
- Zertifikatserneuerung: Freigabe durch IT-Master oder Rolle `certificate_manager`
- Audit-Log: `/audit` (nur IT-Master)

Siehe [WORKFLOW.md](./WORKFLOW.md) und `GET /api/monitor/summary` für IT-Monitoring.

---

## Kosten

| Phase | Kosten |
|-------|--------|
| Trial / neues Konto | oft ~$5 Guthaben |
| Leichte interne Nutzung | ~$0–5/Monat |
| Tägliche Team-Nutzung | ~$10–20/Monat |

**Tipp:** In Railway → **Usage** den Verbrauch im Blick behalten.

---

## Updates deployen

Push auf `main` (Pfad `services/content-hub/**`) → Railway baut automatisch neu.

Oder manuell: Service → **Deployments** → **Redeploy**.

---

## 11. Shop-Domain fuckco2.shop (produktiv)

Der Shop läuft auf derselben Railway-App wie `app.carbonauten.com`.

### DNS
1. Railway → **Custom Domain** → `fuckco2.shop` (+ optional `www`)
2. STRATO DNS: CNAME/ALIAS auf Railway-Target

### Produktive Env-Variablen

| Variable | Zweck |
|----------|--------|
| `SHOP_CONTACT_EMAIL` | Bestellbenachrichtigungen |
| `SHOP_STRIPE_SECRET_KEY` | Stripe Kartenzahlung (`sk_live_…`) |
| `SHOP_STRIPE_PUBLISHABLE_KEY` | optional, Frontend-Info |
| `SHOP_STRIPE_WEBHOOK_SECRET` | optional, Webhook |
| `SHOP_SHIPPING_CENTS` | Versandkosten in Cent (z. B. `590`) |
| `SHOP_FREE_SHIPPING_FROM_CENTS` | Gratisversand ab Betrag |
| `SHOP_BANK_IBAN` / `SHOP_BANK_BIC` / `SHOP_BANK_NAME` / `SHOP_BANK_HOLDER` | Rechnungskauf |
| `SHOP_IMPRESSUM` / `SHOP_PRIVACY` / `SHOP_TERMS` | Rechtstexte (Plaintext) |
| `SHOP_CO2_CREDITS_PER_EURO` | CO₂ Credits je vollen Euro Bestellwert (Default `1`) |
| `SHOP_RETURN_WINDOW_DAYS` | Retourenfrist in Tagen ab bezahlt/versendet (Default `30`) |
| `REPUTATION_CRAWL_ENABLED` | Web-Reputation-Crawler an/aus (Default `true`) |
| `REPUTATION_CRAWL_INTERVAL_HOURS` | Automatischer Crawl-Abstand (Default `6`) |
| `REPUTATION_BRAND_TERMS` | Markenbegriffe für On-Brand-Filter, komma-getrennt (Default `carbonauten GmbH,carbonauten,FuckCo2,fuckco2,碳基科技`) |
| `REPUTATION_PEOPLE` | Personen für LinkedIn-Suche, komma-getrennt (Default `Torsten Becker`) |
| `REPUTATION_LOOKBACK_DAYS` | Datierte Treffer älter als das werden verworfen (Default `90`); `0` deaktiviert das Zeitfenster. Gilt nur für Quellen mit echtem Datum (Google News RSS inkl. WordPress-Feed-Fallback) — DuckDuckGo-Treffer haben kein Datum und werden nie herausgefiltert. |
| `SHOP_REQUIRE_ACCOUNT_CHECKOUT` | `true` = Checkout nur mit Kundenkonto |
| `SHOP_ADMIN_EMAIL` / `SHOP_ADMIN_PASSWORD` / `SHOP_ADMIN_NAME` | optional; sonst = `INITIAL_ADMIN_*` — Master-Konto für Shop-Login |
| `SHOP_BOT_PROTECTION_ENABLED` | Bot-Schutz an/aus (Default `true`) — Rate-Limit + Honeypot |
| `SHOP_TURNSTILE_SITE_KEY` / `SHOP_TURNSTILE_SECRET_KEY` | optional Cloudflare Turnstile Captcha |
| `SHOP_ANALYTICS_ENABLED` | Shop-Seitenaufrufe speichern (Default `true`, nur mit CMP-Analytics-Consent) |

**Master-Konto:** Dein Platform-IT-Master (`INITIAL_ADMIN_EMAIL` + Passwort) gilt auch für den Shop-Login unter `https://www.fuckco2.shop/login`.

**Mitarbeiter:** Jeder aktive Platform-Mitarbeiter mit Passwort kann sich im Shop mit derselben E-Mail/Passwort anmelden (Konto wird beim ersten Login angelegt).

**Shop-Kunden:** Registrierung unter `/shop/login` bzw. Domain-Root. Credits werden bei Status `paid`/`fulfilled` gutgeschrieben.

**Mitarbeiter:** In der Mitarbeiterverwaltung Spalte **Shop-Produkte** (ein/aus) steuert Sichtbarkeit von Shop-Produkte, Bestellungen und Shop-Kunden.

**Bot-Schutz:** Login, Register und Checkout sind rate-limitiert; Honeypot-Felder blocken einfache Bots. Optional Turnstile per Env.

**Monitoring:** Platform → Shop → **Monitoring** (nur IT-Master/Admins) zeigt Seitenaufrufe (nur wenn Besucher Analytics im Cookie-Banner erlaubt haben).

**Stripe Webhook:** `https://fuckco2.shop/api/shop/stripe/webhook` Event `checkout.session.completed`

### Betrieb
- Produkte: Platform → **Shop-Produkte**
- Bestellungen: Platform → **Bestellungen**
- Monitoring: Platform → **Monitoring**
- Vorschau: `https://app.carbonauten.com/shop`
- Ohne Stripe-Key fällt Kartenzahlung auf **Rechnung** zurück

---

## 13. Digitale Signaturen (Documenso)

Im Dateimanager ("Dateien") können PDFs direkt in der Plattform digital
signiert werden - über ein self-hostetes
[Documenso](https://documenso.com) (Open Source, AGPL), analog zu Collabora
für Live-Editing. Eigener Railway-Service, root directory
`services/documenso` - siehe [services/documenso/README.md](../documenso/README.md)
für das vollständige Setup (eigenes Postgres-Plugin, selbstsigniertes
`.p12`-Zertifikat, SMTP).

**content-hub** → **Variables**, sobald `services/documenso` deployt ist:

| Variable | Wert | Pflicht |
|----------|------|---------|
| `DOCUMENSO_BASE_URL` | öffentliche URL des Documenso-Services | ✅ |
| `DOCUMENSO_API_KEY` | API-Token aus Documenso → Team Settings → API Tokens | ✅ |
| `DOCUMENSO_WEBHOOK_SECRET` | beliebiger langer Zufallsstring, identisch in Documenso als Webhook-Secret für `https://<content-hub-domain>/api/documenso/webhook` konfiguriert | ✅ |

> **Noch nicht gegen eine echte Instanz verifiziert:** ob eingebettetes
> Signieren (iFrame) bei Self-Hosting kostenlos verfügbar ist oder einen
> bezahlten Documenso-"Teams"-Plan braucht, und der exakte Endpoint zum
> Herunterladen der fertig signierten PDF. Beides ist im Code
> (`documenso_service.py`, `DocumentSignPanel.tsx`) als TODO markiert - siehe
> PR-Beschreibung.

---

## Troubleshooting

| Problem | Lösung |
|---------|--------|
| Build schlägt fehl | Root Directory = `services/content-hub` prüfen |
| DB-Verbindung fehlgeschlagen | Postgres-Service läuft? `DATABASE_URL` als **Reference** vom Postgres-Service verknüpfen (nicht leer lassen) |
| Login redirect error | Domain generiert? `RAILWAY_PUBLIC_DOMAIN` wird auto gesetzt |
| Dateien weg nach Deploy | Volume `/app/data/uploads` mounten |
| 502 Bad Gateway | Logs unter **Deployments** → letzter Deploy → **View Logs** |
