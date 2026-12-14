<p align="center">
  <img src="docs/assets/logo.png" width="88" alt="ELYSION">
</p>

<h1 align="center">ELYSION</h1>

<p align="center">
  <strong>L'assistant IA privé de votre entreprise.</strong><br>
  Posez une question, retrouvez l'information dans vos documents et vos e-mails, avec ses sources.<br>
  Installé chez vous : vos données ne quittent pas votre réseau.
</p>

<p align="center">
  <img alt="Hébergement" src="https://img.shields.io/badge/h%C3%A9bergement-sur%20vos%20serveurs-7c3aed">
  <img alt="IA" src="https://img.shields.io/badge/IA-locale%20(Ollama)-4f46e5">
  <img alt="Langue" src="https://img.shields.io/badge/langue-fran%C3%A7ais-0ea5e9">
  <img alt="Statut" src="https://img.shields.io/badge/version-1.5-16a34a">
</p>

---

## Le problème

Dans une PME, l'information est partout : serveurs de fichiers, NAS, boîtes mail, versions successives d'un même contrat.
Résultat : un temps précieux passé à **chercher** plutôt qu'à **travailler**, et des informations qui se perdent.
Les assistants IA grand public n'aident pas : ils ne connaissent pas vos documents, et leur confier vos données pose un vrai problème de confidentialité.

## La solution

ELYSION se connecte à vos sources internes, les indexe **sur vos propres serveurs**, et répond aux questions de vos équipes en langage naturel, **en citant précisément les documents utilisés**.

> *Exemple :*
>
> **« Retrouve le contrat Dupont signé en 2025. »**
> → *Le contrat a été signé le 14 mars 2025 pour une durée de 3 ans, avec une clause de confidentialité* **[1]**.
> **[1]** `Contrats/Clients/contrat_dupont_2025.pdf`

| Ce qu'on demande à ELYSION | Ce qu'il fait |
|---|---|
| « Où est la procédure de maintenance des machines ? » | Retrouve le document et en résume les étapes |
| « Dans quel dossier se trouve la facture de septembre ? » | Indique le fichier exact, cliquable |
| « Résume les échanges avec ce fournisseur » | Synthétise la conversation e-mail, message par message |
| « Rédige une relance polie pour ce devis » | Répond comme un assistant généraliste (mode Auto) |

---

## Pourquoi ELYSION

### 🔒 Vos données restent chez vous
Mode **on-premise** : base de données, index, modèle d'IA et interface tournent sur vos serveurs. **Aucune donnée n'est envoyée à un fournisseur externe**, et le logiciel refuse de démarrer si une configuration contraire est détectée.

### 🎯 Des réponses vérifiables, jamais inventées
Chaque réponse cite ses sources ; un clic ouvre le passage d'origine. Si aucun document ne contient l'information, ELYSION le dit. Les réponses de culture générale sont **explicitement signalées** comme telles.

### 👥 Chacun ne voit que ce qu'il a le droit de voir
Les droits d'accès sont vérifiés **avant** toute recherche et **avant** tout envoi au modèle d'IA : un employé ne peut pas obtenir, même indirectement, le contenu d'un dossier ou d'une boîte mail auquel il n'a pas accès. L'IA ne décide jamais des droits.

### 🧩 Indépendant des fournisseurs d'IA
Modèles open source exécutés localement (Qwen, Mistral, Llama via Ollama). En mode **hybride**, possibilité d'utiliser un modèle distant, source par source, uniquement si vous l'autorisez.

---

## Fonctionnalités

