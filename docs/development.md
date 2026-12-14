# ELYSION — guide technique (développement)
Plateforme d'IA privée pour entreprises (on-premise / hybride). État : **Sprint 8 — déploiement** (MVP complet : RAG documents + e-mails, sécurité, interface, Ollama/Qwen3 `qwen3-4b-elysion`).

**Installation en production : `docs/installation.md`** (Docker Compose, Nginx/TLS, PostgreSQL + pgvector, sauvegardes, modes on-premise / hybride).

## Lancer (dev, sans Docker)
```bash
cd backend && python3 -m venv ../.venv && . ../.venv/bin/activate && pip install -r requirements-dev.txt
export ELYSION_SECRET_KEY=$(python -c "import secrets;print(secrets.token_urlsafe(48))")
PYTHONPATH=. pytest -q
```
## Lancer (Docker)
```bash
cp .env.example .env   # renseigner ELYSION_DB_PASSWORD et ELYSION_SECRET_KEY
docker compose up -d --build
docker compose exec backend python -m app.cli create-tenant "MonEntreprise" admin@exemple.fr 'MotDePasseFort'
```
API : http://localhost:8080/api/v1/health — Swagger : /docs (hors `ELYSION_ENV=prod`).

## Moteur IA (Sprint 2)
```powershell
ollama pull qwen2.5:7b   # puis laisser Ollama tourner
```
API : `POST /api/v1/conversations`, `GET /conversations`, `POST /conversations/{id}/messages` `{"content": "..."}`, `GET /conversations/{id}/messages`, `DELETE /conversations/{id}`. Tout est Bearer-authentifié, limité à l'utilisateur et à son tenant.

## Documents (Sprint 3)
Dans `.env` : `ELYSION_FS_ALLOWED_ROOTS=["C:/Donnees"]` (JSON ; seuls ces dossiers sont indexables).
Admin : `POST /data-sources` `{"name","root","acl":["role:admin"]}` → `POST /data-sources/{id}/index` → `GET /indexing-jobs`.
Utilisateurs : `GET /documents`, `GET /documents/{id}` (filtrés par ACL : `user:<id>`, `role:<nom>`, `tenant:*` ; ACL vide = refus ; pas de contournement admin).
Formats : TXT, CSV, PDF (texte), DOCX, XLSX, PPTX. Ré-indexation incrémentale (hash), suppression des documents disparus, ACL resynchronisées à chaque passage ; source injoignable = index conservé.

## Recherche et réponses sourcées (Sprint 4)
`ollama pull bge-m3` (embeddings 1024 dim, requis pour la recherche sémantique). Après indexation : `GET /search?q=...` (hybride : vecteurs + plein texte, fusion RRF, ACL appliquées avant lecture). `POST /conversations/{id}/messages` répond **à partir des documents autorisés** avec citations `[n]` dans `sources` ; aucun document pertinent = pas d'appel au modèle. `"use_documents": false` pour un chat simple. Sans embeddings : mode dégradé (lexical seul, `degraded: true`).
Fournisseur externe : n'envoie que les documents des sources créées avec `allow_external: true`.

## Ollama / Qwen3 (Windows, PowerShell, dans backend/)
```powershell
$env:ELYSION_SECRET_KEY = python -c "import secrets;print(secrets.token_urlsafe(48))"
$env:PYTHONPATH = "."
$env:ELYSION_OLLAMA_CHAT_MODEL = "qwen3-4b-elysion"   # défaut ; $env:ELYSION_LLM_CONTEXT_TOKENS = "4096" (défaut)
python -m scripts.smoke_ollama      # vérifie statut, chat (sans <think>), embeddings
```
Backend : raisonnement Qwen3 retiré (`<think>…</think>`, `message.thinking` ignoré, `think:false` envoyé ; repli automatique si Ollama/modèle ne le gère pas), budget de contexte (système > question > sources > historique récent, estimation prudente 3 car./token), `keep_alive` 30 min, `GET /admin/ai/status` (admin).

