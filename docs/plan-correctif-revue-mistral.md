# Plan correctif : revue de Mistral sur la 0.4.0a1

Base examinée : v0.4.0a1, commit `1b067b4`. Rédigé le 27/12/2026.
**Aucun code n'est modifié à ce stade** : ce document fixe seulement ce qui sera fait.

Niveaux de preuve : **reproduit** (exécuté sur un NAS simulé), **lu** (constaté dans le code),
**à vérifier** (demande un vrai NAS). Rien n'a été essayé sur un vrai NAS pour cette revue.

État vérifié : 335 tests réussis, interface graphique comprise.

## Décisions validées

| N° | Décision |
|---|---|
| D1 | La 0.4.0a2 contient les cinq corrections R1 à R5, ensemble, et aucune nouvelle fonction |
| D2 | Un dossier dont la corbeille n'est pas vide n'est **pas** vide : RelaxNAS refuse de le supprimer et explique pourquoi |
| D3 | RelaxNAS regarde seulement si la corbeille est vide. Il ne montre pas son contenu, n'y récupère rien et ne la vide jamais : cela reste à faire dans DSM, par un administrateur |

D2 change la règle de la feuille de route (« Suppression sans risque »), qui ignore aujourd'hui
la corbeille. `ROADMAP.md` sera mis à jour au moment de coder.

## Corrections de la 0.4.0a2

### R1. Changement appliqué mais annoncé en échec (priorité haute)

- **Où :** `relaxnas/apply.py`, `apply_changes` et `rollback_of` ; `relaxnas/gui.py`, `_run_apply`.
- **Constat (reproduit, droits des dossiers) :**
  - le NAS applique le droit mais répond trop tard : statut « échec », aucun retour arrière proposé ;
  - la réponse est coupée ou illisible à la relecture : l'erreur n'est pas une `DsmError`, le
    changement reste « prévu » et, s'il est le premier du lot, aucun journal n'est écrit.
- **À vérifier :** `accounts.py` et `folders.py` suivent la même construction (lu, non reproduit).
- **Solution :** un statut « incertain » dès qu'une erreur survient après l'envoi ; relecture du
  NAS pour trancher si possible ; journal toujours écrit ; retour arrière proposé.
- **Tests :** délai dépassé après l'envoi, réponse coupée, réponse de forme inattendue. Vérifier à
  chaque fois le statut, le journal et le retour arrière.

### R2. Droits du groupe administrators modifiables

- **Où :** `gui.py`, `_sync_switches` et `_on_toggle` ; `apply.py`, `refusal` ;
  `dsm_client.py`, `is_allowed_write`.
- **Constat (reproduit) :** dans « Par personne », les cases du groupe `administrators` sont
  actives. On obtient « administrators : lecture/écriture → aucun », sans refus. Le garde-fou
  accepte aussi `administrators`, `http` et `admin`.
- **Solution :** verrouiller ces cases, et refuser `administrators` et `http` dans `apply.py`
  **et** dans le garde-fou.
- **Tests :** cases verrouillées dans l'interface ; refus avant envoi dans les deux autres couches.

### R3. Dossier cru vide à tort

- **Où :** `essai_suppression.py`, `folder_files`.
- **Portée actuelle :** le dossier d'essai `RelaxEssai` seulement. À corriger **avant** de proposer
  les suppressions dans l'interface.
- **Constat (reproduit) :** une réponse vide, ou sans liste `files`, est comprise comme « dossier
  vide », et le dossier est supprimé.
- **Solution :** sans liste `files` valide, répondre « illisible » et garder le dossier. Appliquer
  D2 : lire aussi le contenu de `#recycle` ; corbeille non vide ou illisible = refus.
- **Tests :** réponse vide, `files` absent, sous-dossier (`isdir`), corbeille vide, pleine, illisible.
- **À vérifier sur le NAS :** ce que DSM renvoie pour une corbeille (vide, pleine, avec ses
  fichiers techniques). Ne rien deviner.

### R4. Réponse inattendue du NAS : plantage de la lecture

- **Où :** `inventory.py`, `rights_matrix`.
- **Constat (reproduit) :** une liste à la place d'un dictionnaire lève `AttributeError`, alors que
  le README promet que l'inventaire « n'échoue jamais en bloc ».
- **Solution :** vérifier les types, signaler le dossier comme illisible et continuer. Ne jamais
  transformer une réponse illisible en « aucun droit ».
- **Tests :** liste au lieu d'un dictionnaire ; éléments qui ne sont pas des dictionnaires.

### R5. Perte d'accès non annoncée pour un compte désactivé

- **Où :** `rights.py`, `set_access` ; plan affiché avant application.
- **Constat (reproduit) :** quand un groupe ne donne plus accès à un dossier, ses membres
  désactivés ne reçoivent pas de droit personnel. C'est voulu, mais le plan ne le dit pas.
- **Cas voisin (reproduit) :** même effet pour un administrateur, si le groupe `administrators`
  n'a pas de droit sur ce dossier.
- **Solution :** une ligne dans le plan, avant d'appliquer, nommant les comptes concernés.
- **Tests :** la ligne apparaît dans les deux cas, et seulement dans ceux-là.

## Essais sur les NAS de test (DS411, puis DS415+)

1. Créer un sous-dossier **vide** dans `RelaxEssai`, puis lancer `--essai-suppression`.
   Résultat attendu : « [PROTÉGÉ] », dossier gardé. Faisable dès maintenant ; cela tranche le
   point « critique » de Mistral.
2. Après correction : même essai avec un fichier dans la corbeille de `RelaxEssai`, puis corbeille vidée.
3. Après correction : droits du groupe `administrators` verrouillés, puis un changement normal et
   son retour arrière sur `RelaxTest`.

## Avis sur la revue de Mistral (8/10)

| Point | Avis | Suite |
|---|---|---|
| « Critique » : sous-dossiers ignorés avant suppression | Très probablement une fausse alerte. Mistral a simulé une liste `folders` séparée ; la bibliothèque py-synologydsm-api lit fichiers et dossiers dans `files`, avec `isdir`, et RelaxNAS garde alors le dossier. Documentation officielle non consultée | Essai 1 ; vrai défaut voisin en R3 |
| `rights_matrix` plante | Reproduit | R4 |
| Garde-fou : cible non restreinte | Vrai, et atteignable depuis l'interface | R2 |
| `set_access` : perte d'accès invisible | Reproduit | R5 |
| `audit.find()` trop large | Risque théorique ; bilans validés sur deux NAS | Au fil de l'eau |
| Copies et journaux dans le dossier courant | D'accord | Proposé, voir plus bas |
| Pagination au-delà de 50 | Inutile : un seul élément suffit à refuser | Rien |
| `__init__.py` importe `cli` | Faux : il ne contient que la version | Rien |
| Variable `groups` réutilisée, code mort dans `essai.py`, `finally` absent, membres privés dans `diagnostic.py` | Vrai, sans effet aujourd'hui | Petit nettoyage |
| Code 2FA faux : tout recommencer | Vrai | Avec la connexion 2FA prévue |

R1 et l'accès aux cases d'`administrators` depuis l'interface n'étaient pas signalés par Mistral.

## Proposé, pas encore décidé

- Avant l'appel à testeurs : un dossier fixe et visible pour les copies et les journaux.
- Ensuite : les suppressions sans risque dans l'interface, déjà prévues dans la feuille de route.
