# Changelog

## 0.3.5

- Carte : les tuiles OpenStreetMap étaient refusées (« Access blocked ») parce que
  Home Assistant sert ses pages avec `Referrer-Policy: no-referrer`. Les tuiles
  envoient maintenant l'origine de la page (`strict-origin-when-cross-origin`),
  comme le demandent les règles d'usage des tuiles OSM.

## 0.3.4

- Capteur : chaque sortie porte aussi son identifiant, sa photo, ses catégories,
  « gratuit », « favori », le lien billetterie/site et l'artiste (pour la carte
  `custom:sorties-card`) ; taille des attributs plafonnée à 12 ko ; attribut
  `panneau` (chemin du panneau Sorties).
- Les homonymes peu connus sur Deezer ne sont plus pris pour l'artiste.

## 0.3.3

- Les concerts JamBase/Ticketmaster restent dans l'app et dans `concerts.ics` ;
  dans Home Assistant (calendrier, capteur, carte, annonces Assist), seuls ceux
  mis en favori apparaissent, sauf si l'option « Tous les concerts JamBase dans
  Home Assistant » est cochée dans les Réglages.
- Fiche : boutons « 🚗 Itinéraire » (Google Maps), « Waze » et « 📤 Partager ».

## 0.3.2

- Calendrier du mois : les sorties sur plusieurs jours sont de vraies barres
  continues d'un jour à l'autre (rangées sur 3 lignes au plus par semaine).
- Filtres « Un seul jour » et « ▬ Plusieurs jours », durée affichée dans la liste.
- Bouton « ↺ Réinitialiser » pour remettre tous les filtres à zéro.
- « + N autres » ouvre la liste du jour ; les concerts de fin de soirée
  n'apparaissent plus aussi le lendemain.

## 0.3.1

- Rayon séparé pour les concerts (50 km par défaut) : les salles de Lyon entrent
  dans la recherche sans élargir le reste de l'agenda.
- Titres JamBase « Artiste at Salle » raccourcis en « Artiste ».

## 0.3.0

- **Fiches d'artistes** pour les concerts et spectacles : photo et extraits de 30 s
  (Deezer), biographie (Wikipédia), liens officiels ; artiste reconnu dans le titre
  quand la source ne le donne pas.
- Nouvelle source **JamBase** (concerts et festivals, clé gratuite « Developer »,
  appels plafonnés à 800 par mois) et **Ticketmaster** (clé réservée aux sociétés).
- Bouton « 🎟️ Billets » et genre musical dans la fiche.

## 0.2.0

- Écran **Réglages** dans le panneau : lieu de recherche (maison ou commune),
  rayon, période, catégories qui intéressent, mots à exclure, sources, agendas
  `.ics`, sorties masquées.
- Vue **Carte** (OpenStreetMap, Leaflet intégré à l'app).
- Sorties publiées sur les **cartes de Home Assistant** (`geo_location`, source `agenda_local`).
- **Favoris** partagés, calendrier `favoris.ics`, filtres « Ce week-end », « Gratuit », « Mes favoris ».
- « Ne plus afficher » une sortie (masquée partout, réaffichable dans les Réglages).
- Nouvelle source : **festivals** du ministère de la Culture (Licence Ouverte 2.0).
- Vide-greniers et brocantes DATAtourisme reconnus par leur type.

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
