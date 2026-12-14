# AGENTS.md

## Commands

```bash
# Run dev server
python manage.py runserver

# Run all tests (no DB required)
pytest

# Run specific test file
pytest results/tests/test_views.py -v

# Apply Django migrations (ochecklist + meosmip tables + results tables managed by Django)
python manage.py migrate

# Serve static files (prod)
python manage.py collectstatic

# Create mop* tables / add missing columns (e.g. mopCompetitor.card, mopCompetition.livelox/logo)
python manage.py setup_db
#   --dry-run       show SQL without executing
#   --force         drop existing tables first (DANGEROUS, incompatible with --dry-run)
#   --fake-initial  mark tables as created in django_migrations (existing DBs)

# Import an IOF Data Standard v3 ResultList (full replacement, like MOPComplete)
python manage.py import_iof resultats.xml --cid 12
python manage.py import_iof resultats.xml --cid 12 --race 2 --dry-run
#   --use-event-metadata  use IOF event name/date/organizer/homepage
#   --yes                 skip the interactive confirmation

# JavaScript unit tests (jest — config dans package.json, à la racine)
#   npm install       # 1 fois, crée node_modules/ (gitignoré)
npx jest results/tests/test_site_js.test.js
npm run test:js

# Translations (fr = source language → en/de/sv catalogs, gettext required)
python manage.py makemessages -l en -l de -l sv   # after marking new strings
python manage.py compilemessages                  # *.mo ignored by git — required at deploy
```

## Architecture

- **Three Django apps** inside `MeOSDjango/` project:
  - **`results/`** — MeOS live results (main app)
  - **`ochecklist/`** — O'checklist Android app YAML report receiver
  - **`meosmip/`** — serveur MIP interrogé par MeOS (relais des puces et DNS)
- **`results/`** — MeOS tables `mop*` are NOT managed by Django (models use `managed=False`). MeOS creates and manages them directly (tables can also be created with `setup_db`). Django manages only `MeosTutorial` and `CompetitionConfig` (`db_table = results_competitionconfig`), with migrations `0001`→`0012` (some migrations are historical leftovers of former `mop*` models; `0008` ne met à jour que l’état Django pour les clés primaires composites, aucun SQL ; `0009` ajoute `CompetitionConfig.score_race` pour les courses au score ; `0010` ajoute `CompetitionConfig.ochecklist_token`, secret de la page O'checklist ; `0011` ajoute `CompetitionConfig.ochecklist_code`, code court de l'URL d'envoi `/o/<code>` ; `0012` n'altère que le `help_text` de `score_race` — état Django, aucun SQL).
- **`ochecklist/`** — Tables ARE managed by Django (`managed=True`), with standard `0001_initial.py`, `0002` (adds `OchecklistRunner.start_type`, `OchecklistChangeLog.ticked_off`) and `0003` (adds `OchecklistReport.cid`).
- **`meosmip/`** — Tables ARE managed by Django (`managed=True`), migration `0001` : `MipRaceConfig` (`cid` → `relay_dns`, opt-in par course) et `MipUpdate` (file d’attente des puces/statuts lue par MeOS).
- **MOP endpoint**: `POST /mop/update/` (XML, from MeOS) — app `results/`
- **MIP endpoint**: `GET /mip/<api_key>/` (URL secrète, aucun mot de passe) **ou** `GET /mip/` (en-têtes `Pwd`/`Competition` : clé API de la course ou `MOP_PASSWORD` global + numéro de course) — app `meosmip/` ; répond un document `MIPData` avec les mises à jour postérieures au curseur `lastid` (en-tête `lastid` ou paramètre `?lastid=`), une `<entry>` par concurrent regroupant `<card>` et/ou `<status>`
- **Health endpoint**: `GET /health/` ou `GET /health` (mêmes deux notations que `mop/update`, sans 301 `APPEND_SLASH`) — `results.health_check`, nom `results:health_check` ; `SELECT 1` sur la DB, répond `200 {"status": "ok", "db": "ok"}` ou `503 {"status": "error", "db": "error"}`
- **O'checklist endpoint**: `POST /o/<code>` **ou** `POST /o/<code>/` (YAML v1.5/v1.6, from O'checklist Android app) — app `ochecklist/`
  - Le **code d'envoi** (`CompetitionConfig.ochecklist_code`, 8 caractères sans ambiguïté) est propre à la course et sert uniquement à l'URL courte `/o/<code>` saisie à la main dans l'application. La **page de suivi** utilise le jeton long `/ochecklist/<token>/` (détail `/ochecklist/<token>/<id>/`, coureur `/ochecklist/<token>/runner/<id>/`). L’ancienne page générique `/ochecklist/` et l’ancienne URL `/ochecklist/update/<token>` n’existent plus ; jeton et code sont générés à la première ouverture de `/gestion-course/<token>/` (`ensure_ochecklist_credentials`) et régénérables ensemble depuis cette page.
  - Les rapports orphelins (`cid=NULL`, antérieurs à la migration `0003`) restent visibles uniquement dans l’admin Django.
  - Accepts the app's full and incremental reports: `Runner.StartType` (`Fixed`/`Free`), `ChangeLog.TickedOff`, `DNS`, `LateStart`, `NewCard`, `Comment`, `NewRunner`
  - Upserts runners by IOF id, then bib, then name; a partial report never deletes absent runners
  - **Pointage « présent » adhésif (téléphones en parallèle)** : tous les téléphones d'une course envoient la liste complète et passent automatiquement un coureur non pointé en DNS quand il sort de leur fenêtre de départ ; l'ordre de réception ne doit donc pas décider du statut. Un coureur confirmé présent — pointé `ChangeLog.TickedOff` ou `Late start` (présent = a été vu parti) — ne redescend jamais `DNS` : le statut et l'horodatage `DNS` du rapport sont ignorés, et un `TickedOff: null` venu d'un téléphone qui n'a pas pointé n'efface pas le pointage acquis. Un coureur jamais pointé (y compris `Started OK` par défaut) peut toujours recevoir un `DNS`, et un coureur absent peut toujours redevenir présent. Le relais MIP suit automatiquement : il lit l'état fusionné du rapport.
  - Supports `Content-Encoding: gzip` decompression
  - Verifies `Content-Digest` header (SHA-256/512, MD5)
  - Optional auth via custom header (`OCHECKLIST_HEADER_KEY` / `OCHECKLIST_HEADER_VALUE`)
  - Malformed bodies (invalid UTF-8/YAML, `Data` not a list, missing `Name`/`StartStatus`/`Created`, unknown status) return `400` instead of `500`
  - `DATA_UPLOAD_MAX_MEMORY_SIZE` is raised to 10 MB for full large-event reports; gzip output is capped at 10 MB (`413` beyond)
  - Les pages `/ochecklist/<token>/` et `/ochecklist/<token>/<report_id>/` se rafraîchissent automatiquement : `GET /ochecklist/<token>/version/` (nom `ochecklist_version`) renvoie `{"version": "..."}`, avec `?report=<id>` pour limiter l'empreinte à un rapport. `COUtils.initAutoRefresh` (`site.js`) interroge l'endpoint toutes les 5 s et recharge la page dès que l'empreinte change ; le polling est suspendu quand l'onglet est caché et aucun rechargement n'a lieu pendant une sélection de rapports à supprimer.
