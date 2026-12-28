# RelaxNAS

Prototype d'inventaire **en lecture seule** de la configuration d'un NAS Synology (DSM 6.2 et 7.x).

Première brique du projet RelaxNAS : avant d'automatiser quoi que ce soit, l'outil sait **lire** ce qui existe déjà — utilisateurs, groupes, dossiers partagés, services (SMB, NFS, FTP…), SSH, auto-block — et l'exporter en instantané JSON.

## Garanties de sécurité

- **Lecture seule imposée par le code** : seules les méthodes `list`, `list_share`, `get`, `getinfo`, `load`, `load_info` et `query` passent (plus `login`/`logout`). Toute autre méthode est refusée avant envoi au NAS.
- **Aucun accès aux fichiers** : la configuration du NAS est lue, jamais le contenu des dossiers.
- **Mot de passe** : demandé à la volée, envoyé en POST (jamais dans l'URL), gardé en mémoire, jamais écrit sur disque.
- **Déconnexion propre** : la session API est fermée à la fin de la lecture.
- **2FA compatible (ligne de commande)** : si le compte a la vérification en 2 étapes activée, le code à 6 chiffres est demandé **une seule fois, à la connexion**. Un refus 403 en cours de lecture n'est pas une demande 2FA.

## Installation

RelaxNAS fonctionne sous **Windows 11** et **Linux** (Debian 12, Linux Mint),
avec Python 3.11 ou plus récent. Les deux systèmes sont vérifiés automatiquement
à chaque modification (GitHub Actions).

### Windows 11

1. Installer Python : `winget install Python.Python.3.12` (ou python.org, en cochant « Add python.exe to PATH »).
2. Dans le dossier du projet :

```powershell
py -m pip install -r requirements.txt
py -m relaxnas --gui
```

### Debian 12

Sur Debian, tkinter s'installe à part et pip impose un environnement virtuel :

```bash
sudo apt install python3-tk python3-venv
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m relaxnas --gui
```

Dans les exemples suivants, remplacer `python` par `py` (Windows) ou `.venv/bin/python` (Debian).

## Utilisation

```bash
python -m relaxnas 192.168.1.6 --insecure
```

- `192.168.1.6` : adresse locale du NAS. `192.168.1.6:5001` et l'adresse copiée du navigateur
  (`https://192.168.1.6:5001/`) marchent aussi, dans l'interface graphique également.
- `--insecure` : à utiliser si le NAS a un certificat HTTPS auto-signé (cas par défaut en local). Sans cette option, il faut que le certificat soit validé par ton PC.
- Par défaut HTTPS sur le port 5001. Si ton NAS n'a pas le HTTPS activé : `--scheme http --port 5000`.

Le mot de passe administrateur est demandé après le lancement.

À la fin, l'outil affiche un résumé à l'écran et enregistre un fichier `relaxnas_snapshot_<host>_<date>.json`.

### Où sont mes fichiers ?

Copies, journaux, comptes rendus et rapports vont toujours au même endroit : le dossier
**`RelaxNAS-fichiers`**, dans ton dossier personnel (`C:\Users\ton-nom` sous Windows, `/home/ton-nom`
sous Linux). Il est créé au premier besoin. Après une application, le bouton « Ouvrir le dossier »
y mène. En ligne de commande, `--output DOSSIER` permet d'en choisir un autre. Il contient les noms
des comptes et des dossiers du NAS : à garder pour soi.

### Interface graphique (v0.2, alpha)

```bash
python -m relaxnas --gui
python -m relaxnas 192.168.1.6 --gui --insecure --user admin   # champs pré-remplis
```

Interface CustomTkinter (thème sombre, palette RelaxNAS) : connexion au NAS,
droits des **utilisateurs et des groupes** sur chaque dossier partagé
(lecture/écriture à cocher), puis plan **dry-run** des différences.
Aucune modification du NAS : l'application du profil arrivera en v0.3, après
récapitulatif validé.

### Connexion

Le port est détecté automatiquement : HTTPS (5001) d'abord, puis HTTP (5000).
RelaxNAS ne repasse jamais en HTTP à cause d'un certificat refusé : il propose
l'option « Accepter le certificat du NAS » (`--insecure`). Après deux mots de passe refusés,
il s'arrête, pour ne pas déclencher le blocage automatique du NAS.

### Bilan de sécurité (lecture seule)

```bash
python -m relaxnas 192.168.1.6 --insecure --bilan          # lecture du NAS + bilan détaillé
python -m relaxnas --depuis relaxnas_snapshot_xxx.json     # bilan d'un instantané déjà enregistré
```

Les points du bilan (une trentaine) sont classés **risqué**, **à améliorer**, **conforme**, **information**
ou **non vérifié**, avec une explication simple et l'endroit où le régler dans DSM.
La 2FA est toujours une simple information : RelaxNAS ne l'impose jamais.
Dans l'interface graphique : onglet **Bilan de sécurité** ; survoler les « ? »
affiche l'explication de chaque point.

### Rapport imprimable (PDF)

Dans l'interface graphique : onglet **Bilan de sécurité**, bouton **Enregistrer le rapport**.
En ligne de commande :

```bash
python -m relaxnas 192.168.1.6 --insecure --rapport                  # lecture du NAS + rapport
python -m relaxnas --depuis relaxnas_snapshot_xxx.json --rapport     # depuis une copie déjà enregistrée
```

Première page : le résumé et ce qu'il y a à faire. Ensuite : le bilan expliqué point par point,
puis la configuration (comptes, groupes, droits des dossiers, services de fichiers).
Le rapport contient les noms des comptes et des dossiers : à garder pour soi.

Après une mise à jour de RelaxNAS, relancer `pip install -r requirements.txt` : le rapport utilise
un nouveau composant (`fpdf2`). Police : DejaVu Sans, licence libre dans `relaxnas/assets/`.

### Essai d'écriture (v0.3, pour les tests)

```bash
python -m relaxnas 192.168.1.6 --insecure --essai-ecriture
```

Change 4 fois le droit du compte `relaxtest` sur le dossier `RelaxTest`, relit le NAS
après chaque changement, puis remet le droit de départ. **Rien d'autre ne peut être
modifié** : le code refuse toute autre écriture. Le dossier et le compte doivent être créés
dans DSM avant l'essai. Il faut taper `OUI` pour lancer l'essai.

### Essai des dossiers partagés (v0.4, pour les tests)

```bash
python -m relaxnas 192.168.1.6 --insecure --essai-dossiers
```

Crée le dossier partagé `RelaxEssai` (vide, sur le volume du premier dossier existant),
change sa description, désactive puis réactive sa corbeille, en relisant le NAS après chaque
étape. **Aucun autre dossier ne peut être touché ; jamais de renommage, de chiffrement ni de
suppression** : le code refuse toute autre écriture. À la fin, supprimer le dossier dans DSM.

### Essai des suppressions sans risque (pour les tests)

```bash
python -m relaxnas 192.168.1.6 --insecure --essai-suppression
```

Crée s'il le faut, puis supprime, le dossier `RelaxEssai` (**seulement s'il est vide**, corbeille
et instantanés compris, vérifié juste avant), le compte `relaxessai` (créé désactivé) et le groupe `relaxgroupe` (**seulement
s'il n'a aucun membre**), en relisant le NAS. Le code refuse toute autre suppression, et
toujours celle de administrators, users, http, admin, guest et homes.