**Assistant**
- Questions en langage naturel, en français
- Trois modes : *Auto* (documents d'abord, sinon culture générale signalée), *Documents* (strictement sourcé), *Général*
- Réponses affichées **en temps réel**, au fil de l'écriture
- **Joignez un fichier** (PDF, Word, Excel, photo de document…) et posez vos questions dessus : il reste privé, visible uniquement dans votre conversation
- Historique des conversations, citations cliquables, visionneuse du passage source
- **Fichiers personnels de chaque PC** (Windows et Mac) : avec l'agent ELYSION, l'assistant cherche aussi dans les Documents, Bureau, Téléchargements de l'utilisateur — les fichiers restent sur le poste, seuls les passages utiles à SES questions sont lus puis oubliés ; personne d'autre, administrateur compris, ne peut interroger son PC
- **Bases de données SQL** (SQL Server, MySQL / MariaDB, PostgreSQL) : fiches consultables (« que dit la fiche du client Dupont ? ») et **questions chiffrées** (« combien de factures impayées en mars ? ») — requête vérifiée par le serveur, en lecture seule, montrée avec son résultat
- **Avis 👍 / 👎** sur chaque réponse, avec remarque facultative, pour améliorer la qualité en continu

**Documents**
- Dossiers et **partages réseau Windows / NAS (SMB) lus directement**, sans lecteur à monter : PDF, Word, Excel, PowerPoint, TXT, CSV
- **Indexation en arrière-plan** pour les très gros volumes : progression visible, annulation, reprise automatique après redémarrage, réindexation planifiée (toutes les heures, chaque jour…)
- **Documents scannés et images** (PNG, JPG, TIFF) lus par reconnaissance de caractères (OCR), en français
- **Comparaison de deux versions** d'un document : différences ligne par ligne et résumé des changements par l'IA
- Indexation incrémentale : seuls les fichiers nouveaux ou modifiés sont retraités ; fichiers supprimés retirés de l'index
- Recherche hybride : mots-clés (insensible aux accents) + sens (recherche sémantique), puis **reclassement par un modèle spécialisé** (reranking) pour garder les passages les plus pertinents

**E-mails (Microsoft 365 et Exchange sur site)**
- Microsoft 365 ou **Exchange Server sur site** (EWS, sans passer par le cloud) ; connexion en **lecture seule** ; pièces jointes indexées
- Recherche par expéditeur, destinataire, objet, dates
- Résumé d'une conversation entière ; chacun ne lit que **sa** boîte (boîtes partagées sur autorisation)

**Sécurité**
- Comptes locaux, **Active Directory / LDAP** ou **connexion unique Microsoft (Entra ID)** et autres fournisseurs OpenID Connect, rôles et permissions
- **Double authentification** (code à 6 chiffres d'une application Authenticator, codes de secours), facultative ou imposée à toute l'entreprise
- Sessions sécurisées, verrouillage après tentatives échouées, limitation de débit
- Secrets chiffrés, HTTPS, **journal d'audit** consultable (connexions, lectures, recherches, envois à l'IA)

**Tableau de bord**
- Pour chacun : ses questions, ses conversations, les documents et e-mails auxquels il a accès
- Pour la direction : utilisateurs actifs, questions posées, alertes de sécurité, état de l'indexation, **taux de satisfaction** des réponses

**Administration**
- Gestion des utilisateurs, rôles et sources depuis l'interface
- État du moteur IA, suivi des indexations et des erreurs
- **Santé du système** en un coup d'œil : base, moteur IA, sauvegardes, espace disque, indexation
- **Sauvegardes automatiques quotidiennes, chiffrées** (AES-256) et vérifiées, avec rotation ; restauration en une commande
- **Banc d'évaluation** : questions de référence rejouées automatiquement pour mesurer la précision, les citations et l'absence de fuite de droits

**Démonstration**
- Entreprise fictive prête à présenter (« Atelier Lumen ») : documents, deux versions d'un contrat, e-mails, trois profils aux droits différents — une commande : `python -m app.cli seed-demo`

**Application de bureau**
- `ELYSION.exe` pour Windows : raccourci sur le bureau, ouverture dans une fenêtre dédiée

---

## Comment ça marche

```mermaid
flowchart LR
    U["👤 Collaborateur<br/>navigateur ou ELYSION.exe"] -->|HTTPS| N[Nginx]
    N --> A["API ELYSION<br/>droits d'accès vérifiés"]
    A --> P[("PostgreSQL + pgvector<br/>index privé")]
    A --> O["🧠 Modèle IA local<br/>Ollama"]
    F["📁 Serveurs de fichiers / NAS"] -->|indexation| A
    M["✉️ Microsoft 365<br/>lecture seule"] -.->|mode hybride| A
    subgraph "Votre réseau"
      N
      A
      P
      O
      F
    end
```

1. **Indexation** : ELYSION lit vos sources autorisées, découpe les documents et calcule leur représentation sémantique.
2. **Question** : la recherche ne porte que sur les documents que l'utilisateur a le droit de consulter.
3. **Réponse** : le modèle d'IA rédige à partir des seuls extraits retrouvés, et ELYSION affiche les sources.

---

## Deux modes de déploiement

| | **On-premise** | **Hybride** |
|---|---|---|
| Serveur, base, index | Chez vous | Chez vous |
| Modèle d'IA | Local | Local ou distant, au choix |
| Données envoyées à l'extérieur | **Aucune** | Uniquement les sources que vous autorisez |
| E-mails Microsoft 365 | Désactivé | Disponible |
| Idéal pour | Données sensibles, secteurs réglementés | Besoin d'un modèle plus puissant |

---

## Prérequis

| | Pilote (≤ 20 utilisateurs) | Production (jusqu'à 250 utilisateurs) |
|---|---|---|
| Serveur | Windows 10/11 ou Linux, Docker | Linux recommandé, Docker |
| Mémoire | 16 Go | 32 Go et plus |
| Carte graphique | Recommandée (8 Go de VRAM) | Recommandée (16 Go de VRAM et plus) |
| Postes utilisateurs | Navigateur récent ou Windows 10/11 | Idem |

Les besoins réels dépendent du volume de documents et du modèle d'IA choisi : ils sont dimensionnés pendant le pilote.

---

## Installation

📘 **Guide pas à pas (PDF) : [`Guide-installation-serveur-ELYSION.pdf`](Guide-installation-serveur-ELYSION.pdf)** — et pour les PC des employés : `desktop/Guide-installation-ELYSION.pdf`.

L'installation se fait en quelques commandes sur un serveur équipé de Docker :

```powershell
python infrastructure/scripts/init_env.py      # configuration et secrets générés automatiquement
python infrastructure/scripts/make_cert.py     # certificat HTTPS
docker compose up -d --build                   # démarrage
docker compose exec backend python -m app.deploy_check   # vérification
```

Puis, sur chaque poste : `desktop/Installer.cmd` crée le raccourci **ELYSION** sur le bureau.

📘 Guide complet : [`docs/installation.md`](docs/installation.md) · Sécurité : [`docs/security.md`](docs/security.md) · Microsoft 365 : [`docs/microsoft365.md`](docs/microsoft365.md) · Développement : [`docs/development.md`](docs/development.md)

---

## Questions fréquentes

**Nos documents servent-ils à entraîner une IA ?**
Non. Le modèle est utilisé tel quel, sur vos serveurs. Vos documents sont seulement indexés dans votre propre base de données.

**ELYSION peut-il modifier ou supprimer nos fichiers ou e-mails ?**
Non. Les dossiers sont montés en lecture seule, les partages réseau et Exchange sont lus avec un compte en lecture, et Microsoft 365 est connecté avec une permission de lecture uniquement.

**Que se passe-t-il si un collaborateur quitte l'entreprise ?**
Désactiver son compte coupe immédiatement toutes ses sessions. Avec Active Directory, ses droits suivent ceux de l'annuaire.

**Et si l'IA se trompe ?**
Chaque affirmation tirée de vos documents est accompagnée de sa source, consultable en un clic. Les réponses sans source sont clairement signalées.

**Peut-on l'essayer ?**
Oui : une démonstration sur une entreprise fictive se lance en une commande, puis un pilote sur un périmètre limité (un service, quelques dossiers) permet de mesurer le gain avant tout déploiement.

---

## Feuille de route

- ✅ **Version 1.0 (pilote)** : assistant sourcé, documents, e-mails Microsoft 365, sécurité et audit, Active Directory, interface, application Windows, déploiement Docker
- ✅ **Version 1.1** : OCR des documents scannés, comparaison de versions, tableau de bord, réponses en temps réel
- ✅ **Version 1.2** : fichiers joints à la conversation, reranking, mode démonstration
- ✅ **Version 1.3** : avis sur les réponses et banc d'évaluation, connexion unique Microsoft, sauvegardes automatiques chiffrées et santé du système
- ✅ **Version 1.4** : connecteur bases SQL (fiches et questions chiffrées, droits par table et par rôle)
- ✅ **Version 1.5** : agent ELYSION sur les PC (fichiers personnels, Windows et Mac)
- ✅ **Version 1.6** : partages réseau SMB et Exchange sur site, double authentification, indexation en arrière-plan planifiable

---

<p align="center">
  <strong>ELYSION</strong> — l'intelligence de votre entreprise, sans compromis sur la confidentialité.<br>
  <sub>Contact et démonstration : <em>[à compléter]</em></sub>
</p>
