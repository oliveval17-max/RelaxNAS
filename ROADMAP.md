# Feuille de route RelaxNAS

Objectif : configurer DSM facilement, depuis des fenêtres à cases à cocher et
des formulaires, sans passer par l'interface web du NAS.

**Pour reprendre le projet : [docs/REPRISE.md](docs/REPRISE.md)** (état, essais à faire, décisions, ordre des étapes).

## Point d'étape — 28/12/2026 (version 0.4.0a1 publiée, 0.4.0a2 codée)

**Où on en est.** La lecture est complète (bilan de sécurité, rapport PDF, accès réel).
RelaxNAS sait **modifier les droits des dossiers** (v0.3) et **créer et modifier des comptes,
des groupes et des dossiers partagés** (v0.4), avec les mêmes garde-fous : plan, mode écriture,
confirmation, relecture avant et après, journal, retour arrière.

- Onglets dans l'ordre d'un débutant : Comptes → Dossiers → Droits des dossiers → Bilan de sécurité.
- Validé sur DSM 6 (DS411, Windows 11) les 23 et 24/12/2026 et sur DSM 7 (DS415+, Linux Mint) les 23 et 25/12/2026.
- Suppressions sans risque : requêtes relevées sur les deux DSM ; reste à les proposer dans l'interface.
- Windows, Debian 12 et Ubuntu : vérifiés à chaque modification (CI).

**À savoir sur le DS415+** : l'assistant « Configurer le routeur » a mémorisé la Freebox le 19/12 (aucune règle créée). Le bilan affiche donc « Une box est configurée dans DSM ». Sans danger.

**Prochaines étapes, dans l'ordre**
1. Version 0.4.0a2, corrections seulement (voir `docs/plan-correctif-revue-mistral.md`) : tout est codé, à publier après les essais sur le DS411 et le DS415+.
2. Avant l'appel à testeurs : dossier fixe pour les copies et les journaux, connexion 2FA dans l'interface, puis installation en double-clic (Windows, puis Linux).
3. Suppressions sans risque dans l'interface (option B), puis le reste de la v0.4 (changement de mot de passe, quotas, droits sur les applications).
4. Plus tard en v0.3 : regrouper de nouveau par le groupe quand tout le monde est coché ; sauvegarde .dss automatique.

**Règles apprises en route (à respecter par toute personne ou IA qui contribue)**
- Ne jamais deviner un champ DSM : lire ce que le NAS renvoie vraiment, puis vérifier dans l'interface DSM. Exemples piégeux : `smb_min_protocol` 1 = SMB2 ; `enable_ntp` vaut « ntp » ; l'IPv6 n'est pas dans la liste des interfaces sur DSM 7.
- Un réglage non lu donne « non vérifié », jamais « conforme ».
- Les chemins de menus diffèrent entre DSM 6 et DSM 7 : un chemin par version.
- RelaxNAS ne lance jamais l'assistant « Configurer le routeur » de DSM.
- Tests d'écriture : DS411 et DS415+ (vides), puis DS214 du CNN, et seulement ensuite, si nécessaire, le DS416play en service.
- Aucune donnée réelle (comptes, adresses, noms de dossiers) dans le code, les tests ou les pull requests.
- Toute modification passe par une pull request avec les 4 tests au vert (`main` est protégée).

## Principe directeur : la simplicité avant tout

RelaxNAS s'adresse d'abord aux **débutants**. Chaque fonction doit rester
extrêmement simple à utiliser ; si une option complique l'écran, elle attend.

- **Langage clair** : pas de jargon DSM à l'écran (« Lecture / Écriture », pas « RW / ACL ») ; les termes techniques inévitables sont expliqués.
- **Infobulles** : chaque case, interrupteur et champ a une infobulle qui dit ce qu'il fait et quand le cocher.
- **Réglages sûrs par défaut** : ce qui est pré-coché est toujours la recommandation.
- **Une chose à la fois** : assistants pas à pas plutôt que grands formulaires.
- **Options avancées masquées** : rangées derrière un bouton « Avancé », jamais visibles par défaut.
- **Risques expliqués** : avant toute action sensible, une phrase simple dit ce qui peut arriver.
- **Erreurs compréhensibles** : chaque message d'erreur dit quoi faire, pas seulement ce qui ne va pas.
- **Test débutant** : chaque nouvel écran est essayé par quelqu'un qui ne connaît pas DSM avant d'être validé.

