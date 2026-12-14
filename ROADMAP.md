# Feuille de route RelaxNAS

Objectif : configurer DSM facilement, depuis des fenêtres à cases à cocher et
des formulaires, sans passer par l'interface web du NAS.

## Bancs de test

| NAS | DSM | Rôle |
|---|---|---|
| DS411 | 6.2.4 | Test DSM 6 (vide, réservé aux essais) |
| DS415+ | 7.x | Test DSM 7 (vide, réservé aux essais) |
| DS214 ou DS213 (modèle à confirmer) | à confirmer | Test complémentaire (le DS213 s'arrête à DSM 6.2) |
| DS416play | 7.x | **En service** : validation finale seulement, si nécessaire |

Règle : toute écriture est d'abord validée sur le DS411 **et** le DS415+, avec un
dossier et un compte de test dédiés.

## Fait

- [x] v0.1 : inventaire en lecture seule (CLI, instantané JSON)
- [x] v0.2 : interface graphique, droits utilisateurs et groupes, plan dry-run
- [x] Compatibilité DSM 6 (testée sur DS411) et DSM 7
- [x] Tests automatiques sous Windows, Debian 12 et Ubuntu ; branche `main` protégée

## v0.3 : écrire en sécurité (droits des dossiers)

- [ ] Capturer les vraies requêtes de DSM (outils développeur du navigateur) lors d'un changement de droit, sur DSM 6 et DSM 7
- [ ] Mode écriture explicite ; la lecture seule reste le mode par défaut
- [ ] Liste blanche d'actions d'écriture précises (pas de méthode générique)
- [ ] Déroulé imposé : instantané avant → plan → confirmation → application une à une (arrêt à la première erreur) → relecture de vérification
- [ ] Journal de chaque application
- [ ] Retour arrière à partir de l'instantané
- [ ] Bouton « Appliquer » dans l'interface graphique
- [ ] Validation sur DS411 et DS415+

## v0.4 : comptes et groupes

- [ ] Formulaire utilisateur : nom, description, e-mail, mot de passe, groupes, activé / désactivé
- [ ] Création, modification, désactivation (pas de suppression dans un premier temps)
- [ ] Groupes et membres
- [ ] Mot de passe jamais enregistré ; respect des règles de mot de passe du NAS
- [ ] Connexion 2FA dans l'interface graphique

## v0.5 : services et sécurité

- [ ] Interrupteurs SMB, AFP, NFS, FTP, SSH
- [ ] Auto-block
- [ ] Désactivation des comptes admin et guest
- [ ] Lecture de Rsync et des dossiers personnels sur DSM 6

## v0.6 : profils

- [ ] Enregistrer une configuration type dans un fichier (sans mot de passe)
- [ ] Appliquer un profil à un ou plusieurs NAS, avec plan et confirmation pour chacun
- [ ] Comparer deux NAS
