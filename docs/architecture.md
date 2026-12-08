# Architecture (Sprint 1)
- Monolithe modulaire FastAPI ; connecteurs isolés dans `app/connectors/*` ; PostgreSQL 16 + pgvector (recherche hybride : tsvector + vecteurs, Sprint 4) ; Redis pour tâches async (Sprint 3).
- Isolation : `tenant_id` sur chaque table métier ; login scopé par tenant ; JWT portant `tid`, revérifié en base.
- ACL : stockées sur documents/e-mails (`acl`), filtrées en SQL **avant** tout passage au LLM.
- IA : interface de fournisseur (Ollama puis API externe), appels externes bloqués si `allow_external_ai=false`.
## Risques
OCR/Docling lourds en CPU ; sync des ACL AD/Graph ; qualité du français des embeddings locaux ; GPU serveur client inconnu.