### Onglet « Comptes » (v0.4)

Dans l'interface, l'onglet **Comptes** montre la fiche de chaque utilisateur : description,
e-mail, compte activé ou désactivé, groupes. **« + Nouvel utilisateur »** prépare un compte :
mot de passe masqué (bouton « Afficher » pour vérifier, « Générer » pour en créer un solide),
tapé deux fois, jamais enregistré. Tout passe par « Voir les changements prévus », puis, en
mode écriture, « Appliquer » avec confirmation et mot de passe administrateur ; chaque
changement est relu sur le NAS. RelaxNAS ne supprime jamais de compte : le retour arrière
désactive un compte créé. Le groupe `administrators`, la désactivation d'un administrateur et
celle du compte utilisé par RelaxNAS se règlent dans DSM.

### Essai des comptes (v0.4, pour les tests)

```bash
python -m relaxnas 192.168.1.6 --insecure --essai-comptes
```

Crée le compte `relaxessai` (**désactivé dès sa création**) et le groupe `relaxgroupe`,
change la description et l'e-mail du compte, l'ajoute au groupe puis l'en retire, l'active
puis le désactive, en relisant le NAS après chaque étape. **Aucun autre compte ni groupe ne
peut être touché, et rien n'est supprimé** : le code refuse toute autre écriture. Le mot de
passe du compte d'essai est tapé de façon masquée, jamais enregistré. À la fin, supprimer le
compte et le groupe dans DSM.

## L'instantané JSON

Contenu : infos système (modèle, version DSM, nom), utilisateurs (avec état activé/désactivé), groupes, dossiers partagés (avec volume et corbeille), droits utilisateurs et groupes pour chaque dossier (`share_rights`, `share_group_rights`), ACL, services de fichiers, SSH/telnet, auto-block.

`meta.diagnostics` liste chaque variante d'appel essayée et laquelle a fonctionné : c'est ce qu'il faut regarder après un premier test sur un nouveau NAS.

La section `meta.errors` liste les API qui n'ont pas pu être lues (API absente sur ce DSM, droits insuffisants…) : l'inventaire n'échoue jamais en bloc, il signale et continue. C'est voulu — un NAS en cours de configuration peut avoir des trous.

⚠️ L'instantané contient les noms d'utilisateurs et de dossiers : à conserver dans un cadre privé (pas de dépôt public avec).

## Tests

Les tests tournent sans NAS (réponses DSM simulées) :

```bash
python -m pytest tests/ -v
```

## Feuille de route

Étapes, bancs de test et avancement : voir [ROADMAP.md](ROADMAP.md).

## Limites connues

- L'API interne de DSM n'est pas documentée officiellement par Synology ; certaines réponses peuvent varier selon la version. Les sections non lues sont signalées dans `meta.errors`.
- DSM 6.2 : validé en lecture sur un DS411 (DSM 6.2.4). L'API Rsync porte un autre nom sur DSM 6 et n'est pas encore lue.
- Bilan de sécurité : validé sur DSM 6.2.4 (DS411) et DSM 7.1.1 (DS415+). Un réglage que le NAS ne renvoie pas s'affiche « non vérifié », jamais « conforme ».
- Interface graphique : la connexion d'un compte avec 2FA n'est pas encore gérée (utiliser la ligne de commande).
