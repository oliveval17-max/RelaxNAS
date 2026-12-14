# RelaxNAS

Prototype d'inventaire **en lecture seule** de la configuration d'un NAS Synology (DSM 6.2 et 7.x).

Première brique du projet RelaxNAS : avant d'automatiser quoi que ce soit, l'outil sait **lire** ce qui existe déjà — utilisateurs, groupes, dossiers partagés, services (SMB, NFS, FTP…), SSH, auto-block — et l'exporter en instantané JSON.

## Garanties de sécurité

- **Lecture seule imposée par le code** : seules les méthodes `list`, `list_share`, `get`, `getinfo`, `load` et `query` passent (plus `login`/`logout`). Toute autre méthode est refusée avant envoi au NAS.
- **Aucun accès aux fichiers** : la configuration du NAS est lue, jamais le contenu des dossiers.
- **Mot de passe** : demandé à la volée, envoyé en POST (jamais dans l'URL), gardé en mémoire, jamais écrit sur disque.
- **Déconnexion propre** : la session API est fermée à la fin de la lecture.
- **2FA compatible (ligne de commande)** : si le compte a la vérification en 2 étapes activée, le code à 6 chiffres est demandé **une seule fois, à la connexion**. Un refus 403 en cours de lecture n'est pas une demande 2FA.

## Installation

RelaxNAS fonctionne sous **Windows 11** et **Linux (Debian 12 de préférence)**,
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

- `192.168.1.6` : adresse locale du NAS
- `--insecure` : à utiliser si le NAS a un certificat HTTPS auto-signé (cas par défaut en local). Sans cette option, il faut que le certificat soit validé par ton PC.
- Par défaut HTTPS sur le port 5001. Si ton NAS n'a pas le HTTPS activé : `--scheme http --port 5000`.

Le mot de passe administrateur est demandé après le lancement.

À la fin, l'outil affiche un résumé à l'écran et enregistre un fichier `relaxnas_snapshot_<host>_<date>.json`.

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

- [x] **v0.1 — Lecteur de configuration** : inventaire complet (utilisateurs, groupes, dossiers, droits via enveloppe compound, services, SSH, auto-block) + export JSON horodaté
- [ ] v0.2 — Interface graphique à coches (Tkinter, style maquettes) : connexion, matrice des droits dossiers × utilisateurs, plan/dry-run — **en cours** (alpha : `python -m relaxnas --gui`)
- [ ] v0.2 — Assistant de connexion : détection du port (5001/5000/custom), détection de l'état du NAS (configuré / réinitialisé d'après l'erreur 409 « mot de passe à changer »), max 2 tentatives pour respecter l'auto-block
- [ ] v0.3 — Application du profil : utilisateurs, groupes, dossiers, droits, services (après récapitulatif validé)
- [ ] v0.4 — Profils réutilisables (YAML/JSON) pour déployer d'un NAS à l'autre

Cibles : DS416play (DSM 7.2.1), DS415+ (DSM 7.1.1), DS214 (DSM 7.1.1, club nautique). Banc de test DSM 6 : DS411 (DSM 6.2.4).

## Limites connues

- L'API interne de DSM n'est pas documentée officiellement par Synology ; certaines réponses peuvent varier selon la version. Les sections non lues sont signalées dans `meta.errors`.
- DSM 6.2 : validé en lecture sur un DS411 (DSM 6.2.4). Les API Rsync et dossiers personnels portent un autre nom sur DSM 6 et ne sont pas encore lues.
- Interface graphique : la connexion d'un compte avec 2FA n'est pas encore gérée (utiliser la ligne de commande).
