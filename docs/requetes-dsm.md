# Requêtes DSM relevées dans l'interface web

Règle du projet : **ne jamais deviner un champ DSM**. Chaque requête d'écriture que
RelaxNAS enverra doit d'abord avoir été relevée ici, dans l'interface DSM, avec les
outils de développement du navigateur (onglet Réseau).

Aucune donnée réelle : seuls un dossier et un compte de test sont utilisés
(`RelaxTest`, `relaxtest`). Les identifiants de session (`_sid`, `SynoToken`) ne
sont jamais recopiés.

## Droits d'un dossier partagé — DSM 6.2.4 (DS411, 21/12/2026)

Relevé dans **Panneau de configuration → Dossier partagé → RelaxTest → Modifier →
Permissions**, en cochant une case puis **OK**.

### Écriture

DSM envoie un lot (`SYNO.Entry.Request`, `mode="sequential"`, `stop_when_error=true`)
dont la **première** requête change le droit :

```json
{"api": "SYNO.Core.Share.Permission", "method": "set", "version": 1,
 "name": "RelaxTest", "user_group_type": "local_user",
 "permissions": [{"name": "relaxtest", "is_readonly": false, "is_writable": true,
                  "is_deny": false, "is_custom": false}]}
```

| Case cochée dans DSM | is_readonly | is_writable | is_deny |
|---|---|---|---|
| Lecture/écriture | false | **true** | false |
| Lecture seule | **true** | false | false |
| Pas d'accès | false | false | **true** |

- **Seul le compte modifié est envoyé**, pas la liste complète : les autres droits ne sont pas réécrits.
- Pour un **groupe** : même requête avec `"user_group_type": "local_group"` (relevé avec le groupe `users`).
- La **deuxième** requête du lot est un `SYNO.Core.Share` `set`, **chiffré par le navigateur**
  (`__cIpHeRtExT`, RSA + AES) : l'interface réenregistre l'onglet Général du dossier. Illisible
  et a priori inutile pour un changement de droit. **À vérifier** : `SYNO.Core.Share.Permission`
  `set` seul suffit (essai sur RelaxTest uniquement, puis relecture).
- **Personnalisé** (`is_custom`) ouvre l'éditeur de droits fins (ACL : traverser, lister,
  attributs…). RelaxNAS ne l'écrit jamais : il l'affiche « personnalisé » et laisse DSM s'en charger.
- **Retirer un droit** (aucune case cochée) : non relevé dans l'interface, mais vérifié par
  l'essai d'écriture sur DSM 7 : les trois valeurs à `false` donnent bien « aucun » à la relecture.

### Lecture (faite par l'interface pour réafficher la fenêtre)

Requête directe, hors lot :

```
api=SYNO.Core.Share.Permission  method=list  version=1
name="RelaxTest"  user_group_type="local_user" (ou "local_group")
action="enum"  offset=0  limit=50  is_unite_permission=false  with_inherit=true
```

RelaxNAS lit aujourd'hui avec `action="find"` et `with_inherit=false` (validé sur DS411 et DS415+).

## Essai d'écriture : `--essai-ecriture`

