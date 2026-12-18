# Counterpoint

[Counterpoint](https://github.com/narmod/counterpoint) compare la façon dont les grands médias et les médias
indépendants traitent l'actualité. L'appli elle-même tourne sur un autre appareil (un NAS par exemple) ; cette
app Home Assistant n'est qu'une **passerelle** légère :

- Counterpoint apparaît dans la barre latérale pour **tous les utilisateurs** de Home Assistant ;
- il est accessible **à distance**, par le même chemin que Home Assistant (Nabu Casa ou autre), en HTTPS ;
- la connexion est celle de Home Assistant : pas d'autre mot de passe ;
- Home Assistant indique à Counterpoint qui est connecté (en-têtes `X-Remote-User-*`), ce qui lui permet de
  garder un profil par personne.

## Réglage

| Option | Rôle | Défaut |
|---|---|---|
| `url` | Adresse du serveur Counterpoint sur le réseau local | `http://192.168.3.91:8780` |

Utilisez l'adresse IP plutôt qu'un nom en `.lan` si Home Assistant ne le résout pas.

## Limites

- Dans Home Assistant, Counterpoint s'ouvre dans un panneau : pas d'icône séparée sur l'écran d'accueil, ni de
  lecture hors ligne.
- La passerelle n'accepte que les connexions venant de Home Assistant (ingress).
