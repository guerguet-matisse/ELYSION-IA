# ELYSION
Plateforme d'IA privée pour entreprises (on-premise / hybride). État : **Sprint 3 — documents** (indexation de dossiers).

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

## Limites connues
- Sprint 3 : pas d'OCR ni de Docling (PDF scannés → erreur « OCR non disponible »), pas d'embeddings (Sprint 4), indexation synchrone (pas de Redis/file de tâches), ACL du dossier = valeur configurée à la création (pas encore lue depuis NTFS/SMB), filtrage ACL fait en Python (à passer en SQL au Sprint 4), SMB/NAS non implémentés (monter le partage comme dossier).
- Sprint 2 : pas de streaming ni de RAG (l'IA répond sans accès aux documents) ; testé avec faux fournisseur et transport HTTP simulé, pas avec un vrai Ollama (absent ici).
- Docker/PostgreSQL non testés (indisponibles dans l'environnement de dev) ; tests et migration validés sur SQLite.
- Migration 0001 = baseline depuis les modèles ; migrations incrémentales ensuite.
- Dimension d'embedding fixée à 1024 (`models/entities.py`), à aligner avec le modèle choisi au Sprint 4.
- Pas encore : RBAC par route, ACL à la récupération, rate limiting, refresh tokens (Sprint 6).
