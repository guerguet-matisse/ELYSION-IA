"""Entreprise de démonstration « Atelier Lumen » (fictive) : documents, e-mails, utilisateurs et droits prêts à présenter.
   python -m app.cli seed-demo [nom_entreprise]      (Docker : docker compose exec backend python -m app.cli seed-demo)"""
import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import DataSource, Document, DocumentChunk, Email, Permission, Role, Tenant, User
from app.security.auth import hash_password
from app.services.documents.chunk import chunk_text

DOMAIN = "atelier-lumen.fr"
USERS = [  # (email, nom, rôle)
    (f"direction@{DOMAIN}", "Claire Moreau", "admin"),
    (f"compta@{DOMAIN}", "Julien Petit", "compta"),
    (f"employe@{DOMAIN}", "Sami Benali", "employe"),
]
ROLES = {"compta": ["chat:use", "docs:read", "emails:read"], "employe": ["chat:use", "docs:read"]}

PUBLIC = {  # visibles par toute l'entreprise
    "Contrats/Clients/contrat_dupont_2025.txt": """CONTRAT DE PRESTATION DE MAINTENANCE
Entre Atelier Lumen SAS (le Prestataire) et Dupont Industrie SA (le Client).
Date de signature : 14 mars 2025.
Objet : maintenance préventive de 120 luminaires industriels sur le site de Reims.
Durée : 3 ans à compter de la signature.
Montant annuel : 12 000 euros HT, payable en deux échéances (janvier et juillet).
Délai d'intervention en cas de panne : 72 heures ouvrées.
Clause de confidentialité : chaque partie s'engage à ne pas divulguer les informations de l'autre.
Résiliation : préavis de 6 mois avant chaque date anniversaire.""",
    "Contrats/Clients/contrat_dupont_2026_avenant.txt": """CONTRAT DE PRESTATION DE MAINTENANCE
Entre Atelier Lumen SAS (le Prestataire) et Dupont Industrie SA (le Client).
Date de signature : 14 mars 2025.
Avenant n°1 signé le 2 février 2026.
Objet : maintenance préventive de 150 luminaires industriels sur les sites de Reims et Châlons.
Durée : 3 ans à compter de la signature.
Montant annuel : 15 000 euros HT, payable en deux échéances (janvier et juillet).
Délai d'intervention en cas de panne : 48 heures ouvrées.
Clause de confidentialité : chaque partie s'engage à ne pas divulguer les informations de l'autre.
Résiliation : préavis de 3 mois avant chaque date anniversaire.""",
    "Production/procedure_maintenance_machines.txt": """PROCÉDURE DE MAINTENANCE DES MACHINES DE L'ATELIER
1. Couper l'alimentation et consigner la machine (cadenas personnel obligatoire).
2. Graisser les axes et les guides chaque mois avec la graisse lithium référence GL-2.
3. Contrôler la tension des courroies tous les trimestres.
4. Remplacer les filtres d'aspiration tous les 6 mois.
5. Consigner chaque intervention dans le registre de maintenance (armoire du bureau d'atelier).
Responsable : Karim Haddad, chef d'atelier. En cas de doute, ne jamais remettre la machine sous tension.""",
    "RH/politique_teletravail.txt": """POLITIQUE DE TÉLÉTRAVAIL — en vigueur au 1er janvier 2026
Les fonctions support (administration, commercial, bureau d'études) peuvent télétravailler jusqu'à 2 jours par semaine.
Les jours de télétravail sont validés par le responsable d'équipe chaque mois.
Une indemnité forfaitaire de 30 euros par mois est versée aux salariés en télétravail régulier.
Le mardi est un jour de présence obligatoire pour tous (réunion d'équipe).""",
    "Projets/Orion/compte_rendu_lancement.txt": """COMPTE RENDU — RÉUNION DE LANCEMENT DU PROJET ORION (8 octobre 2026)
Participants : Claire Moreau (direction), Karim Haddad (atelier), Léa Martin (bureau d'études).
Objectif : concevoir une gamme de luminaires solaires pour l'éclairage public.
Budget validé : 85 000 euros. Prototype attendu pour le 15 février 2027.
Décisions : fournisseur de panneaux solaires à sélectionner avant fin novembre ; essais en extérieur à Épernay.
Actions : Léa Martin rédige le cahier des charges ; Karim Haddad prépare le banc d'essai.""",
    "Commercial/grille_tarifaire_2026.txt": """GRILLE TARIFAIRE 2026
Luminaire LED atelier 60 W : 189 euros HT
Luminaire LED étanche IP66 : 245 euros HT
Projecteur extérieur 100 W : 312 euros HT
Pose (par luminaire) : 45 euros HT
Contrat de maintenance : 100 euros HT par luminaire et par an.
Remise de 8 % au-delà de 50 luminaires.""",
    "Qualite/fiche_securite_atelier.txt": """FICHE SÉCURITÉ — ATELIER
Équipements obligatoires : chaussures de sécurité, lunettes, protections auditives près des presses.
Extincteurs : entrée principale, zone de soudure, quai de chargement.
Point de rassemblement : parking visiteurs.
Numéro d'urgence interne : 2222. Sauveteurs secouristes du travail : Karim Haddad, Nadia Roux.""",
    "RH/guide_accueil.txt": """GUIDE D'ACCUEIL DU NOUVEL EMPLOYÉ
Horaires : 8 h 30 – 17 h 00, du lundi au vendredi.
Votre badge est remis par l'accueil le premier jour. Les congés se posent dans l'outil RH avant le 15 du mois précédent.
Les notes de frais sont à transmettre à la comptabilité avant le 5 de chaque mois, avec les justificatifs.""",
}
COMPTA = {  # réservés à la comptabilité et à la direction
    "Comptabilite/facture_martin_septembre_2026.txt": """FACTURE N° F-2026-0917 — Martin Composants SARL
Date : 30 septembre 2026. Client : Atelier Lumen SAS.
Fourniture de 400 drivers LED : 4 280 euros HT, TVA 20 % : 856 euros, total 5 136 euros TTC.
Échéance de paiement : 30 octobre 2026.""",
    "Comptabilite/budget_2026.txt": """BUDGET 2026 (CONFIDENTIEL)
Chiffre d'affaires prévisionnel : 2,4 millions d'euros.
Masse salariale : 1,1 million d'euros. Investissements : 180 000 euros (dont nouvelle presse : 95 000 euros).
Trésorerie minimale à maintenir : 150 000 euros.""",
}
EMAILS = [  # (boîte, id fil, expéditeur, destinataires, objet, il y a N jours, corps)
    (f"direction@{DOMAIN}", "orion", "contact@solaris-panneaux.fr", [f"direction@{DOMAIN}"], "Projet Orion - proposition panneaux solaires", 12,
     "Bonjour Madame Moreau,\nSuite à notre échange, nous vous proposons des panneaux de 40 W à 68 euros HT l'unité, livrables sous 6 semaines.\nCordialement,\nPaul Garnier, Solaris Panneaux"),
    (f"direction@{DOMAIN}", "orion", f"direction@{DOMAIN}", ["contact@solaris-panneaux.fr"], "RE: Projet Orion - proposition panneaux solaires", 10,
     "Bonjour Monsieur Garnier,\nMerci. Pouvez-vous nous faire une offre pour 500 panneaux avec une livraison avant le 15 janvier ?\nClaire Moreau"),
    (f"direction@{DOMAIN}", "orion", "contact@solaris-panneaux.fr", [f"direction@{DOMAIN}"], "RE: Projet Orion - proposition panneaux solaires", 7,
     "Bonjour,\nPour 500 panneaux : 61 euros HT l'unité, livraison garantie le 10 janvier 2027. Offre valable jusqu'au 30 novembre.\nPaul Garnier"),
    (f"compta@{DOMAIN}", "martin", "facturation@martin-composants.fr", [f"compta@{DOMAIN}"], "Relance facture F-2026-0917", 3,
     "Bonjour,\nSauf erreur de notre part, la facture F-2026-0917 de 5 136 euros TTC, échue le 30 octobre, reste impayée.\nMerci de régulariser.\nService facturation, Martin Composants"),
    (f"compta@{DOMAIN}", "martin", f"compta@{DOMAIN}", ["facturation@martin-composants.fr"], "RE: Relance facture F-2026-0917", 2,
     "Bonjour,\nLe virement a été émis ce jour. Toutes nos excuses pour ce retard.\nJulien Petit, comptabilité Atelier Lumen"),
]


