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
- **Sauvegarde** : `python infrastructure/scripts/backup.py --keep 14` (à planifier : Planificateur de tâches Windows / cron). Garde aussi `.env` et `certs/`.
- **Restauration** : `python infrastructure/scripts/restore.py backups/elysion-AAAAMMJJ-HHMMSS.dump --yes` (arrête l'API pendant l'opération).
- **Mise à jour** : sauvegarde, puis `docker compose up -d --build` (les migrations s'appliquent automatiquement via le service `migrate`).
- **Journaux** : `docker compose logs -f backend web`.
- **Rotation de la clé du coffre** : voir `docs/microsoft365.md`.

## Sécurité du déploiement
Seul Nginx est exposé (80→HTTPS, 443) ; PostgreSQL est sur un réseau interne sans accès extérieur. Conteneurs en lecture seule, sans privilèges, utilisateurs non root. TLS 1.2/1.3, HSTS, CSP, limite de corps 1 Mo, limite de débit sur la connexion à l'entrée, IP client réécrite par le proxy (non usurpable). Le backend refuse de démarrer en production sans cookies sécurisés, sur SQLite, ou avec une IA externe en mode on-premise.