## Bancs de test

| NAS | DSM | Rôle |
|---|---|---|
| DS411 | 6.2.4 | Test DSM 6 (vide, réservé aux essais) |
| DS415+ | 7.1.1 Update 10 | Test DSM 7 (vide, réservé aux essais) |
| DS214 (CNN) | 7.1.1 | En cours de configuration : dernier banc de test avant le DS416play |
| DS416play | 7.2.1 | **En service** : validation finale seulement, si nécessaire |

Règle : toute écriture est d'abord validée sur le DS411 **et** le DS415+, avec un
dossier et un compte de test dédiés, puis sur le DS214 du CNN, et seulement ensuite,
si nécessaire, sur le DS416play.

## Fait

- [x] v0.1 : inventaire en lecture seule (CLI, instantané JSON)
- [x] v0.2 : interface graphique, droits utilisateurs et groupes, plan dry-run
- [x] Compatibilité DSM 6 (testée sur DS411) et DSM 7
- [x] Tests automatiques sous Windows, Debian 12 et Ubuntu ; branche `main` protégée
- [x] Bilan de sécurité en lecture seule (validé sur DSM 6 et DSM 7), onglet Sécurité, infobulles
- [x] Fonctionnement vérifié sur Windows 11 et Linux Mint (en plus de la CI Debian / Ubuntu / Windows)

## Simplicité (en continu, à chaque version)

- [x] Résumés accordés et rassurants (« Aucun point risqué · 2 points à améliorer »)
- [x] Infobulles sur l'interface actuelle (connexion, droits, plan)
- [x] Remplacer les termes techniques restants par des mots simples (première passe : « dry-run », « instantané », « (s) », options de connexion)
- [x] Page d'aide intégrée : « Comment ça marche ? » en quelques étapes illustrées
- [x] Infobulle 2FA : comment l'activer sans se bloquer
- [x] Aide affichée au démarrage (case « Ne plus afficher cette fenêtre au démarrage »), avec l'encart « Avant RelaxNAS : l'installation, dans DSM »
- [x] Clic droit dans les champs ; sélecteur « Personnes | Groupes » ; bandeau de la vue active dans « Droits des dossiers »
- [ ] À décider : page d'aide « Accéder à ton NAS de l'extérieur » (port ouvert, QuickConnect, VPN)

## v0.2 : assistant de connexion (terminé)

Validé sur le DS415+ (DSM 7.1.1) le 19/12/2026 depuis Linux Mint : port trouvé seul, arrêt sur certificat avant le mot de passe, arrêt après deux mots de passe refusés, interface graphique en « auto ».

- [x] Détection du port (5001 / 5000 / personnalisé)
- [x] Détection de l'état du NAS (configuré, ou réinitialisé d'après l'erreur 409 « mot de passe à changer »)
- [x] Deux tentatives de connexion au maximum, pour ne pas déclencher l'auto-block

## Bilan de sécurité (lecture seule)

Aucune écriture, seulement de la lecture et des recommandations.

- **DSM 6 : validé** sur le DS411 (DSM 6.2.4) le 14/12/2026 : 22 points sur 22 lus, résultats conformes à l'interface DSM, changement de réglage bien détecté (blocage automatique).
- **DSM 7 : validé** sur le DS415+ (DSM 7.1.1) le 19/12/2026, depuis Linux Mint : 22 points sur 22 lus ; SMB, blocage automatique, DoS et pare-feu vérifiés dans l'interface DSM.