- **Relais O'checklist → MeOS (MIP)** : après chaque rapport (complet ou incrémental), `meosmip/relay.py` rapproche chaque coureur du rapport d’un concurrent `mopCompetitor` — ID IOF numérique (avec garde-fou sur le nom), puis dossard, puis ancienne puce, puis nom exact normalisé ; seul un candidat unique est retenu (ambiguïté = ignoré). Les changements de puce (`NewCard`) sont toujours mis en file ; les statuts DNS ne le sont que si `MipRaceConfig.relay_dns` est activé pour la course (`<status>NS</status>` pour poser un DNS, `OK` pour l’effacer dès que le coureur prend le départ). Le relais est idempotent : il compare à l’état courant de MeOS et annule les mises à jour en attente devenues obsolètes. `MipUpdate` sert d’outbox ; `GET /mip/…` regroupe les lignes restantes par concurrent et renvoie le curseur `lastid` (le client peut rejouer une réponse perdue, la vue filtre les changements déjà appliqués).
- **IOF import**: `results/iof_importer.py` converts an IOF Data Standard v3 `ResultList` into an in-memory MOP `MOPComplete` document, then calls `process_mop_xml` — same transaction, frozen check, full replacement and `organizer`/`livelox`/`logo` preservation as MeOS (a site-managed value is never blanked by an import; an explicit non-empty value from MeOS/IOF still wins). Entry points: « Fichier IOF XML » panel of the private management page `/gestion-course/<token>/?mode=iof` (`RaceManageView`, embedded form), dedicated page `/gestion-course/<token>/importer-iof/` (`RaceImportIofView`, kept for bookmarks/no-JS, same `_iof_import_panel.html` partial) and command `python manage.py import_iof`. Supports individual and relay results; `Complete`/`Snapshot` only (`Delta` rejected); one race per import; site metadata preserved unless `--use-event-metadata`/the form checkbox is used. No schema change or migration.
- **i18n**: French is the source language; catalogs for `en`/`de`/`sv` live in `locale/<lang>/LC_MESSAGES/django.po` (`LOCALE_PATHS`). **No `i18n_patterns`** — URLs are identical in every language (MeOS links, `/gestion-course/<token>/`, APIs, CSV). Language is carried by the `co_lang` cookie (`LocaleMiddleware` + built-in `set_language` view on `/i18n/setlang/`), chosen via the SVG flag selector in `base.html` (browser `Accept-Language` on first visit). Shared JS strings are injected from templates (`COUtils.setStrings`, `LiveResults.init({ strings })`); `pgettext('mopstatus', …)` avoids collisions with Django's core catalogs (e.g. `PM` → « Après-midi »). CSV headers, MOP protocol responses and DB content stay French on purpose.
- **Django admin** — habillé de la charte du site (« skin », structure admin conservée) :
  - `templates/admin/base_site.html` (dossier `TEMPLATES['DIRS']`, seul endroit prioritaire sur `django.contrib.admin`, 1er dans `INSTALLED_APPS`) : marque (logo club + `SITE_NAME`), lien « Retour au site », chargement de `site.css` + `admin.css` + `admin-theme.js`, retrait de `admin/js/theme.js`
  - `results/static/results/css/admin.css` : pont des variables de l'admin (`--primary`, `--header-bg`, `--button-bg`, messages, tableaux…) vers les tokens `--co-*` de `site.css` — polices, couleurs, cartes et mode sombre suivent automatiquement
  - `results/static/results/js/admin-theme.js` : thème sombre **partagé avec le site** (clé `co-theme` de `localStorage`) ; le bouton natif `.theme-toggle` conservé sur les pages de mot de passe est branché sur la même clé
  - **Fiche course (`CompetitionConfig`)** : fieldset « Informations de la course » portant les champs de `mopCompetition` **« Organisateur / club »**, site web de l'organisateur, lien Livelox et logo (lus et reportés sur la ligne `cid, id=1` par `CompetitionConfigAdminForm.save_competition_fields`) ; `organizer` survit aux imports MeOS/IOF (un import ne l'efface jamais, une valeur explicite non vide reste prioritaire, cf. `PRESERVED_COMPETITION_FIELDS`). Panneau « MIP et O'checklist » (`results/templates/admin/results/competitionconfig/_mip_panel.html`) avec liens de gestion, page de suivi O'checklist, URL d'envoi courte, URL du serveur MIP, état de `MipRaceConfig` et compteur de la file ; boutons pour générer/régénérer le lien de gestion, les accès O'checklist et la clé API, activer/désactiver le relais DNS, et supprimer la configuration MIP. Une course créée dans l'admin reçoit automatiquement `api_key`, `manage_token`, `ochecklist_token` et `ochecklist_code` (`save_model` → `_generate_missing_credentials`) ainsi qu'une `MipRaceConfig` (`ensure_race_config`). La configuration MIP est également créée lors de la génération/régénération des accès O'checklist ; le lien « Ouvrir dans l'admin » pointe vers la fiche `MipRaceConfig` existante ou vers le formulaire de création prérempli (`?cid=…`) si elle manque. Actions groupées équivalentes sur le changelist (`regenerate_api_keys`, `regenerate_ochecklist_access`, `delete_mip_config`). La suppression « Données MOP » efface aussi la configuration et la file MIP.
  - `MipRaceConfigAdmin.save_model` synchronise le relais DNS modifié depuis l'admin MIP (purge des statuts en attente à la désactivation, rejeu du dernier rapport à l'activation), comme la page de gestion.
  - Tests : `results/tests/test_admin_skin.py` (rendu de `/admin/login/` sans DB), `results/tests/test_admin.py` (panneau MIP, actions, secrets) et `meosmip/tests/test_admin.py` (synchro du relais DNS).

