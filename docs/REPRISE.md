# Reprendre RelaxNAS : où on en est, quoi faire ensuite

Dernière mise à jour : 28/12/2026. **À lire en premier** pour reprendre le projet, puis à mettre à
jour à la fin de chaque séance.

- Vue d'ensemble : [ROADMAP.md](../ROADMAP.md)
- Détail des corrections et preuves : [plan-correctif-revue-mistral.md](plan-correctif-revue-mistral.md)
- Requêtes DSM connues et à relever : [requetes-dsm.md](requetes-dsm.md)

## En bref

- Dernière version publiée : **0.4.0a1**.
- Toutes les corrections de la **0.4.0a2** sont dans `main`, mais **pas encore essayées sur un vrai
  NAS**. Le numéro de version est encore 0.4.0a1.
- **Prochaine action : les essais sur le DS411, puis le DS415+**, possibles à partir du mercredi
  30/12/2026.

## À faire, dans l'ordre

### 1. Essais sur les NAS de test

Se mettre à jour d'abord, sur la branche `main` (pas sur celle de la PR #67) :

```bash
git checkout main && git pull
python -m relaxnas ADRESSE_DU_NAS --insecure --essai-suppression
```

Remplacer `python` par `py` sous Windows, ou par `.venv/bin/python` sous Debian et Linux Mint. Rien de
personnel dans `RelaxEssai` : le compte rendu contient les noms de ses fichiers.

Tout faire sur le DS411, puis sur le DS415+ :

| N° | Essai | Résultat attendu | DS411 | DS415+ |
|---|---|---|---|---|
| 1 | Créer `RelaxEssai` dans DSM avec sa corbeille, y mettre un sous-dossier **vide**, lancer `--essai-suppression` | « [PROTÉGÉ] », dossier gardé (tranche le point « critique » de Mistral) | [ ] | [ ] |
| 2 | Retirer le sous-dossier, mettre un fichier dans la **corbeille** de `RelaxEssai`, relancer | « [PROTÉGÉ] », « corbeille non vide » | [ ] | [ ] |
| 3 | Si le NAS propose les **instantanés** : vider la corbeille, en prendre un de `RelaxEssai`, relancer | « [PROTÉGÉ] », instantané signalé | [ ] | [ ] |
| 4 | Tout vider (corbeille et instantanés, dans DSM), relancer | dossier supprimé, 7 étapes sur 7 | [ ] | [ ] |
| 5 | Interface : changer un droit sur `RelaxTest`, vérifier dans DSM, revenir en arrière | « appliqué », puis droit d'avant remis | [ ] | [ ] |
| 6 | Interface : choisir le groupe `administrators` dans « Droits des dossiers » | cases verrouillées, « géré par DSM » | [ ] | [ ] |
| 7 | Interface : retirer le **dernier** membre d'un groupe de test | « appliqué » | [ ] | [ ] |
| 8 | Interface : décocher un groupe sur un dossier, « Voir les changements prévus », ne pas appliquer | les personnes qui perdent l'accès sont nommées | [ ] | [ ] |

Si le résultat est différent :
- **Essai 4, dossier gardé :** la règle est volontairement prudente, car les vraies réponses de DSM ne
  sont pas connues. Garder le fichier `relaxnas_essai_suppression_*.json` : sa rubrique `seen` contient
  ce que DSM a répondu, et la règle sera ajustée d'après elle.
- **Essai 7, « incertain » :** DSM répond autrement pour un groupe vide. Adapter `listed` dans
  `inventory.py`, d'après la réponse relevée.
- **Essais 1, 2 ou 3, dossier supprimé :** défaut grave, ne pas publier.

Ne pas envoyer les comptes rendus dans le dépôt : il est public.

### 2. Publier la 0.4.0a2

- [ ] Ajuster la règle de suppression si l'essai 4 le demande, puis refaire les essais 1 à 4
- [ ] Noter les réponses de DSM dans `requetes-dsm.md`, sans donnée réelle
- [ ] Passer `__version__` à `0.4.0a2` dans `relaxnas/__init__.py`, mettre la feuille de route à jour
- [ ] Étiquette `v0.4.0a2` et publication

### 3. Après la publication, avant l'appel à testeurs

