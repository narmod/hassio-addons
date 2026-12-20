# Onderra

Cette app est une **passerelle** : Onderra tourne sur un autre appareil du réseau (serveur2), et Home Assistant
l'affiche dans la barre latérale pour tous les utilisateurs, à la maison comme à distance (Nabu Casa), avec la
connexion de Home Assistant.

## Réglage

| Option | Rôle | Défaut |
|---|---|---|
| `url` | Adresse du serveur Onderra sur le réseau local | `http://192.168.3.10:8790` |

## Limites

- Dans Home Assistant, Onderra s'ouvre dans un panneau : pas d'icône séparée sur l'écran d'accueil.
- Le flux podcast des enregistrements reste à utiliser sur le réseau local (il n'est pas exposé par la passerelle
  sans connexion Home Assistant).