## Testing

- Python tests run **without a database** — DB is fully mocked via `unittest.mock` (see `results/tests/conftest.py`)
- Tests are **environment-independent**: `results/tests/conftest.py` neutralizes the prod-only settings coming from the server `.env` (`SECURE_SSL_REDIRECT` active under `DEBUG=0`, `PUBLIC_SITE_URL`) — without it, every `client.*` test fails **only on the server** (301 to `https://testserver/…`, empty body, no `co_lang` cookie) and absolute-URL assertions miss `http://testserver/…`. Reproduce server conditions with `DEBUG=0 PUBLIC_SITE_URL=… ALLOWED_HOSTS=… pytest`
- `pytest.ini` adds `--cov=results --cov=ochecklist --cov=meosmip` (coverage)
- `results/tests/test_i18n.py` — language selector, `set_language` cookie, URL invariance; tests asserting *translated* content skip themselves when `compilemessages` has not been run (`locale/*/LC_MESSAGES/django.mo` is gitignored)
- JavaScript unit tests for `site.js` (COUtils): `npx jest results/tests/test_site_js.test.js` (or `npm run test:js`) — run **from the repo root**; jest + jest-environment-jsdom are devDependencies of the root `package.json` (`testEnvironment: "jsdom"`), `node_modules/` is gitignored (`npm install` once after cloning)