1. [ ] Fusionner la [PR #67](https://github.com/oliveval17-max/RelaxNAS/pull/67) (dossier fixe `RelaxNAS-fichiers`), après avoir essayé « Ouvrir le dossier » sous
   Windows 11 et Linux Mint. Elle reste en brouillon d'ici là, pour respecter D1
2. [ ] Essai réel de la 2FA sur le DS411 (étapes dans la feuille de route, v0.4)
3. [ ] Connexion 2FA dans l'interface graphique
4. [ ] Installation en double-clic : Windows, puis Linux. Prévoir l'avertissement probable de Windows
   pour un programme non signé
5. [ ] README à jour (il parle encore de « lecture seule » et ne nomme pas la licence) et page
   « Comment tester »
6. [ ] Un premier testeur débutant, puis l'appel à testeurs

### 4. Ensuite

Suppressions sans risque dans l'interface, reste de la v0.4, puis v0.5 : voir la feuille de route.
Les suppressions n'iront pas dans la version des premiers testeurs, car elles sont irréversibles.

## Décisions en vigueur

| N° | Décision | Date |
|---|---|---|
| D1 | La 0.4.0a2 ne contient que des corrections, aucune nouvelle fonction | 27/12/2026 |
| D2 | Un dossier dont la corbeille n'est pas vide n'est pas vide : RelaxNAS ne le supprime pas | 27/12/2026 |
| D3 | RelaxNAS regarde seulement si la corbeille est vide ; il ne la vide jamais | 27/12/2026 |
| D4 | Même règle pour les instantanés | 28/12/2026 |
| D5 | Licence GPLv3 conservée | 28/12/2026 |
| D6 | Connexion 2FA dans l'interface avant l'appel à testeurs | 28/12/2026 |

**À valider avec la PR #67 :** l'emplacement et le nom du dossier (`RelaxNAS-fichiers`, dans le dossier
personnel et non dans « Documents », souvent synchronisé avec OneDrive).

## Journal

### 28/12/2026

Analyse du dépôt, quatre défauts supplémentaires trouvés (A à D), puis toutes les corrections codées.

| PR | Contenu | État |
|---|---|---|
| [#61](https://github.com/oliveval17-max/RelaxNAS/pull/61) | Plan correctif complété, feuille de route | fusionnée |
| [#62](https://github.com/oliveval17-max/RelaxNAS/pull/62) | R1, A, C : statut « incertain », retour arrière et journal fiables | fusionnée |
| [#63](https://github.com/oliveval17-max/RelaxNAS/pull/63) | R4, B : réponse illisible = « non lu », jamais « aucun droit » | fusionnée |
| [#64](https://github.com/oliveval17-max/RelaxNAS/pull/64) | R2 : droits d'`administrators` et de `http` jamais modifiés | fusionnée |
| [#65](https://github.com/oliveval17-max/RelaxNAS/pull/65) | R3, D : dossier vraiment vide (corbeille, instantanés) | fusionnée |
| [#66](https://github.com/oliveval17-max/RelaxNAS/pull/66) | R5 : le plan nomme les personnes qui perdent un accès | fusionnée |
| [#67](https://github.com/oliveval17-max/RelaxNAS/pull/67) | Dossier fixe pour les copies et les journaux | brouillon, après la 0.4.0a2 |

**Tests automatiques :** 335 au départ, 514 dans `main`, 519 avec la PR #67, tous réussis. Les 4
vérifications GitHub (Windows, Debian 12, Ubuntu en Python 3.11 et 3.12) sont au vert pour les PR
fusionnées.

**Essais sur un vrai NAS :** aucun ce jour.

**Plus large que le plan :**
- #63 : même règle pour les listes de comptes, de groupes, de membres et de dossiers ;
- #66 : toute personne dont l'accès baisse est nommée, pas seulement les comptes désactivés et les
  administrateurs.

**Règles à respecter dans la suite du code :**
- Après l'envoi d'une requête, une erreur ne prouve pas que rien n'a changé : passer par
  `send_and_check` (`envoi.py`).
- Une réponse illisible n'est jamais une liste vide : passer par `listed` ou `right_items`
  (`inventory.py`).
- Au moindre doute, ne rien supprimer.