- [x] Validation sur DS415+ (DSM 7)
- [x] Compléments validés sur le DS415+ (DSM 7.1.1) le 19/12/2026 : 26 points sur 26 lus ; droit de changer son mot de passe et date du certificat vérifiés dans DSM
- [x] Chemins vérifiés : blocage automatique (DSM 6 et 7), protection DoS, pare-feu, SMB (DSM 7), certificat, droit de changer son mot de passe (DSM 7)
- [x] Chemins de menus DSM 7 vérifiés un par un sur le DS415+ (19/12/2026) ; le bilan affiche le chemin propre à la version de DSM
- [x] Chemins de menus DSM 6 vérifiés un par un sur le DS411 (21/12/2026)
- [x] Protection du compte, SNMP, adresse IPv6 publique (validés sur DS415+ : 29 points sur 29)
- [x] Les 7 points ajoutés le 19/12 : lus sur DSM 6 (DS411, 21/12/2026)
- [x] Règles de mots de passe détaillées : caractères spéciaux, exclusion du nom et de la description, historique, et ce qui n'est pas exigé
- [x] Signaler une mise à jour de DSM disponible : SYNO.Core.Upgrade.Server « check » (relevé sur le DS411 le 22/12/2026 : {"update": {"available": false}})
- [x] Faux « conforme » corrigé (22/12/2026) : « Mises à jour automatiques » se fie seulement à autoupdate_type ; sur le DS411, DSM affiche « M'avertir et me laisser décider » (notify) alors que l'ancienne lecture indiquait « Activées »
- [x] Mises à jour sur DSM 7 : autoupdate_type « hotfix-security » = « Installer automatiquement les mises à jour importantes (recommandé) », vérifié dans DSM sur le DS415+
- [x] Lire « Exclure un mot de passe faible » : exclude_common_password, présent seulement après enregistrement de la page dans DSM (trouvé sur le DS415+ le 22/12/2026 en cochant la case) ; absent = rien affiché
- [x] Historique des mots de passe : exclude_history fait foi (history_num garde un nombre même case décochée)
- [x] Marquer un point comme « vérifié par moi » (ex. pare-feu IPv6 de la box) : bouton « Je l'ai vérifié » sur les points à améliorer ou non vérifiés, gardé sur l'ordinateur pour ce NAS, annulé si la situation change ; jamais pour un point risqué
- [x] `--diagnostic` (lecture seule) lancé sur le DS411 et le DS415+ (22/12/2026) : réponses brutes pour la mise à jour de DSM, « Exclure un mot de passe faible » et Rsync

- [x] Rapport par point : conforme / à améliorer / risqué, avec l'explication et le réglage recommandé
- [x] Comptes : admin et guest désactivés, nombre d'administrateurs ; état de la 2FA affiché à titre d'information (jamais classé « risqué » : la 2FA reste un choix)
- [x] Mots de passe : règles de complexité
- [x] Mots de passe : expiration
- [x] Droit des utilisateurs à changer leur mot de passe (lu compte par compte)
- [x] Accès : HTTPS imposé (redirection HTTP), ports par défaut
- [x] Accès : certificat (validité, expiration)
- [x] Protection : auto-block, pare-feu, protection DoS
- [x] Services exposés : SSH, Telnet, FTP non chiffré, SMB1, QuickConnect
- [x] Services exposés : UPnP (ouverture automatique de ports sur la box)
- [x] Mises à jour : version de DSM, mises à jour automatiques
- [x] État des disques : santé SMART, état des volumes et du RAID, espace libre
- [x] Réseau et identité (lecture) : nom du NAS, IP fixe ou DHCP, groupe de travail Windows, heure et NTP
- [x] Onglet « Sécurité » dans l'interface graphique
- [x] Rapport imprimable (PDF) de la configuration et du bilan, par NAS (essayé sur le DS411 : jugé simple et clair)

## v0.3 : écrire en sécurité (droits des dossiers)