## Config

- `MeOSDjango/settings.py` (**tracked**) imports `MeOSDjango/dev_settings.py` (try/except) — real local/server values (DB credentials, keys)
- `dev_settings.py` is **untracked/gitignored**: copy `MeOSDjango/dev_settings.example.py` (generic template) and fill in real values
- `settings.py` reads `.env` at the project root when present (gitignored, built-in `KEY=value` parser, no dependency); a variable actually set in the process environment always wins over `.env`
- Production differences live in the server-side `.env` (never deployed by git — create it manually **before** restarting): `DEBUG=0`, `ALLOWED_HOSTS=domain.tld`, `PUBLIC_SITE_URL=…` — local: no `.env` → `DEBUG=True`, `ALLOWED_HOSTS=['*']`
- `DEBUG`/`ALLOWED_HOSTS` are env-driven → the `if not DEBUG` HTTPS/HSTS block activates only in production
- Configurable via env vars: `DEBUG`, `ALLOWED_HOSTS`, `MOP_PASSWORD`, `SITE_NAME`, `SITE_SUBTITLE`, `SITE_LOGO_URL`, `CLUB_NAME`, `ORG_LOGO`, `CLUB_COLOR_PRIMARY`, `CLUB_COLOR_ACCENT`, `PUBLIC_SITE_URL`, `ENABLE_RACE_CREATION`, `OCHECKLIST_HEADER_KEY`, `OCHECKLIST_HEADER_VALUE`
- Optional: `ORG_LOGO` — **nom de fichier seul** du logo du club affiché avant la vignette `CLUB_NAME` du bandeau d'accueil ; le dossier `results/static/results/img/` est imposé par le code, défaut `logo-cocs.svg`, vide = aucun logo
- Required: `MOP_PASSWORD` must match MeOS Online config
- Optional: `OCHECKLIST_HEADER_KEY` / `OCHECKLIST_HEADER_VALUE` for O'checklist endpoint auth
- Optional: `ENABLE_RACE_CREATION` (default enabled; `0`/`false` → `/creer-course/` returns 404 and the nav link is hidden; `/gestion-course/<token>/` keeps working)

## Project Structure

