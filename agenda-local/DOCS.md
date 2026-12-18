# Agenda autour de chez moi

Rassemble les manifestations, fêtes, marchés, concerts et expositions autour de
la maison à partir de **sources ouvertes uniquement**, et les met à disposition
de Home Assistant.

## Sources

| Source | Contenu | Licence | Compte |
|---|---|---|---|
| [DATAtourisme](https://www.datatourisme.fr) | Tous les événements saisis par les offices de tourisme (réseau Apidae en Auvergne-Rhône-Alpes) | Licence Ouverte 2.0 | Clé API gratuite |
| [Mobilizon](https://mobilizon.org) | Événements publiés par les associations sur le Fediverse | logiciel AGPL, contenus publics | Aucun |
| Musées départementaux de l'Isère (option) | Expositions et animations des 11 musées | Licence Ouverte 2.0 | Aucun |
| Agendas `.ics` (option) | Tout agenda public au format iCalendar | selon l'agenda | Aucun |

## Réglages

- `datatourisme_api_key` : clé créée sur datatourisme.fr (*Utiliser les données*).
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
- `heure_mise_a_jour` : heure de la mise à jour quotidienne (4 h par défaut).

## Ce que l'app fournit

- **Panneau « Sorties »** dans la barre latérale : calendrier du mois ou liste,
  filtres par catégorie, recherche, et une fiche détaillée pour chaque sortie
  (horaires, lieu et carte, tarifs, contact, site, bouton « Ajouter à mon agenda »).
- **Calendrier** `http://4d5ff05d-agenda-local:8765/agenda.ics` à brancher dans
  l'intégration **Remote Calendar** (Paramètres › Appareils et services).
  (`4d5ff05d` est le préfixe de ce dépôt dans Home Assistant ; le nom d'hôte
  exact est affiché dans l'onglet *Infos* de l'app).
- **Capteur** `sensor.agenda_autour_de_chez_moi` : nombre de sorties dans les
  7 jours, attribut `evenements` (14 prochains jours, 40 au plus).

## Limites

- Les répétitions (`RRULE`) des agendas `.ics` ne sont pas développées.
- Une source en panne n'empêche pas les autres de s'afficher ; l'erreur apparaît
  en haut du panneau et dans l'attribut `erreurs` du capteur.
