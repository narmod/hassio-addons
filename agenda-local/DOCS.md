# Agenda autour de chez moi

Rassemble les manifestations, fêtes, marchés, concerts et expositions autour de
la maison à partir de **sources ouvertes uniquement**, et les met à disposition
de Home Assistant.

## Sources

| Source | Contenu | Licence | Compte |
|---|---|---|---|
| [DATAtourisme](https://www.datatourisme.fr) | Tous les événements saisis par les offices de tourisme (réseau Apidae en Auvergne-Rhône-Alpes) | Licence Ouverte 2.0 | Clé API gratuite |
| [Mobilizon](https://mobilizon.org) | Événements publiés par les associations sur le Fediverse | logiciel AGPL, contenus publics | Aucun |
| [Festivals en France](https://www.data.gouv.fr/datasets/liste-des-festivals-en-france/) (ministère de la Culture) | Festivals du secteur, avec leur période (avant-saison, été, après-saison) : affichés sous la liste, sans date précise | Licence Ouverte 2.0 | Aucun |
| [JamBase](https://data.jambase.com) (option) | Concerts et festivals, artistes, liens billetterie | service commercial, offre Developer gratuite (usage personnel, 1 000 requêtes/mois ; l'app s'arrête à 800) | Clé API gratuite |
| Fiches d'artistes | Photo et extraits (Deezer), biographie (Wikipédia, CC BY-SA) | selon le service | Aucun |
| Musées départementaux de l'Isère (option) | Expositions et animations des 11 musées | Licence Ouverte 2.0 | Aucun |
| Agendas `.ics` (option) | Tout agenda public au format iCalendar | selon l'agenda | Aucun |

## Réglages

Le plus simple : bouton **⚙️ Réglages** dans le panneau « Sorties ». On y choisit
le lieu de recherche (la maison ou n'importe quelle commune, recherche par nom ou
code postal via [geo.api.gouv.fr](https://geo.api.gouv.fr)), le rayon, la période,
les catégories qui intéressent, des mots à exclure, les sources, des agendas
`.ics` en plus, et les sorties masquées. Ces réglages sont enregistrés dans l'app
et priment sur ceux de l'onglet *Configuration*. Les catégories exclues, les mots
exclus et les sorties masquées valent partout : panneau, calendrier, capteur et
carte de Home Assistant.

Onglet *Configuration* de l'app :

- `datatourisme_api_key` : clé créée sur datatourisme.fr (*Utiliser les données*).
- `jambase_api_key` : clé créée sur data.jambase.com (*API keys*, commence par `jbd_`).
- `ticketmaster_api_key` : clé Ticketmaster Discovery (comptes de sociétés seulement).
- `latitude` / `longitude` : facultatifs ; par défaut, la position de la maison
  définie dans Home Assistant.
- `rayon_km` : rayon de recherche (25 km par défaut).
- `marches_hebdomadaires` : ajoute les marchés ordinaires de chaque semaine
  (désactivé par défaut : autour de Vienne, ils représentent la grande majorité
  des fiches DATAtourisme et noient les vraies sorties).
- `jours` : nombre de jours à venir (60 par défaut).
- `mobilizon`, `mobilizon_instance` : recherche Mobilizon (globale, via l'instance indiquée).
- `musees_isere` : ajoute les agendas des musées départementaux de l'Isère.
- `ics_urls` : liste d'adresses d'agendas `.ics` publics à ajouter (pas de filtre de distance).
- `festivals` : liste des festivals du ministère de la Culture.
- `heure_mise_a_jour` : heure de la mise à jour quotidienne (4 h par défaut).
- `carte_ha`, `carte_ha_jours` : publie les sorties des N prochains jours
  (14 par défaut, 80 au plus) sur les cartes de Home Assistant.

## Ce que l'app fournit

- **Panneau « Sorties »** dans la barre latérale : vues Mois, Liste et Carte
  (OpenStreetMap), filtres par catégorie, « Ce week-end », « Gratuit » et
  « Mes favoris », recherche, et une fiche détaillée pour chaque sortie
  (horaires, lieu et carte, tarifs, contact, site, « Ajouter à mon agenda »,
  favori, « Ne plus afficher »).
- **Favoris** partagés par toute la maison, avec leur propre calendrier
  `http://4d5ff05d-agenda-local:8765/favoris.ics` (à brancher aussi dans
  Remote Calendar pour être prévenu avant une sortie choisie).
- **Concerts** : agenda séparé `http://4d5ff05d-agenda-local:8765/concerts.ics`.
  Par défaut, seuls les concerts mis en favori vont dans Home Assistant, pour ne
  pas noyer le calendrier et les annonces sous les soirées des salles de Lyon.
- **Carte de Home Assistant** : entités `geo_location.sortie_…` (source
  `agenda_local`). Carte du tableau de bord :

  ```yaml
  type: map
  geo_location_sources:
    - agenda_local
  hours_to_show: 0
  ```
- **Calendrier** `http://4d5ff05d-agenda-local:8765/agenda.ics` à brancher dans
  l'intégration **Remote Calendar** (Paramètres › Appareils et services).
  (`4d5ff05d` est le préfixe de ce dépôt dans Home Assistant ; le nom d'hôte
  exact est affiché dans l'onglet *Infos* de l'app).
- **Capteur** `sensor.agenda_autour_de_chez_moi` : nombre de sorties dans les
  7 jours, attributs `evenements` (14 prochains jours, 40 au plus), `favoris`,
  `lieu` et `rayon_km`.

## Limites

- Les répétitions (`RRULE`) des agendas `.ics` ne sont pas développées.
- Une source en panne n'empêche pas les autres de s'afficher ; l'erreur apparaît
  en haut du panneau et dans l'attribut `erreurs` du capteur.