```
MeOSDjango/
├── manage.py                          # Django CLI
│
├── .env                               # Différences local/prod (DEBUG, ALLOWED_HOSTS…) —
│                                      #   gitignoré, jamais déployé : à créer à la main sur le serveur
│
├── org_logo/                          # Logos d'organisateur (créé à la volée, ignoré par git)
│   │                                  #   logo-<hex>.svg|png|jpg = badges page d'accueil (colonne mopCompetition.logo)
│   │                                  #   site.svg|png|jpg|jpeg  = logo barre de nav / héros (tag {% site_logo %})
│
├── templates/                         # Templates du projet — TEMPLATES['DIRS'] (prioritaires sur
│   │                                  #   django.contrib.admin, 1er dans INSTALLED_APPS : une
│   │                                  #   surcharge posée dans results/templates/ serait ignorée)
│   └── admin/
│       └── base_site.html             # Admin habillé de la charte du site (site.css + admin.css,
│                                      #   thème sombre partagé via la clé « co-theme »)
│
├── MeOSDjango/                        # Configuration Django
│   ├── __init__.py
│   ├── settings.py                    # Paramètres principaux (versionnés, DEBUG/ALLOWED_HOSTS via env)
│   ├── dev_settings.py                # Valeurs réelles (DB, clés) — gitignoré, importé par settings.py
│   ├── dev_settings.example.py        # Gabarit versionné à copier-remplir
│   ├── urls.py                        # Routage principal (inclut results/ + ochecklist/ + meosmip/)
│   ├── asgi.py
│   └── wsgi.py
│
├── results/                           # App Django — Résultats MeOS
│   ├── models.py                      # Mop* (managed=False, PK composites) + CompetitionConfig,
│   │                                  # MeosTutorial (managed=True)
│   ├── services.py                    # Business logic (no HTTP)
│   ├── utils.py                       # Secrets de course + URL absolues (PUBLIC_SITE_URL)
│   ├── views.py                       # Django views
│   ├── mop_views.py                   # MOP XML endpoint
│   ├── mop_receiver.py                # XML parser
│   ├── iof_importer.py                # IOF Data Standard v3 ResultList → MOPComplete
│   ├── race_views.py                  # Création/gestion de course + import IOF
│   ├── meos_checker.py                # MeOS data validation
│   ├── verifie_moi.py                 # Data verification
│   ├── classViews.py                  # Class-based views (TutoView)
│   ├── context_processors.py          # Global context (SITE_NAME, etc.)
│   ├── forms.py                       # MeosFileForm + règles R1–R8 + IofImportForm
│   ├── admin.py                       # CompetitionConfig + MeosTutorial (Mop* non enregistrés : PK composites)
│   ├── apps.py
│   ├── urls.py
│   ├── management/commands/
│   │   ├── setup_db.py                # Crée les tables mop* / colonnes manquantes
│   │   └── import_iof.py              # Import CLI d'un fichier IOF ResultList
│   ├── templatetags/
│   │   ├── __init__.py
│   │   └── meos_tags.py               # Custom template filters/tags
│   ├── static/results/                # CSS (site.css, dark.css, admin.css…), JS (site.js,
│   │                                  # admin-theme.js, results-splits.js…), images, fonts
│   ├── templates/results/             # Django templates (dont race_import_iof.html)
│   ├── templates/admin/results/       # Surcharge change_form CompetitionConfig (panneau MIP/O'checklist, bouton MOP)
│   ├── migrations/                    # 0001–0012 (mop* historiques + modèles Django-managed)
│   └── tests/                         # Suite pytest (DB mockée) + test_site_js.test.js (jest)
│       ├── conftest.py
│       ├── test_iof_importer.py
│       ├── test_iof_views.py
│       └── test_*.py
│
├── ochecklist/                        # App Django — Rapports de départ O'checklist
│   ├── models.py                      # OchecklistReport, OchecklistRunner,
│   │                                  # OchecklistChangeLog (managed=True) ; cid sur le rapport
│   ├── views.py                       # ochecklist_update (POST, code court), race_home,
│   │                                  # report_detail, runner_detail, report_version, clear_reports
│   ├── urls.py                        # /ochecklist/<token>/… (page de suivi)
│   ├── upload_urls.py                 # /o/<code>[/] (envoi Android, URL courte)
│   ├── admin.py                       # Admin Django (3 modèles)
│   ├── apps.py
│   ├── migrations/
│   │   ├── __init__.py
│   │   ├── 0001_initial.py            # Schéma initial des tables
│   │   ├── 0002_...py                 # start_type + ticked_off (YAML v1.6)
│   │   └── 0003_...py                 # cid (rapports rattachés à une course)
│   ├── tests/                         # test_admin, test_helpers, test_models,
│   │                                  # test_urls, test_views
│   └── templates/ochecklist/
│       ├── base.html                  # Template de base
│       ├── race_home.html             # Suivi des rapports d'une course + URL d'envoi
│       ├── report_detail.html         # Détail rapport (runners, statuts)
│       └── runner_detail.html         # Détail coureur
│
├── meosmip/                           # App Django — Serveur MIP (MeOS tire puces/DNS)
│   ├── models.py                      # MipRaceConfig (relay_dns), MipUpdate (outbox)
│   ├── services.py                    # Config course (ensure/set), curseur lastid, purge
│   ├── relay.py                       # Rapport O'checklist → file MIP (matching idempotent)
│   ├── utils.py                       # XML MIPData + normalisation nom/puce/dossard
│   ├── views.py                       # GET /mip/[/<api_key>/], auth Pwd/Competition
│   ├── urls.py
│   ├── admin.py                       # MipRaceConfig/MipUpdate + synchro du relais DNS
│   ├── apps.py
│   ├── migrations/0001_initial.py     # Tables MIP (managed=True)
│   └── tests/                         # test_views, test_relay, test_services,
│                                      # test_utils, test_urls, test_admin
│
├── docs/                              # Exemples MOP (example0001.xml, protocole /mip/)
├── pytest.ini                         # Configuration pytest (dont --cov)
├── requirements.txt                   # Dépendances Python
├── .github/                           # Issue templates, SECURITY.md
│
├── LICENSE                            # GPL-3.0
├── AUTHORS.md
├── CHANGELOG.md
├── CLA.md
├── CODE_OF_CONDUCT.md
├── CONTRIBUTING.md
├── AGENTS.md                          # Ce fichier
└── README.md
```
