# Connecteur e-mails Microsoft 365 (lecture seule)
ELYSION lit les boîtes via Microsoft Graph avec l'**application** (permission `Mail.Read`, aucune écriture, aucun envoi). Seuls des `GET` sont émis ; un test l'impose.

## 1. Côté Microsoft (administrateur du tenant)
1. Entra ID → *Inscriptions d'applications* → Nouvelle (locataire unique). Notez l'**ID d'application (client)** et l'**ID de l'annuaire (tenant)**.
2. *Autorisations de l'API* → Microsoft Graph → **Autorisations d'application** → `Mail.Read` → *Accorder le consentement administrateur*.
3. *Certificats et secrets* → nouveau **secret client** (copiez la valeur ; notez son expiration).
4. **Limitez l'accès aux seules boîtes voulues** (sinon `Mail.Read` couvre tout le tenant) : stratégie d'accès d'application Exchange Online (`New-ApplicationAccessPolicy -AppId <client> -PolicyScopeGroupId <groupe> -AccessRight RestrictAccess`, vérifiez avec `Test-ApplicationAccessPolicy`) ou son équivalent actuel « RBAC for Applications » — suivez la documentation Microsoft en vigueur.
## 2. Côté ELYSION
```powershell
python -m app.cli gen-vault-key          # génère une clé de coffre
# .env :  ELYSION_VAULT_KEYS=<la clé>    (à sauvegarder à part : sans elle les secrets sont illisibles)
```
Administration → « Ajouter des boîtes Microsoft 365 » : tenant, ID client, secret, boîtes, nombre de jours (90 par défaut), accès supplémentaires. Puis **Indexer**. Le secret est chiffré (Fernet) et n'est plus jamais affiché ni journalisé ; pour le renouveler : bouton **Secret**.
## 3. Qui voit quoi
Par défaut, **seul le propriétaire de la boîte** lit ses messages : il faut qu'un utilisateur ELYSION ait **la même adresse e-mail** que la boîte (ACL `mail:<adresse>`) **et** la permission `emails:read`. Boîte partagée : ajoutez un accès supplémentaire (`role:direction`, `user:<id>`…). Pas de passe-droit administrateur. Modifier les accès prend effet à l'indexation suivante, sans retélécharger les messages.
## 4. Fonctionnement
Fenêtre glissante (jours configurables) ; seuls les messages nouveaux ou modifiés sont retéléchargés ; pièces jointes TXT/CSV/PDF/DOCX/XLSX/PPTX indexées (limite de taille) ; brouillons ignorés ; messages supprimés retirés de l'index (dans la fenêtre observée). Azure injoignable ou secret refusé → indexation « échouée », rien n'est supprimé. Une boîte inaccessible n'empêche pas les autres. Plafond de 2000 messages par boîte et par passage (`ELYSION_MAIL_MAX_PER_MAILBOX`) ; au-delà, les suppressions sont suspendues et signalées.
## 5. Rotation de la clé de coffre
Placez la **nouvelle** clé en premier : `ELYSION_VAULT_KEYS=<nouvelle>,<ancienne>`, lancez `python -m app.cli rotate-secrets`, puis retirez l'ancienne.
## Limites
Testé uniquement contre un Graph simulé (pas contre un vrai tenant). Pas de requêtes delta ni de webhooks (synchronisation par passage). Dossiers : tous ceux exposés par `/messages` (pas de filtre par dossier). Boîtes partagées/archives en ligne non spécifiques. Les e-mails chiffrés/signés S/MIME ne sont pas déchiffrés.