## Interface (Sprint 5) — 2 terminaux
```powershell
# 1) API (backend/, venv activé, variables ELYSION_* définies)
uvicorn app.main:app_factory --factory --port 8000
# 2) UI (frontend/)   Node 20+
npm install ; npm run dev        # http://localhost:5173 (proxy /api → :8000)
npm test ; npm run build         # 12 tests Vitest ; build de production dans dist/
```
Écrans : connexion, assistant (historique, sources cliquables, visionneuse de document), recherche, documents, administration (état Ollama, sources, indexation, journaux d'indexation), paramètres (thème clair/sombre). Le jeton est gardé en `sessionStorage` (30 min, pas encore de refresh).

## Sécurité (Sprint 6) — voir `docs/security.md`
**Mise à jour d'une base existante : `alembic upgrade head`** (migration 0002 : verrouillage + sessions).
Après connexion, créez le rôle « employe » (onglet Sécurité → Rôles → préréglage), puis les utilisateurs. En production : `ELYSION_ENV=prod` impose `ELYSION_COOKIE_SECURE=true` (HTTPS). Derrière Nginx : `ELYSION_TRUST_PROXY=true`. Annuaire AD : `ELYSION_LDAP_URL=ldaps://dc.corp.local`, `ELYSION_LDAP_TENANT`, `ELYSION_LDAP_BASE_DN`, `ELYSION_LDAP_BIND_TEMPLATE={username}@corp.local`, `ELYSION_LDAP_ROLE_MAP={"CN=Compta,OU=Groupes,DC=corp,DC=local":"compta"}`.

## E-mails Microsoft 365 (Sprint 7) — voir `docs/microsoft365.md`
`pip install -r requirements.txt` (nouvelle dépendance : `cryptography`). Clé du coffre de secrets : `python -m app.cli gen-vault-key` → `ELYSION_VAULT_KEYS` dans `.env` (**à sauvegarder**). Pas de migration nécessaire. Administration → « Ajouter des boîtes Microsoft 365 » → Indexer ; page **E-mails** (filtres expéditeur/destinataire/objet/dates, détail, conversation, résumé) ; l'assistant et la recherche couvrent aussi les e-mails et leurs pièces jointes. Un utilisateur ne lit que **sa** boîte (même adresse e-mail) et seulement avec la permission `emails:read`.

## Déploiement (Sprint 8)
`python infrastructure/scripts/init_env.py` → `make_cert.py` → `docker compose up -d --build` → `docker compose exec backend python -m app.deploy_check` → `python infrastructure/scripts/smoke.py`. Tests sur PostgreSQL réel : définir `ELYSION_TEST_DATABASE_URL=postgresql+psycopg://…` puis `pytest -q` (les tests `test_postgres.py` sont sinon ignorés). Migration 0003 (PostgreSQL uniquement) : recherche plein texte insensible aux accents.

## Version 1.1
- **OCR** (`services/documents/ocr.py`) : PDF sans texte et images PNG/JPG/TIFF/BMP via Tesseract (`fra+eng`, 50 pages max, `ELYSION_OCR_LANG`, `ELYSION_OCR_MAX_PAGES`). Inclus dans l'image Docker du backend ; en développement local sous Windows, installer Tesseract (sinon : erreur « OCR non disponible » sur ces fichiers, le reste fonctionne).
- **Comparaison** : `POST /documents/compare {a, b, summarize}` (droits vérifiés sur les deux documents ; résumé IA : permission `chat:use`, règles d'envoi externe identiques au chat).
- **Tableau de bord** : `GET /dashboard` (chiffres personnels limités à ce que l'utilisateur peut voir ; section entreprise pour `admin:*` / `audit:read`).
- **Temps réel** : `POST /conversations/{id}/messages/stream` (Server-Sent Events : `delta`, `done`, `error`) ; raisonnement filtré au fil de l'eau ; Nginx sans mise en tampon (`X-Accel-Buffering: no`).

## Version 1.2
- **Fichiers joints** : `POST/GET /conversations/{id}/files`, `DELETE /conversations/{id}/files/{fid}` (10 Mo, 10 fichiers par conversation, formats indexables + OCR). Stockés comme documents d'une source `upload`, ACL `user:<auteur>`, visibles uniquement dans leur conversation, supprimés avec elle ; jamais envoyés à un fournisseur IA externe.
- **Reranking** (`services/search/rerank.py`) : cross-encoder ONNX via fastembed (`ELYSION_RERANK_MODEL`, par défaut `BAAI/bge-reranker-v2-m3-int8`, `ELYSION_RERANKER=none` pour désactiver) ; 18 candidats relus, `rag_top_k` conservés ; en cas d'échec, ordre initial (jamais bloquant).
- **Démo** : `python -m app.cli seed-demo [nom]` (`app/demo.py`).

## Version 1.6 — SMB, Exchange sur site, 2FA, indexation en arrière-plan
- **File d'indexation** : `services/jobs.py` (`enqueue` : une seule tâche active par source ; `run_pending` ; `progress_hook` : progression enregistrée tous les `ELYSION_INDEX_COMMIT_EVERY` éléments et contrôle d'annulation ; `recover` au démarrage ; `schedule_due` ; fil `Runner` lancé par `lifespan`). `POST /data-sources/{id}/index` → 202 `queued` ; `POST /indexing-jobs/{id}/cancel` ; `PUT /data-sources/{id}/schedule {hours: 0..168}`. Colonnes `indexing_jobs.trigger|requested_by` (migration 0006). Tests : `ELYSION_INDEX_BACKGROUND=false` (synchrone) sauf tests dédiés.
- **SMB** : `connectors/smb/` (smbprotocol, SMB 2/3 chiffré par défaut, parcours sans montage, fichiers cachés/système/liens ignorés, lecture à la demande ; un sous-dossier illisible → `deletions_skipped`, rien n'est supprimé). API `POST /data-sources/smb/test|smb`. Testé contre un **vrai serveur SMB2** (impacket, `requirements-dev.txt`).
- **Exchange sur site** : `connectors/exchange/` (exchangelib, EWS, NTLM/Basic, délégation ou emprunt d'identité) exposé avec la même interface que le client Graph : l'indexeur e-mails et les ACL `mail:<boîte>` sont partagés avec Microsoft 365. API `POST /data-sources/ews/test|ews` (HTTPS obligatoire ; une URL Office 365 est refusée en mode on-premise).
- **2FA** : `security/mfa.py` (TOTP RFC 6238 maison, ±30 s, anti-rejeu via `users.mfa_last_step`, secret chiffré, 8 codes de secours à usage unique stockés en HMAC, QR SVG via segno). Connexion : `/auth/login` → `{mfa_required|mfa_setup, mfa_token}` (5 min, lié au mot de passe) → `POST /auth/mfa`. `GET /auth/mfa`, `POST /auth/mfa/setup|enable|disable|recovery-codes`, `POST /admin/users/{id}/mfa-reset`. Échecs comptés dans le verrouillage. SSO : 2FA laissée au fournisseur d'identité.

## Version 1.5 — agent sur les PC
- Serveur : table `devices` (migration 0005), `services/agent/hub.py` (attente longue asynchrone, une seule attente active par appareil, demandes en mémoire), `api/v1/devices.py` (`/devices/*`, `/admin/devices`, `/agent/pair|poll|results|stats`), `chat._local` (message : `local: true|false`).
- Agent : `desktop/agent/` (Go, bibliothèque standard uniquement) — `folders*.go`, `extract.go`, `pdf.go` (lecteur PDF : objets, flux d'objets, polices composites + ToUnicode, Flate/ASCII85/ASCIIHex), `index.go` (BM25 local), `client.go` (association, épinglage), `agent.go` + `page.go` (page 127.0.0.1:47615). Lanceur : `ELYSION --agent`, `--agent-settings`.
- Limites : testé sous Linux avec le même code (compilé aussi pour Windows et Mac, non exécuté sur ces systèmes ici) ; bout en bout réel : serveur + agent compilé + vrais fichiers. Lecteur PDF « au mieux » (PDF scannés ou polices sans table Unicode signalés illisibles) ; recherche locale par mots-clés (le reclassement sémantique du serveur s'applique ensuite) ; binaires Mac non signés par un compte développeur Apple (l'installeur retire la quarantaine) ; le relais exige un seul processus serveur (configuration livrée) ; après un redémarrage du serveur, les PC se reconnectent en moins d'une minute.

## Version 1.4 — bases SQL
- `connectors/sql/` (moteurs, connexion avec délais, description du schéma, lecture seule par moteur), `services/sqldata/guard.py` (contrôle des requêtes), `indexer.py` (lignes → fiches, ACL de la table), `analytics.py` (génération, exécution, source « données »).
- API : `POST /data-sources/sql/test`, `POST /data-sources/sql`, `GET|PUT /data-sources/{id}/sql/tables`, `PUT /data-sources/{id}/secret` ; message : `data: auto|only|off`. Sources de réponse : `kind: "sql"`, `sql`, `columns`, `rows`.
- Pilotes : pymssql (SQL Server), PyMySQL, psycopg ; sqlglot pour l'analyse et la traduction.
- Limites : testé sur SQLite et sur un vrai PostgreSQL 16 ; **SQL Server et MySQL non testés contre un vrai serveur** (requêtes traduites et vérifiées hors ligne). TLS SQL Server dépendant de FreeTDS (pymssql). Qualité des requêtes limitée par le modèle (Qwen3 4B) : les questions complexes peuvent être refusées proprement plutôt que mal calculées ; ajoutez des descriptions de tables.

## Version 1.3
- **Avis** : `PUT /conversations/{id}/messages/{mid}/feedback {rating: -1|0|1, comment}` (table `message_feedback`, migration 0004) ; `GET .../messages` renvoie `feedback` ; tableau de bord : `org.feedback`.
- **Évaluation** : `services/evaluation.py`, `app/eval/demo.jsonl`, `python -m app.cli eval [fichier] [--tenant] [--no-llm] [--json]`. La limite de débit du chat est appliquée par les routes (plus dans `_prepare`).
- **SSO** : `security/oidc.py`, `api/v1/sso.py` (`/auth/oidc/config|start|callback`), colonne `users.sso_subject` ; variables `ELYSION_OIDC_*`.
- **Sauvegardes / santé** : `infrastructure/backup/` (`bkcrypt.py`, `backupd.py`), `infrastructure/docker/backup.Dockerfile`, service `backup` ; `services/health.py`, `GET /admin/health`, `python -m app.cli health`.

## Limites connues
- v1.6 : **Exchange testé contre un serveur EWS simulé**, jamais contre un vrai Exchange (noms de champs exchangelib vérifiés) ; SMB testé contre un vrai serveur SMB2 (impacket) sans chiffrement, **pas contre Windows Server ni un NAS** ; droits NTFS non lus (accès choisi par source). File d'indexation : un seul fil, dans le processus serveur (configuration livrée à 1 processus) ; une tâche à la fois. 2FA : TOTP uniquement (pas de clé FIDO2/WebAuthn) ; l'écran de connexion n'a pas été testé dans un vrai navigateur.
- v1.3 : SSO testé contre un fournisseur simulé (vraies clés RSA, vrais jetons), **jamais contre un vrai annuaire Entra ID**. Sauvegarde chiffrée testée de bout en bout avec un vrai PostgreSQL 16 + pgvector (pg_dump → chiffrement → pg_restore), mais **l'image `backup` n'a pas été construite** (pas de Docker ici). Le banc d'évaluation n'a pas été exécuté avec le vrai Qwen3 : le score réel est à mesurer chez vous. Pas d'alerte par e-mail (état visible dans l'interface et via `app.cli health`).
- v1.2 : le modèle de reranking n'a jamais été exécuté dans mon environnement (téléchargement bloqué) : testé avec un faux modèle et sur le chemin d'échec réel ; latence CPU à mesurer chez vous (quelques centaines de ms à 2 s par question). Les fichiers joints sont traités pendant l'envoi (OCR : quelques secondes par page).
- v1.1 : l'OCR rend l'indexation des scans lente (quelques secondes par page, indexation toujours synchrone) ; la diffusion n'a pas été testée à travers Nginx dans un vrai navigateur ; comparaison sur le texte indexé (pas la mise en forme), limitée à 20 000 lignes ; le tableau de bord calcule à la volée (prévu pour quelques milliers d'événements par jour).
- Sprint 8 : images Docker et `docker compose` **non exécutés dans mon environnement** (pas de Docker) ; Nginx validé avec un vrai Nginx 1.24 et la configuration réelle, PostgreSQL 16 + pgvector validé sur un vrai serveur (suite complète, migrations, sauvegarde/restauration), mais pas dans le conteneur `pgvector/pgvector:pg16`. Limiteur de débit applicatif en mémoire : un seul processus backend.
- Hors périmètre actuel : Docling (SMB, Exchange sur site et 2FA livrés en v1.6). (OCR, comparaison, tableau de bord, reranking et streaming : livrés en v1.1/v1.2.)
- Sprint 7 : connecteur Graph testé **uniquement contre un Graph simulé**, jamais contre un vrai tenant Microsoft 365. Synchronisation par fenêtre (pas de delta/webhooks), 2000 messages max par boîte et par passage. Le résumé de conversation et l'assistant ne filtrent pas par expéditeur/date en langage naturel (utiliser la page E-mails pour cela).
- Sprint 6 : LDAP/AD testé avec un annuaire simulé (ldap3 mock), jamais contre un vrai contrôleur de domaine. Limiteur de débit en mémoire (un seul processus). Pas de 2FA, pas de coffre de secrets (Sprint 7), pas de SSO SAML/OIDC. Journal d'audit modifiable par un accès direct à la base.
- Sprint 5 : UI testée avec un faux backend (Vitest/jsdom) et le proxy contre l'API réelle, jamais dans un vrai navigateur. Pas de tableau de bord ni de gestion des utilisateurs/rôles (Sprint 6), pas de rendu Markdown ni de streaming, pas de téléchargement du fichier original (seulement le texte indexé), composants maison Tailwind (pas de bibliothèque UI), pas d'i18n ni de test tablette réel.
- Sprint 4 : intégration Qwen3 testée avec transport simulé uniquement ; le test réel est `scripts.smoke_ollama` chez vous. Chemin PostgreSQL (pgvector + plein texte) vérifié par compilation SQL, jamais exécuté. Pas de streaming ni de reranker. Changer de modèle d'embeddings impose de ré-indexer (supprimer/recréer la source). Le filtrage ACL se fait en Python avant la requête (OK jusqu'à quelques dizaines de milliers de documents).
- Sprint 3 : pas d'OCR ni de Docling (PDF scannés → erreur « OCR non disponible »), pas d'embeddings (Sprint 4), indexation synchrone (pas de Redis/file de tâches), ACL du dossier = valeur configurée à la création (pas encore lue depuis NTFS/SMB), filtrage ACL fait en Python (à passer en SQL au Sprint 4), SMB/NAS non implémentés (monter le partage comme dossier).
- Sprint 2 : pas de streaming ni de RAG (l'IA répond sans accès aux documents) ; testé avec faux fournisseur et transport HTTP simulé, pas avec un vrai Ollama (absent ici).
- Docker/PostgreSQL non testés (indisponibles dans l'environnement de dev) ; tests et migration validés sur SQLite.
- Migration 0001 = baseline depuis les modèles ; migrations incrémentales ensuite.
- Dimension d'embedding fixée à 1024 (`models/entities.py`), à aligner avec le modèle choisi au Sprint 4.
- Pas encore : RBAC par route, ACL à la récupération, rate limiting, refresh tokens (Sprint 6).