- [x] Capturer les vraies requêtes de DSM lors d'un changement de droit : **DSM 6 relevé** sur le DS411 le 21/12/2026 (voir `docs/requetes-dsm.md`)
- [x] DSM 7 (DS415+, 7.1.1) : essai `--essai-ecriture` réussi le 21/12/2026, 4 droits sur 4 relus, droit de départ remis
- [x] DSM 6 (DS411, 6.2.4 Update 9, Windows 11) : essai `--essai-ecriture` réussi le 22/12/2026, 4 droits sur 4 relus, droit de départ remis
- [x] Retirer un droit : trois valeurs à false, vérifié par l'essai sur DSM 7
- [x] Un `SYNO.Core.Share.Permission` `set` seul suffit, sans le `SYNO.Core.Share` `set` chiffré de l'interface (vérifié sur DSM 7)
- [x] Lecture : « Pas d'accès » (refus) et « Personnalisé » distingués de l'absence de droit ; cases verrouillées dans l'interface
- Décision : « Personnalisé » (droits fins) n'est jamais modifié par RelaxNAS, seulement affiché
- [x] Mode écriture explicite (interrupteur dans l'interface) ; la lecture seule reste le mode par défaut
- [x] Liste blanche : seul le droit simple d'un compte ou d'un groupe sur un dossier autorisé (d'abord `RelaxTest` seul, puis chaque dossier autorisé un par un), refusé avant envoi sinon
- [x] Rappel de la sauvegarde de configuration DSM avant d'appliquer, case à cocher obligatoire
- [ ] Sauvegarde .dss automatique : requêtes à relever (plus tard, si souhaité)
- [x] Déroulé imposé : instantané avant → plan → confirmation (mot de passe redemandé) → application une à une (arrêt au premier écart) → relecture après chaque changement
- [x] Journal de chaque application (`relaxnas_journal_*.json`)
- [x] Retour arrière : bouton « Revenir en arrière », mêmes sécurités
- [x] Bouton « Appliquer » dans l'interface graphique (d'abord limité à `RelaxTest`)
- [x] Interface d'application essayée sur le DS415+ (Linux Mint, 21/12/2026) : 2 changements appliqués et relus (compte et groupe), confirmés dans DSM, puis retour arrière confirmé
- [x] Interface d'application essayée sur le DS411 (Windows 11, 22/12/2026) : une modification et un retrait (groupe users → aucun), confirmés dans DSM, puis retour arrière confirmé
- [x] Accès réel d'un compte (droit direct + droits de ses groupes, « Pas d'accès » prioritaire), affiché sous chaque dossier et recalculé avant application ; en orange quand il vient d'un groupe (piège classique relevé par l'utilisateur, 22/12/2026)
- [x] Deux portes d'entrée : « Par personne » / « Par dossier » ; groupes rangés sous les personnes ; noms cliquables pour passer d'une vue à l'autre (22/12/2026)
- [x] Vue par dossier, choix A validé par l'utilisateur : « seules les personnes cochées ont accès ». Retirer quelqu'un qui avait accès par un groupe : le groupe ne donne plus rien sur ce dossier, les autres membres reçoivent un droit personnel égal. Jamais de « Pas d'accès » posé par RelaxNAS. Administrateurs verrouillés
- [x] Application dans l'ordre : ajouts d'abord, retraits ensuite (personne ne perd l'accès entre deux étapes)
- [x] Vue par dossier essayée sur le DS411 (Windows 11, 22/12/2026) : une personne retirée de RelaxTest ; 4 droits personnels ajoutés puis groupe users retiré ; colonne « Aperçu » de DSM identique à l'accès réel affiché ; retour arrière confirmé dans DSM
- [x] Accès réel : vérifié face à la colonne « Aperçu » de DSM (DS411)
- [ ] Regrouper de nouveau par le groupe quand tout le monde est coché (plus tard)
- [x] Ouvrir l'écriture dossier par dossier : interrupteur « Autoriser RelaxNAS à modifier ce dossier » (vue Par dossier, mode écriture), confirmation, pour la séance seulement ; refus avant envoi pour tout dossier non autorisé
- [x] Essai sur un vrai dossier du DS411 (23/12/2026) : appliqué, relu, vérifié dans DSM, annulé ; publication de la 0.3.0a1
- [x] Validation sur DS411 (DSM 6) et DS415+ (DSM 7), sous Windows 11 et Linux Mint (sur `RelaxTest`, puis sur un vrai dossier du DS411)

## v0.4 : comptes, groupes et dossiers

- [x] Essai `--essai-comptes` sur le DS411 (DSM 6.2.4, 23/12/2026) : 7 étapes sur 7 ; mot de passe trop simple refusé (codes 3121 / 3103), message clair
- [x] Même essai sur le DS415+ (DSM 7.1.1, 23/12/2026) : 7 étapes sur 7, mêmes requêtes
- [x] Onglet « Comptes » : fiche de chaque utilisateur (description, e-mail, activé / désactivé, groupes) et formulaire « Nouvel utilisateur » (mot de passe masqué avec « Afficher » et « Générer », tapé deux fois) ; plan, confirmation, relecture, journal, retour arrière
- [x] Onglet « Comptes » essayé sur le DS415+ (DSM 7.1.1, 23/12/2026) : nouveau compte avec « Générer », ajout à un groupe, vérifié dans DSM, retour arrière (sortie du groupe, compte désactivé)
- [x] Groupe système http masqué (comptes et droits) ; le bilan signale une personne qui en ferait partie
- [x] Onglet « Comptes » essayé sur le DS411 (DSM 6.2.4, 24/12/2026) : nouveau compte, description modifiée, retour arrière ; test « piège » réussi (droit changé dans DSM avant d'appliquer : arrêt, rien écrasé)
- [x] Clic droit dans les champs et les zones de texte : Couper, Copier, Coller, Tout sélectionner (pas de copie d'un mot de passe masqué)
- [ ] Case à cocher « L'utilisateur peut changer son mot de passe »
- [ ] Case à cocher « 2FA », optionnelle et décochée par défaut (administrateurs comme utilisateurs)
- [ ] En cochant « 2FA » : afficher les conseils pour ne pas se bloquer (compte administrateur de secours, mot de passe sur papier, adresse mail de secours) et proposer de créer le compte de secours s'il n'y a qu'un seul administrateur
- [x] Création, modification, désactivation (pas de suppression : le retour arrière désactive un compte créé). Garde-fous : groupe administrators réglé dans DSM, jamais de désactivation d'un administrateur ni du compte utilisé par RelaxNAS
- [x] Membres des groupes (cases à cocher dans la fiche)
- [x] Création et modification des groupes (onglet Comptes : « + Nouveau groupe », description, membres) ; administrators, users et http restent gérés par DSM ; un groupe créé n'est jamais supprimé
- [x] Groupes essayés sur le DS411 (DSM 6.2.4, 24/12/2026) : création, ajout et retrait d'un membre, vérifiés dans DSM. DSM 6 ne donne pas la description des groupes : affichée « non lue », à modifier dans DSM
- [x] Description des groupes sur le DS415+ (DSM 7.1.1, 25/12/2026) : lue, puis modifiée (`SYNO.Core.Group` `set` : nom, description), vérifiée dans DSM
- [ ] Quotas par utilisateur et par groupe
- [ ] Droits sur les applications (File Station, Photos, Drive…) par utilisateur et par groupe
- [ ] Limite de vitesse par utilisateur et par groupe
- [x] Onglets dans l'ordre d'un débutant : Comptes → Dossiers → Droits des dossiers → Bilan de sécurité
- [ ] Volume : RelaxNAS vérifie qu'il en existe un ; sinon, guide pas à pas pour le créer dans DSM (chemin exact, SHR et Btrfs conseillés). RelaxNAS ne crée jamais de groupe de stockage ni de volume (cela efface les disques). L'installation de DSM et le premier compte administrateur restent à l'assistant de Synology
- [x] Essai `--essai-dossiers` sur le DS411 (DSM 6.2.4, 24/12/2026) : 4 étapes sur 4 ; un dossier créé n'est accessible qu'aux administrateurs
- [x] Même essai sur le DS415+ (DSM 7.1.1, 25/12/2026) : 4 étapes sur 4
- [x] Onglet « Dossiers » : « + Nouveau dossier » (nom, description, volume, corbeille, masqué), réglages des dossiers existants ; jamais de suppression, de renommage ni de chiffrement
- [x] Onglet « Dossiers » essayé sur le DS411 (DSM 6.2.4, 24/12/2026) : dossier créé, puis lecture donnée dans « Droits des dossiers », vérifiés dans DSM, retour arrière
- [x] Onglet « Dossiers » essayé sur le DS415+ (DSM 7.1.1, 25/12/2026) : dossier créé, puis droits donnés, vérifiés dans DSM
- [ ] Quotas par dossier partagé
- [x] Mot de passe jamais enregistré (ni journal, ni copie) ; règles de mot de passe du NAS respectées (refus clair : « Mot de passe refusé : il ne respecte pas les règles… »)
- [ ] Essai réel de la 2FA sur le DS411 (DSM 6, vide), à faire avant la connexion 2FA dans l'interface graphique :
  - [ ] Avant : connexion vérifiée avec les deux comptes administrateurs, heure du NAS juste, application d'authentification installée sur le téléphone
  - [ ] Activer la 2FA sur un seul des deux comptes ; l'autre reste le compte de secours
  - [ ] Se connecter avec RelaxNAS en ligne de commande avec le code à 6 chiffres
  - [ ] Vérifier que l'interface graphique affiche un message clair avec ce compte
  - [ ] Désactiver la 2FA depuis le compte de secours, pour confirmer le conseil donné dans l'infobulle
- [ ] Connexion 2FA dans l'interface graphique, avant l'appel à testeurs (décision du 28/12/2026)

### Suppression sans risque (décision du 24/12/2026 : option B)

RelaxNAS ne supprime que ce qui ne fait perdre aucune donnée ; tout le reste se supprime dans DSM.
- [ ] **Dossier partagé vide** : vérifié vide sur le NAS juste avant (aucun fichier, corbeille vide et aucun instantané ; seuls les fichiers techniques de DSM sont ignorés), confirmation en tapant le nom du dossier ; un dossier qui contient le moindre fichier, même dans sa corbeille, ou dont le contenu est illisible, reste à supprimer dans DSM. RelaxNAS ne vide jamais la corbeille. Requêtes relevées par `--essai-suppression` (voir docs/requetes-dsm.md) ; reste à le faire dans l'interface
- [ ] **Compte jamais utilisé** : jamais connecté et sans aucun fichier (dossier personnel vide ou absent), confirmation en tapant le nom ; jamais un administrateur ni le compte utilisé par RelaxNAS
- [ ] **Groupe vide** : sans membre et sans droit sur aucun dossier ; jamais administrators, users ni http
- [ ] Ces suppressions n'ont pas de retour arrière : l'écran le dit avant la confirmation
- [x] Essai `--essai-suppression` sur le DS411 (DSM 6.2.4, 24/12/2026) : 7 étapes sur 7 (dossier vérifié vide puis supprimé, compte, groupe vide)
- [x] Refus d'un dossier qui contient un fichier, vérifié sur le DS411 (24/12/2026) : dossier gardé, « [PROTÉGÉ] »
- [x] Même essai sur le DS415+ (DSM 7.1.1, 25/12/2026) : 7 étapes sur 7

### Revue de Mistral (23/12/2026) : durcissement

- [x] Batterie de tests « pièges » dédiée au garde-fou du client (tests/test_dsm_client.py)
- [x] Relecture juste avant chaque envoi (droits, comptes, groupes, dossiers) : si DSM a changé entre-temps, arrêt au lieu d'écraser ; vaut aussi pour le retour arrière. Test « piège » réussi sur le DS411 (24/12/2026)
- [x] Essai des comptes : plus de forme qui créerait un compte actif, même un instant
- [x] Plan des droits : résumé « le groupe X ne donne plus accès ; droit personnel pour … »
- [x] Code DSM affiché avec les refus de connexion ; avertissement si --gui est combiné à d'autres options ; RelaxNAS se présente au NAS avec son vrai numéro de version
- [ ] Identifiant de session hors de l'adresse des lectures (en-tête ou cookie), si DSM l'accepte
- [ ] Jeton anti-falsification de DSM (SynoToken) : à ajouter si un DSM plus récent refuse une écriture (à surveiller sur le DS416play)

### Version 0.4.0a2 : corrections (plan du 27/12/2026, complété le 28/12/2026)

Aucune nouvelle fonction. Détail et preuves : `docs/plan-correctif-revue-mistral.md`.
- [x] R1, A, C : statut « incertain », journal toujours écrit, retour arrière qui ne se bloque plus après un écart
- [x] R4, B : une réponse vide ou inattendue est « illisible », jamais « aucun droit »
- [x] R2 : droits des groupes `administrators` et `http` verrouillés
- [x] R3, D : corbeille non vide, instantanés ou contenu illisible = dossier gardé
- [x] R5 : le plan et la confirmation nomment les comptes qui perdent un accès
- [ ] Essais sur le DS411, puis le DS415+, avant la publication

## Diffusion : avant l'appel à testeurs

Retours du groupe Facebook des utilisateurs francophones de DSM (24-25/12/2026) : besoin
confirmé (« on oublie toujours un truc », « valider chaque étape avec les explications »),
des volontaires pour tester, une demande de modèle d'installation (prévu en v0.6, profils).

- [ ] Dossier fixe et visible pour les copies et les journaux (avant l'installation en double-clic)
- [ ] Connexion 2FA dans l'interface graphique (sans terminal, un compte avec 2FA ne peut pas se connecter)
- [ ] Installation en double-clic, sans terminal : programme pour Windows (.exe), puis Linux
- [x] Licence : GPLv3, gratuite et libre (fichier `LICENSE`, confirmée le 28/12/2026)
- [ ] README à jour : il parle encore de « lecture seule » et ne nomme pas la licence
- [ ] Page « Comment tester » dans le README : NAS de test ou ancien NAS seulement, jamais le NAS de production
- [ ] Test débutant : un premier testeur qui ne connaît pas DSM, sans explication, avec une mission concrète (créer deux personnes, un groupe, un dossier, des droits, puis le bilan)
- [ ] Appel à testeurs volontaires, avec le retour de chacun

## v0.5 : services et sécurité

- [ ] Interrupteurs SMB (version minimale), AFP, NFS, FTP / FTPS, SFTP, SSH, Telnet, SNMP
- [ ] Désactivation des comptes admin et guest
- [ ] Auto-block et protection DoS
- [ ] Pare-feu : règles simples (réseau local seulement, pays autorisés), toujours dans l'ordre sûr : d'abord la règle qui autorise le réseau local, ensuite « refuser l'accès si aucune règle ne correspond ». Vérifier que la connexion de RelaxNAS reste autorisée avant d'appliquer, pour ne jamais couper l'accès au NAS
- [ ] HTTPS imposé, changement des ports par défaut
- [ ] Règles de mots de passe : formulaire reprenant toutes les options de DSM (longueur minimale, majuscules/minuscules, chiffres, caractères spéciaux, exclure le nom et la description, exclure les mots de passe faibles, historique, réinitialisation par e-mail, changement obligatoire après réinitialisation). Infobulle : ces règles s'appliquent à tous les comptes, administrateurs compris (limite de DSM)
- [ ] Expiration des mots de passe : durée maximale et minimale, rappel avant expiration, changement après expiration, notifications par e-mail
- [ ] Protection du compte
- [ ] Ne jamais lancer l'assistant « Configurer le routeur » de DSM (il peut ouvrir des ports sur la box) : lecture et explication seulement
- [ ] 2FA : reste optionnelle, jamais imposée par RelaxNAS ni par les profils
- [ ] QuickConnect et UPnP désactivés si non utilisés
- [ ] Mises à jour automatiques de DSM et notifications
- [ ] Réseau et identité : nom du NAS, groupe de travail Windows, heure et NTP
- [ ] Adresse IP fixe : avec avertissement et confirmation renforcée (risque de perdre la connexion au NAS)
- [ ] Bouton « Appliquer les recommandations du bilan » (avec plan et confirmation)
- [x] Lecture des dossiers personnels sur DSM 7 (SYNO.Core.User.Home)
- [x] Lecture des dossiers personnels sur DSM 6 (vérifiée sur le DS411, 21/12/2026)
- [x] Lecture de Rsync sur DSM 6 : SYNO.Backup.Service.NetworkBackup (relevé sur le DS411 le 22/12/2026) ; nouveau point du bilan « Service rsync »

## v0.6 : profils

- [ ] Enregistrer une configuration type dans un fichier JSON ou YAML (sans mot de passe), y compris le droit de changer son mot de passe et le choix 2FA de chaque profil
- [ ] Appliquer un profil à un ou plusieurs NAS, avec plan et confirmation pour chacun
- [ ] Comparer deux NAS
- [ ] Modèle de profil « règles personnelles » : mots de passe de 16 caractères minimum, majuscules et minuscules, chiffres, caractères spéciaux, sans le nom ni la description du compte
- [ ] Le bilan compare le NAS aux règles du profil choisi (et non à un seuil fixe)