def _docs(db: Session, t: Tenant, name: str, kind: str, acl: list[str], files: dict[str, str]) -> DataSource:
    src = DataSource(tenant_id=t.id, name=name, kind=kind, config={"acl": acl, "demo": True})
    db.add(src); db.flush()
    for path, text in files.items():
        chunks = chunk_text(text)
        d = Document(tenant_id=t.id, data_source_id=src.id, source_uid=path, path=path, title=path.rsplit("/", 1)[-1].rsplit(".", 1)[0],
                     mime_type="text/plain", acl=acl, index_state="indexed", meta={"chunks": len(chunks), "demo": True})
        db.add(d); db.flush()
        db.add_all(DocumentChunk(tenant_id=t.id, document_id=d.id, position=i, content=c) for i, c in enumerate(chunks))
    return src


def seed_demo(db: Session, tenant_name: str = "Atelier Lumen (démo)", password: str | None = None, embedder=None) -> dict:
    if db.scalar(select(Tenant).where(Tenant.name == tenant_name)):
        raise ValueError(f"L'entreprise « {tenant_name} » existe déjà")
    password = password or "Demo-" + secrets.token_urlsafe(9)
    t = Tenant(name=tenant_name); db.add(t); db.flush()
    roles = {}
    admin = Role(tenant_id=t.id, name="admin"); db.add(admin); db.flush()
    for c in ("admin:*", "chat:use", "docs:read", "emails:read", "audit:read", "admin:users"):
        db.add(Permission(role_id=admin.id, code=c))
    roles["admin"] = admin
    for name, perms in ROLES.items():
        r = Role(tenant_id=t.id, name=name); db.add(r); db.flush()
        for c in perms:
            db.add(Permission(role_id=r.id, code=c))
        roles[name] = r
    for email, full, role in USERS:
        db.add(User(tenant_id=t.id, email=email, full_name=full, password_hash=hash_password(password), roles=[roles[role]]))
    sources = [_docs(db, t, "Documents de l'entreprise (démo)", "demo", ["tenant:*"], PUBLIC),
               _docs(db, t, "Comptabilité (démo)", "demo", ["role:compta", "role:admin"], COMPTA)]
    mail_src = DataSource(tenant_id=t.id, name="E-mails (démo)", kind="demo", config={"demo": True})
    db.add(mail_src); db.flush(); sources.append(mail_src)
    now = datetime.now(timezone.utc)
    for i, (mb, thread, sender, to, subject, ago, body) in enumerate(EMAILS):
        when = now - timedelta(days=ago)
        acl = [f"mail:{mb}"]
        uid = f"{mb}|demo{i}"
        head = f"De: {sender}\nÀ: {', '.join(to)}\nDate: {when:%d/%m/%Y %H:%M}\nObjet: {subject}\n\n{body}"
        d = Document(tenant_id=t.id, data_source_id=mail_src.id, source_uid=uid, path=f"mail://{mb}/{when:%Y-%m-%d}/{subject[:80]}",
                     title=subject, mime_type="message/rfc822", acl=acl, index_state="indexed", source_modified_at=when,
                     meta={"kind": "email", "from": sender, "subject": subject, "mailbox": mb, "chunks": 1, "date": when.isoformat(), "demo": True})
        db.add(d); db.flush()
        db.add(DocumentChunk(tenant_id=t.id, document_id=d.id, position=0, content=head))
        db.add(Email(tenant_id=t.id, data_source_id=mail_src.id, source_uid=uid, mailbox_owner=mb, sender=sender,
                     recipients=[{"address": a, "name": "", "kind": "to"} for a in to], subject=subject, body=body,
                     sent_at=when, thread_id=f"demo-{thread}", acl=acl, index_state="indexed"))
    db.commit()
    embedded, warning = 0, None
    if embedder is not None:
        from app.services.documents.indexer import embed_pending
        for src in sources:
            done, left, err = embed_pending(db, src, embedder)
            embedded += done
            if err:
                warning = f"Recherche sémantique incomplète ({err}) : cliquez sur « Indexer » dans Administration une fois Ollama prêt"
    return {"tenant": tenant_name, "password": password, "users": [(e, n, r) for e, n, r in USERS], "embedded": embedded, "warning": warning}
