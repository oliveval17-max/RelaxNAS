# RelaxNAS

Prototype d'inventaire **en lecture seule** de la configuration d'un NAS Synology (DSM 7.x).

Première brique du projet RelaxNAS : avant d'automatiser quoi que ce soit, l'outil sait **lire** ce qui existe déjà — utilisateurs, groupes, dossiers partagés, services (SMB, NFS, FTP…), SSH, auto-block — et l'exporter en instantané JSON.

## Garanties de sécurité

- **Lecture seule** : seules les méthodes `list`, `get`, `getinfo` et `query` de l'API DSM sont utilisées. Aucune création, modification ou suppression.
- **Aucun accès aux fichiers** : la configuration du NAS est lue, jamais le contenu des dossiers.
- **Mot de passe** : demandé à la volée, gardé en mémoire, jamais écrit sur disque.
- **Déconnexion propre** : la session API est fermée à la fin de la lecture.
- **2FA compatible** : si le compte a la vérification en 2 étapes activée, l'outil demande le code à 6 chiffres à la volée — pas besoin de désactiver la 2FA.

## Installation

```bash
pip install -r requirements.txt
```

## Utilisation

```bash
python -m relaxnas 192.168.1.6 --insecure
```

- `192.168.1.6` : adresse locale du NAS
- `--insecure` : à utiliser si le NAS a un certificat HTTPS auto-signé (cas par défaut en local). Sans cette option, il faut que le certificat soit validé par ton PC.
- Par défaut HTTPS sur le port 5001. Si ton NAS n'a pas le HTTPS activé : `--scheme http --port 5000`.

Le mot de passe administrateur est demandé après le lancement.

À la fin, l'outil affiche un résumé à l'écran et enregistre un fichier `relaxnas_snapshot_<host>_<date>.json`.

## L'instantané JSON

Contenu : infos système (modèle, version DSM, nom), utilisateurs (avec état activé/désactivé), groupes, dossiers partagés (avec corbeille), permissions, services de fichiers, SSH/telnet, auto-block.

La section `meta.errors` liste les API qui n'ont pas pu être lues (API absente sur ce DSM, droits insuffisants…) : l'inventaire n'échoue jamais en bloc, il signale et continue. C'est voulu — un NAS en cours de configuration peut avoir des trous.

⚠️ L'instantané contient les noms d'utilisateurs et de dossiers : à conserver dans un cadre privé (pas de dépôt public avec).

## Tests

Les tests tournent sans NAS (réponses DSM simulées) :

```bash
python -m pytest tests/ -v
```

## Feuille de route

- [x] **v0.1 — Lecteur de configuration** (ce prototype)
- [ ] v0.2 — Écran à coches : comparaison profil souhaité ↔ config réelle (plan / dry-run)
- [ ] v0.2 — Assistant de connexion : détection du port (5001/5000/custom), détection de l'état du NAS (configuré / réinitialisé d'après l'erreur 409 « mot de passe à changer »), max 2 tentatives pour respecter l'auto-block
- [ ] v0.3 — Application du profil : utilisateurs, groupes, dossiers, droits, services
- [ ] v0.4 — Interface graphique (fenêtre à cases à cocher, type maquettes)
- [ ] v0.5 — Profils réutilisables (YAML/JSON) pour déployer d'un NAS à l'autre

Cibles : DS416play (DSM 7.2.1), DS415+ (DSM 7.1.1), DS214 (DSM 7.1.1, club nautique).

## Limites connues

- L'API interne de DSM n'est pas documentée officiellement par Synology ; certaines réponses peuvent varier selon la version. Les sections non lues sont signalées dans `meta.errors`.
- La permissions détaillée par utilisateur×dossier n'est encore qu'amorcée (v0.2).
