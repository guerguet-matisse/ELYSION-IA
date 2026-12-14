# Installation d'ELYSION (Docker)

## Prérequis
- Docker (Docker Desktop + WSL2 sous Windows, Docker Engine sous Linux), 8 Go de RAM minimum.
- Ollama avec le modèle de chat et `bge-m3` : `ollama pull bge-m3`. Sur un serveur Linux sans Ollama : `docker compose --profile ollama up -d` et `ELYSION_OLLAMA_URL=http://ollama:11434` dans `.env`.
- Python 3.12 sur la machine d'installation, uniquement pour les scripts de préparation (le venv du backend convient).

## 1. Préparer (une seule fois), depuis la racine du projet
```powershell
python infrastructure/scripts/init_env.py --mode onprem      # ou --mode hybrid ; crée .env avec des secrets aléatoires
python infrastructure/scripts/make_cert.py --host elysion.monentreprise.local --ip 192.168.1.10
mkdir data\docs                                               # ou ELYSION_DOCS_DIR=C:/Partage dans .env
```
**Sauvegardez `.env` hors du serveur** : sans `ELYSION_VAULT_KEYS`, les secrets Microsoft 365 sont définitivement illisibles.

## 2. Démarrer
```powershell
docker compose up -d --build
docker compose ps                                             # db, backend, web : « healthy » ; migrate : « exited (0) »
docker compose exec backend python -m app.cli create-tenant "MonEntreprise" admin@monentreprise.fr "MotDePasseFort1"
docker compose exec backend python -m app.deploy_check        # 0 échec attendu
python infrastructure/scripts/smoke.py                        # tests de fumée HTTPS
```
Recommandé une fois (le serveur doit avoir accès à Internet ; ~600 Mo, conservé dans le volume `models`) :
```powershell
docker compose exec backend python -m app.cli fetch-reranker     # modèle de reranking (meilleure pertinence)
```
Sans ce modèle, ELYSION fonctionne normalement, sans reclassement des résultats. Serveur sans Internet : lancez la commande sur une machine connectée et copiez le volume `models`.

**Si `fetch-reranker` échoue** (« Could not load model … from any source ») : vérifiez que `docker-compose.yml` contient `HF_HOME: /models/hf` et `HF_HUB_DISABLE_XET: "1"` (version ≥ 1.2), relancez `docker compose up -d backend`, puis la commande. Le serveur doit pouvoir joindre huggingface.co une seule fois ; ELYSION fonctionne sans ce modèle (résultats non reclassés).

**Démonstration commerciale** : `docker compose exec backend python -m app.cli seed-demo` crée l'entreprise fictive « Atelier Lumen (démo) » et affiche les identifiants (direction / compta / employé). Pour la retirer, supprimez ses sources dans Administration ou utilisez une installation dédiée.

Ouvrez https://localhost (avertissement du navigateur avec un certificat auto-signé). Dans Administration, les sources de documents se déclarent avec le chemin **`/data/docs/...`** (le dossier vu depuis le conteneur, en lecture seule).

## 3. Les deux modes
| | on-premise (`onprem`) | hybride (`hybrid`) |
|---|---|---|
| IA externe | refusée au démarrage | possible si `ELYSION_ALLOW_EXTERNAL_AI=true` + fournisseur configuré, par source (`allow_external`) |
| Microsoft 365 | bloqué (sauf `ELYSION_ALLOW_CLOUD_CONNECTORS=true`) | autorisé |
| Données | rien ne sort du réseau (Ollama local) | seules les sources explicitement autorisées partent vers l'IA externe |

`deploy_check` affiche le mode effectif et les sources concernées.

## 4. Exploitation
- **Sauvegardes automatiques** : le service `backup` sauvegarde la base chaque jour à `ELYSION_BACKUP_TIME` (02:30 par défaut), **chiffre** le fichier (AES-256-GCM, clé `ELYSION_BACKUP_KEY`), le **relit entièrement** pour vérifier qu'il est restaurable, puis garde les `ELYSION_BACKUP_KEEP` derniers (14) dans `./backups`. Au démarrage, une sauvegarde est faite tout de suite si la dernière a plus de 26 h. État visible dans **Administration → Santé du système**.
  - Copiez régulièrement le dossier `backups` **hors du serveur** (disque externe, NAS, autre site), ainsi que `.env` et `certs/` : sans `ELYSION_BACKUP_KEY`, les sauvegardes sont **définitivement illisibles**.
  - Serveur Linux : le service écrit avec l'utilisateur 999 → `sudo chown 999 backups` une fois.
