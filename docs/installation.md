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