Plutôt que de relever DSM 7 dans le navigateur, RelaxNAS essaie lui-même la requête
ci-dessus, **uniquement** pour le compte `relaxtest` sur le dossier `RelaxTest` (le
client refuse toute autre écriture avant le moindre envoi). Pour chaque droit
(lecture/écriture, lecture seule, pas d'accès, puis aucun), il envoie la requête, relit
le NAS et compare ; il s'arrête au premier écart et remet toujours le droit de départ.
Un droit « personnalisé » de départ arrête l'essai sans rien envoyer.

Le compte rendu `relaxnas_essai_ecriture_*.json` indique, pour chaque droit, la forme
qui a marché (lot ou requête directe) et ce que le NAS a relu.

## Droits d'un dossier partagé — DSM 7

**Vérifié le 21/12/2026** sur le DS415+ (DSM 7.1.1-42962 Update 10, Linux Mint) avec
`--essai-ecriture` : la requête relevée sur DSM 6 fonctionne telle quelle.

| Droit envoyé | Forme | Relu sur le NAS |
|---|---|---|
| lecture/écriture | lot (compound) | lecture/écriture |
| lecture seule | lot (compound) | lecture seule |
| pas d'accès | lot (compound) | pas d'accès |
| aucun (3 valeurs à false) | lot (compound) | aucun |

- Le lot ne contient **que** `SYNO.Core.Share.Permission` `set` : la seconde requête chiffrée
  de l'interface (`SYNO.Core.Share` `set`) n'est **pas nécessaire**.
- Droit de départ remis et vérifié.
- Même essai réussi sur le DS411 (DSM 6.2.4 Update 9, Windows 11) le 22/12/2026 : 4 droits sur 4, par le lot seul.

## Comptes et groupes : `--essai-comptes` (v0.4)

**Vérifié le 23/12/2026** sur le DS411 (DSM 6.2.4-25556 Update 9, Windows 11) : 7 étapes
sur 7, chaque fois par le lot (compound) seul, relues sur le NAS et confirmées dans DSM.

| Étape | Requête | Paramètres |
|---|---|---|
| Créer le compte, désactivé | `SYNO.Core.User` `create` v1 | `name`, `password`, `description`, `email`, `expired: "now"`, `cannot_chg_passwd: false`, `passwd_never_expire: true`, `notify_by_email: false`, `send_password: false` |
| Description et e-mail | `SYNO.Core.User` `set` v1 | `name`, `description`, `email`, `expired` (seulement les champs changés suffisent) |
| Activer / désactiver | `SYNO.Core.User` `set` v1 | `name`, `expired: "normal"` ou `"now"` |
| Créer le groupe | `SYNO.Core.Group` `create` v1 | `name`, `description` |
| Ajouter / retirer un membre | `SYNO.Core.Group.Member` `add` / `remove` v1 | `group`, `name: ["compte"]` (liste) |

- Le mot de passe part en clair **dans la connexion HTTPS** : le chiffrement que fait la page
  web de DSM n'est pas nécessaire.
- **Mot de passe trop simple** (ex. « 1234 », règle « refuser les mots de passe faibles »
  active) : refusé avec le code **3121** (lot) ou **3103** (requête directe), pour toutes
  les formes. RelaxNAS l'affiche comme « Mot de passe refusé : il ne respecte pas les règles
  de mot de passe du NAS ».
- La forme `SYNO.Core.User.Group` `join` (tâche de fond) reste en secours, non essayée.
- Rien n'est supprimé par RelaxNAS : compte et groupe d'essai supprimés à la main dans DSM.

### Groupes : description (DS411, DSM 6.2.4, 24/12/2026)

`SYNO.Core.Group` `list` v1 renvoie `"description": ""` pour **tous** les groupes, même
demandée avec `additional: ["description"]`, alors que DSM affiche bien « System default
admin group », « Essai groupes »… La création (`create` avec `description`) l'enregistre bien.
RelaxNAS considère donc la description comme illisible quand les groupes de DSM
(administrators, users) arrivent sans description : sur ce DSM, elle se modifie dans DSM.

## Suppressions sans risque : `--essai-suppression` (option B)

**Vérifié le 24/12/2026** sur le DS411 (DSM 6.2.4-25556 Update 9) : 7 étapes sur 7, toutes
par le lot (compound), relues sur le NAS.

| Étape | Requête | Paramètres |
|---|---|---|
| Dossier vide ? | `SYNO.FileStation.List` `list` v1 | `folder_path: "/RelaxEssai"` (`@eaDir` ignoré ; `#recycle` et `#snapshot` vérifiés à part, voir plus bas) |
| Supprimer le dossier | `SYNO.Core.Share` `delete` v1 | `name: ["RelaxEssai"]` |
| Supprimer le compte | `SYNO.Core.User` `delete` v1 | `name: ["relaxessai"]` |
| Supprimer le groupe | `SYNO.Core.Group` `delete` v1 | `name: ["relaxgroupe"]` |

Création du dossier : `SYNO.Core.Share` `create` v1, `name` et `shareinfo` (name, name_org
vide, vol_path, desc, enable_recycle_bin, recycle_bin_admin_only), par le lot ; modification
avec `set` (name_org = name). Vérifié avec `--essai-dossiers` le même jour.

### DSM 7 (DS415+, DSM 7.1.1-42962 Update 10, 25/12/2026)

`--essai-dossiers` (4/4) et `--essai-suppression` (7/7) réussis avec les mêmes requêtes que
sur DSM 6. Sur DSM 7, la liste des groupes donne bien leur description, et
`SYNO.Core.Group` `set` (`name`, `description`) la modifie : vérifié dans DSM.

### Corbeille et instantanés : à relever (28/12/2026)

`--essai-suppression` pose aussi ces questions, en lecture seule, et garde les réponses brutes dans
son compte rendu (`relaxnas_essai_suppression_*.json`, rubrique `seen`) :

| Question | Requête | Pas encore vérifié sur un NAS |
|---|---|---|
| Corbeille vide ? | `SYNO.FileStation.List` `list`, `folder_path: "/RelaxEssai/#recycle"` | ce que contient une corbeille vide |
| Instantanés visibles ? | la même, avec `/RelaxEssai/#snapshot` | la réponse quand le dossier n'existe pas (code 408 attendu) |
| Instantanés non visibles ? | `SYNO.Core.Share.Snapshot` `list`, `name` | paramètres et forme de la réponse (`snapshots`, `total`) |

Relevé sur le DS411 (DSM 6.2.4 Update 9, 30/12/2026) : après « Vider la corbeille » dans DSM, il reste
un fichier `desktop.ini` (`isdir: false`) dans `#recycle`. RelaxNAS l'ignore, à cet endroit seulement.
Un sous-dossier vide apparaît bien dans `files`, avec `isdir: true`. Sans instantané : `#snapshot`
répond code 408.

Relevé sur le DS415+ (DSM 7.1.1 Update 10, 31/12/2026), avec un instantané présent :
- `SYNO.Core.Share.Snapshot` `list` **v1** répond `{"snapshots": [], "total": 0}` : **faux**, à ne jamais utiliser ;
- la même en **v2** (`name` seul suffit) répond `{"snapshots": [{"time": "GMT+01-2026.12.31-19.07.49"}], "total": 1}`,
  et `total: 0` pour un dossier sans instantané ;
- `#snapshot` répond code 408 même quand un instantané existe : ce code ne prouve rien ;
- corbeille vidée : `desktop.ini` reste, comme sur DSM 6.

Sans la v2, RelaxNAS garde le dossier. À relever sur le DS411 : a-t-il la v2 ?

Tant que ce n'est pas relevé, toute réponse différente de celle attendue fait **garder** le dossier.