- **Sauvegarde immédiate** (avant une mise à jour) : `docker compose exec backup python3 /app/backupd.py --once` ou `python infrastructure/scripts/backup.py` (chiffrée si la clé est dans `.env`).
- **Restauration** : `python infrastructure/scripts/restore.py backups/elysion-AAAAMMJJ-HHMMSS.dump.enc --yes` — la clé et l'intégrité sont vérifiées **avant** d'arrêter l'API ; les anciennes sauvegardes `.dump` (non chiffrées) restent acceptées.
- **Supervision** : `docker compose exec backend python -m app.cli health` (code de sortie 0 = ok, 1 = attention, 2 = problème), à brancher sur votre outil de supervision ou le Planificateur de tâches.
- **Mise à jour** : sauvegarde, puis `docker compose up -d --build` (les migrations s'appliquent automatiquement via le service `migrate`).
- **Journaux** : `docker compose logs -f backend web`.
- **Rotation de la clé du coffre** : voir `docs/microsoft365.md`.

## Sécurité du déploiement
Seul Nginx est exposé (80→HTTPS, 443) ; PostgreSQL est sur un réseau interne sans accès extérieur. Conteneurs en lecture seule, sans privilèges, utilisateurs non root. TLS 1.2/1.3, HSTS, CSP, limite de corps 1 Mo, limite de débit sur la connexion à l'entrée, IP client réécrite par le proxy (non usurpable). Le backend refuse de démarrer en production sans cookies sécurisés, sur SQLite, ou avec une IA externe en mode on-premise.

## Mise à jour vers la v1.3 (installation existante)
```powershell
python infrastructure/scripts/backup.py                          # sauvegarde de sécurité (non chiffrée : la clé n'existe pas encore)
python infrastructure/scripts/init_env.py --add-backup-key       # ajoute ELYSION_BACKUP_KEY à .env (rien d'autre n'est modifié)
docker compose up -d --build                                     # migration 0004 + nouveau service « backup »
docker compose exec backend python -m app.cli health
```
Copiez ensuite le nouveau `.env` hors du serveur.

## Qualité des réponses : banc d'évaluation
```powershell
docker compose exec backend python -m app.cli eval                # questions de la démo (entreprise « Atelier Lumen (démo) »)
docker compose exec backend python -m app.cli eval --no-llm       # recherche et droits seulement (quelques secondes)
docker compose exec backend python -m app.cli eval /data/docs/questions.jsonl --tenant "Mon entreprise" --json /tmp/rapport.json
```
Chaque question est rejouée dans le vrai pipeline (droits de l'utilisateur indiqué, recherche, modèle), sans rien enregistrer. Le rapport indique le score, les sources retrouvées et citées, les termes attendus, et signale toute **fuite de droits** (code de sortie 2). Format d'une ligne :
```json
{"question": "Quel est le délai d'intervention du contrat Dupont ?", "as": "employe@entreprise.fr", "expect_sources": ["contrat_dupont"], "expect_terms": ["48 heures|48 h"], "forbid_sources": ["budget_2026"]}
```
Les avis 👍/👎 des utilisateurs (Tableau de bord → Satisfaction) aident à choisir les questions à ajouter.

## Connexion unique Microsoft (Entra ID)
1. Portail Azure → **Microsoft Entra ID → Inscriptions d'applications → Nouvelle inscription** : « ELYSION », comptes de **cet annuaire uniquement**, URI de redirection *Web* : `https://<votre-serveur>/api/v1/auth/oidc/callback`.
2. **Certificats et secrets** → nouveau secret client (notez la valeur et la date d'expiration).
3. Ajoutez à `.env` (puis `docker compose up -d`) :
```ini
ELYSION_DEPLOYMENT_MODE=hybrid                 # Entra ID est un service cloud (en on-premise : ADFS ou Keycloak sur site)
ELYSION_OIDC_ISSUER=https://login.microsoftonline.com/<ID de l'annuaire>/v2.0
ELYSION_OIDC_CLIENT_ID=<ID d'application>
ELYSION_OIDC_CLIENT_SECRET=<valeur du secret>
ELYSION_OIDC_TENANT=<nom de l'entreprise dans ELYSION>
ELYSION_OIDC_REDIRECT_URI=https://<votre-serveur>/api/v1/auth/oidc/callback
# ELYSION_OIDC_ALLOWED_DOMAINS=["entreprise.fr"]
# ELYSION_OIDC_AUTO_CREATE=true                # sinon : seuls les comptes déjà créés dans ELYSION peuvent se connecter
# ELYSION_OIDC_DEFAULT_ROLE=employe
```
Le bouton « Se connecter avec Microsoft » apparaît sur la page de connexion. À la première connexion, le compte ELYSION de même adresse est lié à l'identité Microsoft (identifiant immuable `oid`) ; les rôles restent gérés dans ELYSION. Seule l'authentification passe par Microsoft : aucun document ni e-mail n'est transmis.

## Bases de données SQL (v1.4)
ELYSION lit des tables de **SQL Server, MySQL / MariaDB ou PostgreSQL**, en plus des dossiers et e-mails, de deux façons (réglables table par table) :
- **Fiches** : chaque ligne devient une fiche consultable par la recherche et citée dans les réponses (« Que dit la fiche du client Dupont ? »). Lancez « Indexer » sur la source pour (re)lire la base.
- **Questions chiffrées** : l'IA écrit une requête, le **serveur la vérifie** (lecture seule, tables et colonnes autorisées pour l'utilisateur, fonctions autorisées, 200 lignes au plus) puis l'exécute ; la réponse cite le résultat, et la requête est visible en cliquant sur la source. Mode **Données** dans l'assistant, ou automatique en mode Auto/Documents pour les questions du type « combien, total, moyenne, classement… ».

**1. Créez un compte en lecture seule** (obligatoire en pratique : c'est la première barrière) :
```sql
-- SQL Server
CREATE LOGIN elysion_ro WITH PASSWORD = '<mot de passe fort>';
USE erp; CREATE USER elysion_ro FOR LOGIN elysion_ro;
GRANT SELECT ON dbo.factures TO elysion_ro;  -- une ligne par table utile (ou ALTER ROLE db_datareader ADD MEMBER elysion_ro)
-- MySQL / MariaDB
CREATE USER 'elysion_ro'@'%' IDENTIFIED BY '<mot de passe fort>';
GRANT SELECT ON erp.factures TO 'elysion_ro'@'%';
-- PostgreSQL
CREATE ROLE elysion_ro LOGIN PASSWORD '<mot de passe fort>';
GRANT CONNECT ON DATABASE erp TO elysion_ro; GRANT USAGE ON SCHEMA public TO elysion_ro;
GRANT SELECT ON public.factures TO elysion_ro;
ALTER ROLE elysion_ro SET default_transaction_read_only = on;
```
**2. Réseau** : le conteneur `backend` doit joindre le serveur de base (nom ou adresse IP du réseau local). Base installée sur le même PC Windows : serveur `host.docker.internal`. SQL Server : activez TCP/IP (port 1433) dans *SQL Server Configuration Manager* et ouvrez le pare-feu.

**3. Administration → Ajouter une base de données SQL** : moteur, serveur, base, compte → « Tester la connexion et lister les tables » → cochez les tables, puis pour chacune : libellé, **accès** (`role:compta, role:admin`, ou `tenant:*` pour tous), colonnes autorisées (IBAN, mots de passe, salaires… décochés d'office), colonne identifiant (requise pour les fiches), description pour l'IA → « Ajouter la base » → « Indexer ». Bouton « Tables » pour modifier, « Mot de passe » pour le changer.

Le mot de passe est chiffré dans le coffre (`ELYSION_VAULT_KEYS` requis). Une colonne non cochée n'est **jamais lue**. Chaque requête est tracée dans le journal d'audit (`data.query`, `data.query_refused`).

## Agent ELYSION sur les PC (v1.5) — fichiers personnels
Sur chaque poste, l'agent indexe **Documents, Bureau, Téléchargements** et les dossiers ajoutés par l'utilisateur (dans son profil uniquement ; jamais les dossiers système, d'applications, cachés, ni les liens). L'index reste sur le PC. Quand l'utilisateur pose une question, le serveur demande à **ses** PC en ligne les passages utiles (3,5 s maximum) : ils servent à la réponse puis sont oubliés (la source enregistrée ne garde que l'emplacement du fichier). Formats : TXT, MD, CSV, Word, Excel, PowerPoint, OpenDocument, PDF contenant du texte (pas d'OCR sur le poste).

**Installation**
- Windows : dossier `desktop` → `Installer.cmd` (raccourci bureau + agent au démarrage de session + menu Démarrer « Agent ELYSION - réglages »).
- Mac : dossier `desktop/mac` → `Installer-Mac.command` (clic droit → Ouvrir la première fois) ; accepter l'accès aux dossiers demandé par macOS. Désinstallation : `Desinstaller-Mac.command`.

**Association (par l'utilisateur)** : ELYSION → Paramètres → **Mes PC** → « Associer un PC » → code à 8 caractères (10 min, usage unique) → dans « Agent ELYSION - réglages » (http://127.0.0.1:47615) : adresse du serveur + code. Le PC apparaît « en ligne » ; un bouton **Mon PC** apparaît dans l'assistant (activé par défaut, désactivable).

**Certificat auto-signé** : l'agent vérifie le certificat du serveur. S'il n'est pas reconnu par le système, il affiche son empreinte SHA-256 : l'utilisateur la compare à celle que vous lui donnez, puis l'approuve (l'agent n'acceptera ensuite que ce certificat). Pour obtenir l'empreinte sur le serveur :
```powershell
(Get-PfxCertificate .\certs\server.crt).GetCertHashString('SHA256')     # Windows
openssl x509 -in certs/server.crt -noout -fingerprint -sha256 | tr -d ':'   # Linux / Mac
```
Plus simple : installez le certificat (ou celui de votre autorité interne) dans le magasin de confiance des postes.

**Administration** : la carte « PC associés » liste les appareils (propriétaire, en ligne) et permet de les retirer ; elle ne montre jamais de contenu ni de recherche. Un compte désactivé coupe immédiatement ses PC.

## Version 1.6 — partages réseau, Exchange sur site, double authentification
Mise à jour d'une installation existante :
```powershell
python infrastructure/scripts/backup.py
docker compose up -d --build                    # migration 0006 (colonnes seulement) + nouvelles dépendances
docker compose exec backend python -m app.cli health
```
Sans Docker (venv) : `pip install -r requirements.txt` puis `alembic upgrade head` dans `backend/`.

**Partage réseau (SMB)** — Administration › « Ajouter un partage réseau » : serveur (`srv-fichiers`), partage (`Commun`), sous-dossier facultatif, compte de service **en lecture seule** (domaine + compte), puis « Tester la connexion ». Choisissez qui peut interroger ces fichiers (les droits NTFS ne sont pas recopiés : une source par zone de droits). Le serveur ELYSION doit joindre le port 445 du serveur de fichiers.

**Exchange sur site** — Administration › « Ajouter des boîtes Exchange sur site » : adresse EWS (`https://mail.entreprise.local/EWS/Exchange.asmx`), compte de service, NTLM. Donnez au compte un accès en lecture aux boîtes (délégation) ou le rôle *ApplicationImpersonation* (emprunt d'identité). Certificat interne : montez votre autorité dans le conteneur et définissez `REQUESTS_CA_BUNDLE`.

**Gros volumes** — l'indexation tourne en arrière-plan : progression dans « Dernières indexations », bouton « Annuler », reprise automatique après redémarrage. Réindexation automatique par source (toutes les heures, 6 h, chaque jour, chaque semaine).

**Double authentification** — chacun l'active dans Paramètres (QR code à scanner avec Microsoft/Google Authenticator, codes de secours à conserver). Pour l'imposer à toute l'entreprise : `ELYSION_MFA_REQUIRED=true` dans `.env` puis `docker compose up -d` (chacun la configure à sa prochaine connexion). Téléphone perdu : Sécurité › utilisateur › « Réinit. 2FA ».

**Agent des PC et certificat auto-signé** — si le serveur est sur le même PC (`https://localhost`), l'agent approuve le certificat automatiquement. Sinon, il affiche une empreinte à confirmer : la même apparaît dans ELYSION › Paramètres › Mes PC, sous le code d'association (bouton « Copier »), ou via `docker compose exec backend python -m app.cli cert-fingerprint`. Collez-la dans l'agent : l'association reprend toute seule. Installation existante : relancez `docker compose up -d` (le certificat public est maintenant monté en lecture seule dans le backend).
