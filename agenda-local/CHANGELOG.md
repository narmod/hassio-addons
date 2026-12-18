# Changelog

## 0.1.2

- Calendrier .ics : retours chariot et caractères de contrôle des descriptions
  nettoyés (l'intégration Remote Calendar refusait le flux).

## 0.1.1

- Lit le jeton Supervisor aussi depuis l'environnement s6 : position de la maison
  et capteur Home Assistant fonctionnent sans saisir latitude/longitude.

## 0.1.0

- Première version : DATAtourisme, Mobilizon, musées de l'Isère, agendas .ics ;
  calendrier agenda.ics, panneau « Sorties », capteur Home Assistant.
- Rendez-vous hebdomadaires DATAtourisme développés jour par jour ; marchés
  hebdomadaires masqués par défaut (option `marches_hebdomadaires`) ; rayon 25 km.
- Interface calendrier (mois, liste, mobile), filtres par catégorie, recherche,
  fiche détaillée cliquable (horaires, lieu, carte, tarifs, téléphone, site,
  « Ajouter à mon agenda »), catégories déduites du titre.
