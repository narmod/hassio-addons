"""Agenda autour de chez moi - app Home Assistant.

Récupère les manifestations autour de la maison depuis des sources ouvertes
(DATAtourisme, Mobilizon, agendas des musées départementaux de l'Isère,
agendas .ics publics), les filtre par distance et par date, retire les
doublons, puis :

- sert un calendrier iCalendar sur /agenda.ics (pour l'intégration
  Remote Calendar de Home Assistant) ;
- sert une page lisible sur / (panneau « Sorties » via ingress) ;
- publie sensor.agenda_autour_de_chez_moi dans Home Assistant.

Bibliothèque standard Python uniquement. Licence : AGPL-3.0 (celle du dépôt).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import math
import os
import re
import threading
import time
import traceback
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Paris")
OPTIONS_FILE = "/data/options.json"
CACHE_FILE = "/data/events.json"
SETTINGS_FILE = "/data/settings.json"   # réglages faits dans l'app (prioritaires)
FAVORIS_FILE = "/data/favoris.json"
GEO_FILE = "/data/geo_location.json"    # entités geo_location publiées dans HA
PORT = 8765
WWW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "www")
INDEX_FILE = os.path.join(WWW_DIR, "index.html")
USER_AGENT = "agenda-autour-de-chez-moi/0.3 (app Home Assistant; +https://github.com/narmod/hassio-addons/tree/main/agenda-local)"
GEO_SOURCE = "agenda_local"             # pour la carte HA : geo_location_sources: [agenda_local]
GEO_MAX = 80
ARTISTES_FILE = "/data/artistes.json"
JAMBASE_QUOTA_FILE = "/data/jambase_quota.json"
JAMBASE_MAX_MOIS = 800   # offre Developer gratuite : 1 000 requêtes/mois, au-delà c'est payant   # cache des fiches d'artistes (Deezer, Wikipédia)
SENSOR = "sensor.agenda_autour_de_chez_moi"
DATATOURISME_PAGES_MAX = 15  # 15 x 100 objets, très loin des 1000 requêtes/h

STATE: dict = {"events": [], "updated": None, "errors": [], "sources": {}, "lieu": None, "festivals": []}
LOCK = threading.Lock()


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(TZ):%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


# --------------------------------------------------------------------------
# Outils
# --------------------------------------------------------------------------

def http_get(url: str, headers: dict | None = None, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def http_json(url: str, headers: dict | None = None, data: dict | None = None,
              method: str | None = None, timeout: int = 60):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw.strip() else None


def text(value) -> str:
    """Texte d'une valeur DATAtourisme : chaîne, liste ou dictionnaire multilingue."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        for item in value:
            t = text(item)
            if t:
                return t
        return ""
    if isinstance(value, dict):
        for key in ("fr", "@fr", "fr-FR", "value", "@value", "en", "@en"):
            if key in value:
                t = text(value[key])
                if t:
                    return t
        for v in value.values():
            t = text(v)
            if t:
                return t
    return ""


def first(value):
    if isinstance(value, list):
        return value[0] if value else None
    return value


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse_date(value) -> dt.date | None:
    s = text(value)
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def parse_time(value) -> dt.time | None:
    s = text(value)
    m = re.match(r"(\d{1,2}):(\d{2})", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        return None
    return dt.time(h, mi)


def parse_datetime(value) -> dt.datetime | None:
    s = text(value)
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=TZ)
    return d.astimezone(TZ)


def distance_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def geohash(lat: float, lon: float, precision: int = 7) -> str:
    base32 = "0123456789bcdefghjkmnpqrstuvwxyz"
    lat_rng, lon_rng = [-90.0, 90.0], [-180.0, 180.0]
    bits, bit, ch, even, out = [16, 8, 4, 2, 1], 0, 0, True, ""
    while len(out) < precision:
        rng, val = (lon_rng, lon) if even else (lat_rng, lat)
        mid = (rng[0] + rng[1]) / 2
        if val > mid:
            ch |= bits[bit]
            rng[0] = mid
        else:
            rng[1] = mid
        even = not even
        if bit < 4:
            bit += 1
        else:
            out += base32[ch]
            bit, ch = 0, 0
    return out


def strip_html(s: str) -> str:
    s = re.sub(r"<br\s*/?>|</p>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def norm_title(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", s)


def make_event(source, title, start, end, all_day, lieu="", commune="", url="",
               description="", lat=None, lon=None, uid_hint="") -> dict:
    """start/end : date (journée entière, fin incluse) ou datetime."""
    uid = hashlib.sha1(f"{source}|{uid_hint or title}|{start}".encode()).hexdigest()[:20]
    return {
        "uid": f"{uid}@agenda-local",
        "source": source,
        "titre": title.strip(),
        "debut": start.isoformat(),
        "fin": end.isoformat(),
        "journee": all_day,
        "lieu": lieu.strip(),
        "commune": commune.strip(),
        "url": url.strip(),
        "description": description.strip()[:1500],
        "lat": lat,
        "lon": lon,
        "categories": [],
        "adresse": "",
        "telephone": "",
        "email": "",
        "prix": [],
        "gratuit": None,
        "image": "",
        "fiche": "",
        "horaires": "",
        "artistes": [],
    }


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

def src_datatourisme(cfg, lat, lon, start, stop) -> list:
    key = cfg.get("datatourisme_api_key") or ""
    if not key:
        raise RuntimeError("clé API DATAtourisme non renseignée")
    fields = ("uuid,uri,label,type,takesPlaceAt,isLocatedAt,hasDescription,hasContact,"
              "hasBookingContact,offers,hasMainRepresentation,isAccessibleForFree")
    params = {
        "geo_distance": f"{lat:.5f},{lon:.5f},{cfg['rayon_km']}km",
        "page_size": "100",
        "fields": fields,
    }
    url = "https://api.datatourisme.fr/v1/entertainmentAndEvent?" + urllib.parse.urlencode(params)
    headers = {"X-API-Key": key}
    out, pages = [], 0
    while url and pages < DATATOURISME_PAGES_MAX:
        data = http_json(url, headers=headers)
        pages += 1
        for obj in data.get("objects", []):
            if not cfg.get("marches_hebdomadaires", False) and is_weekly_market(obj):
                continue
            out.extend(datatourisme_object(obj, start, stop))
        url = (data.get("meta") or {}).get("next")
        if url and url.startswith("/"):
            url = "https://api.datatourisme.fr" + url
        time.sleep(0.3)
    return out


def is_weekly_market(obj) -> bool:
    """Marché ordinaire répété chaque semaine (pas un marché de Noël ponctuel)."""
    if "Market" not in as_list(obj.get("type")):
        return False
    return any(isinstance(p, dict) and p.get("appliesOnDay") for p in as_list(obj.get("takesPlaceAt")))


def datatourisme_object(obj, start, stop) -> list:
    title = text(obj.get("label"))
    if not title:
        return []
    place = first(obj.get("isLocatedAt")) or {}
    address = first(place.get("address")) or {}
    commune = text(address.get("addressLocality"))
    rue = text(address.get("streetAddress"))
    lieu = text(place.get("label")) or text(place.get("name"))
    if rue and rue not in lieu:
        lieu = f"{lieu}, {rue}" if lieu else rue
    lat = lon = None
    geo = first(place.get("geo")) or {}
    try:
        lat = float(text(geo.get("latitude")))
        lon = float(text(geo.get("longitude")))
    except (TypeError, ValueError):
        gp = text(place.get("geoPoint"))
        m = re.match(r"\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", gp)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
    desc_obj = first(obj.get("hasDescription")) or {}
    short = strip_html(text(desc_obj.get("shortDescription")))
    long_ = strip_html(text(desc_obj.get("description")))
    description = long_ if len(long_) > len(short) else short
    contact = first(obj.get("hasContact")) or {}
    url = text(contact.get("homepage")) or text(obj.get("uri"))
    booking = first(obj.get("hasBookingContact")) or {}
    prix, gratuit = [], None
    for offer in as_list(obj.get("offers")):
        for spec in as_list((offer or {}).get("priceSpecification")):
            if not isinstance(spec, dict):
                continue
            lo, hi = text(spec.get("minPrice")), text(spec.get("maxPrice"))
            name = text(spec.get("name")) or text(spec.get("hasEligiblePolicy"))
            if lo or hi:
                montant = f"{lo} €" if lo == hi or not hi else (f"{lo} à {hi} €" if lo else f"{hi} €")
                prix.append(f"{montant} – {name}" if name else montant)
                if lo in ("0", "0.0") and (not hi or hi in ("0", "0.0")):
                    gratuit = True
            elif name:
                prix.append(name)
    if obj.get("isAccessibleForFree") in (True, "true"):
        gratuit = True
    postal = text(address.get("postalCode"))
    details = {
        "categories": sorted({TYPES_FR[t] for t in as_list(obj.get("type")) if t in TYPES_FR}),
        "adresse": ", ".join(x for x in (rue, f"{postal} {commune}".strip()) if x),
        "telephone": text(contact.get("telephone")) or text(booking.get("telephone")),
        "email": text(contact.get("email")) or text(booking.get("email")),
        "prix": prix,
        "gratuit": gratuit,
        "image": text(first(obj.get("hasMainRepresentation") or [{}]).get("url")) if isinstance(first(obj.get("hasMainRepresentation") or [{}]), dict) else "",
        "fiche": text(obj.get("uri")),
    }

    events = []
    periods = sorted(as_list(obj.get("takesPlaceAt")), key=lambda p: text(p.get("startDate")) if isinstance(p, dict) else "")
    for period in periods:
        if not isinstance(period, dict):
            continue
        d1 = parse_date(period.get("startDate"))
        d2 = parse_date(period.get("endDate")) or d1
        if not d1:
            continue
        if d2 < start or d1 > stop:
            continue
        t1, t2 = parse_time(period.get("startTime")), parse_time(period.get("endTime"))
        days = {WEEKDAYS[d.get("key")] for d in as_list(period.get("appliesOnDay"))
                if isinstance(d, dict) and d.get("key") in WEEKDAYS}
        if days and d2 > d1:
            # Rendez-vous récurrent (ex. marché tous les samedis) : une occurrence par jour concerné
            day = max(d1, start)
            while day <= min(d2, stop) and len(events) < 30:
                if day.weekday() in days:
                    if t1:
                        s = dt.datetime.combine(day, t1, TZ)
                        e = dt.datetime.combine(day, t2, TZ) if t2 and t2 > t1 else s + dt.timedelta(hours=2)
                        events.append(make_event("DATAtourisme", title, s, e, False, lieu, commune, url,
                                                 description, lat, lon, obj.get("uuid", "")))
                    else:
                        events.append(make_event("DATAtourisme", title, day, day, True, lieu, commune, url,
                                                 description, lat, lon, obj.get("uuid", "")))
                day += dt.timedelta(days=1)
            continue
        if d1 == d2 and t1:
            s = dt.datetime.combine(d1, t1, TZ)
            e = dt.datetime.combine(d2, t2, TZ) if t2 and t2 > t1 else s + dt.timedelta(hours=2)
            events.append(make_event("DATAtourisme", title, s, e, False, lieu, commune, url,
                                     description, lat, lon, obj.get("uuid", "")))
        else:
            events.append(make_event("DATAtourisme", title, d1, d2, True, lieu, commune, url,
                                     description, lat, lon, obj.get("uuid", "")))
        if len(events) >= 30:
            break
    for ev in events:
        ev.update(details)
    return events


TYPES_FR = {
    "Market": "Marché", "SaleEvent": "Vente", "FairOrShow": "Foire / salon", "Festival": "Festival",
    "CulturalEvent": "Culture", "SportsEvent": "Sport", "SportsCompetition": "Compétition",
    "Concert": "Concert", "TheaterEvent": "Théâtre", "ShowEvent": "Spectacle", "Exhibition": "Exposition",
    "Visit": "Visite", "GuidedTour": "Visite guidée", "WorkshopEvent": "Atelier", "Workshop": "Atelier",
    "ChildrensEvent": "Enfants", "Conference": "Conférence", "SocialEvent": "Fête", "LocalAnimation": "Animation",
    "BusinessEvent": "Professionnel", "Commemoration": "Commémoration", "ReligiousEvent": "Religieux",
    "Parade": "Défilé", "Carnival": "Carnaval", "OpenDay": "Portes ouvertes", "Reading": "Lecture",
    "ScreeningEvent": "Cinéma", "DanceEvent": "Danse", "Game": "Jeu", "Tasting": "Dégustation",
    "TraditionalCelebration": "Fête traditionnelle", "VolunteeringEvent": "Bénévolat",
    "GarageSale": "Brocante", "BricABrac": "Brocante", "FleaMarket": "Brocante",
}

# Les fiches sont souvent mal typées (ex. « Réveillon dansant » classé SportsEvent) :
# le titre prime quand il est explicite.
KEYWORDS = [
    (r"no[eë]l|p[eè]re no[eë]l|cr[eè]ches?", "Noël"),
    (r"concert|chorale|fanfare|jazz|musique", "Concert"),
    (r"spectacle|cirque|jonglage|humour|magie", "Spectacle"),
    (r"th[eé][aâ]tre", "Théâtre"),
    (r"r[eé]veillon|soir[eé]e|bal\b|dansant|f[eê]te|karaok[eé]|carnaval", "Fête"),
    (r"march[eé]", "Marché"),
    (r"brocante|vide[- ]grenier|puces|vide[- ]maison|bourse aux", "Brocante"),
    (r"expo(sition)?\b", "Exposition"),
    (r"atelier|stage|initiation", "Atelier"),
    (r"visite|balade|d[eé]couverte", "Visite"),
    (r"d[eé]gustation|repas|soupe|go[uû]ter|apéro|vins?\b", "Gastronomie"),
    (r"conf[eé]rence|rencontre|lecture|caf[eé] (philo|d[eé]bat)", "Conférence"),
    (r"cin[eé]ma|film|projection", "Cinéma"),
    (r"loto|jeux?\b|qu[eê]te|escape", "Jeu"),
    (r"trail|course|randonn[eé]e|marche nordique|v[eé]lo|tournoi|match|p[eé]tanque", "Sport"),
    (r"enfants?|jeune public|famille", "Enfants"),
]


def categorize(ev: dict) -> None:
    title = ev["titre"].lower()
    found = [cat for pattern, cat in KEYWORDS if re.search(pattern, title)]
    cats = list(ev.get("categories") or [])
    if found and "Sport" not in found:
        cats = [c for c in cats if c not in ("Sport", "Compétition")]
    ev["categories"] = list(dict.fromkeys(found + cats))


WEEKDAYS = {"Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3, "Friday": 4,
            "Saturday": 5, "Sunday": 6}


MOBILIZON_CATEGORIES = {
    "ARTS": "Arts", "BOOK_CLUBS": "Lecture", "BUSINESS": "Professionnel", "CAUSES": "Engagement",
    "COMEDY": "Humour", "CRAFTS": "Atelier", "FOOD_DRINK": "Gastronomie", "HEALTH": "Santé",
    "MUSIC": "Concert", "AUTO_BOAT_AIR": "Véhicules", "COMMUNITY": "Fête", "FAMILY_EDUCATION": "Enfants",
    "FASHION_BEAUTY": "Mode", "FILM_MEDIA": "Cinéma", "GAMES": "Jeu", "LANGUAGE_CULTURE": "Culture",
    "LEARNING": "Conférence", "LGBTQ": "Fête", "MOVEMENTS_POLITICS": "Engagement", "NETWORKING": "Rencontre",
    "PARTY": "Fête", "PERFORMING_VISUAL_ARTS": "Spectacle", "PETS": "Animaux", "PHOTOGRAPHY": "Arts",
    "OUTDOORS_ADVENTURE": "Nature", "SPIRITUALITY_RELIGION_BELIEFS": "Religieux", "SCIENCE_TECH": "Sciences",
    "SPORTS": "Sport", "THEATRE": "Théâtre", "MEETING": "Rencontre",
}


MOBILIZON_QUERY = """
query Recherche($location: String, $radius: Float, $beginsOn: DateTime, $endsOn: DateTime,
                $limit: Int, $page: Int, $searchTarget: SearchTarget) {
  searchEvents(location: $location, radius: $radius, beginsOn: $beginsOn, endsOn: $endsOn,
               limit: $limit, page: $page, searchTarget: $searchTarget, type: IN_PERSON) {
    total
    elements {
      id title url beginsOn endsOn category tags { title } picture { url }
      physicalAddress { description street locality geom }
    }
  }
}
"""


def src_mobilizon(cfg, lat, lon, start, stop) -> list:
    endpoint = cfg.get("mobilizon_instance", "https://mobilizon.fr").rstrip("/") + "/api"
    out = []
    for page in range(1, 6):
        variables = {
            "location": geohash(lat, lon),
            "radius": float(cfg["rayon_km"]),
            "beginsOn": dt.datetime.combine(start, dt.time(0), TZ).isoformat(),
            "endsOn": dt.datetime.combine(stop, dt.time(23, 59), TZ).isoformat(),
            "limit": 50,
            "page": page,
            "searchTarget": "INTERNAL",  # GLOBAL renvoie null sur mobilizon.fr (12/2026)
        }
        data = http_json(endpoint, data={"query": MOBILIZON_QUERY, "variables": variables})
        if data.get("errors"):
            raise RuntimeError(f"Mobilizon : {data['errors'][0].get('message')}")
        res = (data.get("data") or {}).get("searchEvents") or {}
        elements = res.get("elements") or []
        for ev in elements:
            s = parse_datetime(ev.get("beginsOn"))
            if not s:
                continue
            e = parse_datetime(ev.get("endsOn")) or s + dt.timedelta(hours=2)
            addr = ev.get("physicalAddress") or {}
            elat = elon = None
            m = re.match(r"\s*(-?\d+(?:\.\d+)?);(-?\d+(?:\.\d+)?)", addr.get("geom") or "")
            if m:  # Mobilizon : "longitude;latitude"
                elon, elat = float(m.group(1)), float(m.group(2))
            lieu = ", ".join(x for x in (addr.get("description"), addr.get("street")) if x)
            mob = make_event("Mobilizon", ev.get("title") or "", s, e, False, lieu,
                                  addr.get("locality") or "", ev.get("url") or "",
                                  ", ".join(t.get("title", "") for t in ev.get("tags") or []), elat, elon,
                                  ev.get("url") or str(ev.get("id")))
            mob.update(image=(ev.get("picture") or {}).get("url") or "", fiche=ev.get("url") or "",
                       adresse=", ".join(x for x in (addr.get("street"), addr.get("locality")) if x),
                       categories=[c for c in [MOBILIZON_CATEGORIES.get(ev.get("category") or "")] if c])
            out.append(mob)
        if len(elements) < 50:
            break
    return out


def pick(rec: dict, *names):
    for name in names:
        for k, v in rec.items():
            if name in k.lower() and v not in (None, ""):
                return v
    return None


def src_musees_isere(cfg, lat, lon, start, stop) -> list:
    url = ("https://opendata.isere.fr/api/explore/v2.1/catalog/datasets/agenda-musee-dep/exports/json"
           "?lang=fr&timezone=Europe%2FParis")
    records = json.loads(http_get(url).decode("utf-8"))
    out = []
    for rec in records:
        title = text(pick(rec, "titre", "title", "nom_evenement", "intitule"))
        d1 = parse_date(pick(rec, "date_debut", "debut", "start"))
        d2 = parse_date(pick(rec, "date_fin", "fin", "end")) or d1
        if not title or not d1 or d2 < start or d1 > stop:
            continue
        rlat = rlon = None
        geo = pick(rec, "geo", "coord", "position")
        if isinstance(geo, dict):
            rlat, rlon = geo.get("lat"), geo.get("lon")
        elif isinstance(geo, list) and len(geo) == 2:
            rlat, rlon = geo
        out.append(make_event("Musées de l'Isère", title, d1, d2, True,
                              text(pick(rec, "musee", "lieu", "etablissement")),
                              text(pick(rec, "commune", "ville")),
                              text(pick(rec, "url", "lien", "site")),
                              strip_html(text(pick(rec, "descriptif", "description", "resume"))),
                              rlat, rlon, title))
    return out


TM_SEGMENTS = {"Music": "Concert", "Arts & Theatre": "Spectacle", "Sports": "Sport", "Film": "Cinéma",
               "Miscellaneous": "Animation"}
TM_GENRES = {"Theatre": "Théâtre", "Comedy": "Humour", "Dance": "Danse", "Circus & Specialty Acts": "Spectacle",
             "Children's Theatre": "Enfants", "Family": "Enfants", "Classical": "Concert", "Opera": "Concert",
             "Magic & Illusion": "Spectacle", "Fairs & Festivals": "Festival"}


def tm_image(images, ratio="16_9", min_width=600) -> str:
    imgs = [i for i in images or [] if i.get("url")]
    best = [i for i in imgs if i.get("ratio") == ratio and (i.get("width") or 0) >= min_width]
    pool = sorted(best or imgs, key=lambda i: i.get("width") or 0)
    return pool[0]["url"] if best else (pool[-1]["url"] if pool else "")


def src_ticketmaster(cfg, lat, lon, start, stop) -> list:
    """Ticketmaster Discovery API (clé gratuite sur developer.ticketmaster.com)."""
    key = cfg.get("ticketmaster_api_key") or ""
    params = {
        "apikey": key, "latlong": f"{lat:.5f},{lon:.5f}", "radius": str(int(cfg.get("rayon_concerts_km") or cfg["rayon_km"])), "unit": "km",
        "locale": "*", "size": "200", "sort": "date,asc",
        "startDateTime": f"{start:%Y-%m-%d}T00:00:00Z", "endDateTime": f"{stop:%Y-%m-%d}T23:59:59Z",
    }
    out = []
    for page in range(5):
        params["page"] = str(page)
        data = http_json("https://app.ticketmaster.com/discovery/v2/events.json?" + urllib.parse.urlencode(params))
        for ev in ((data or {}).get("_embedded") or {}).get("events") or []:
            st = (ev.get("dates") or {}).get("start") or {}
            d = parse_date(st.get("localDate"))
            if not d or st.get("dateTBD") or st.get("dateTBA"):
                continue
            t = parse_time(st.get("localTime")) if st.get("localTime") and not st.get("noSpecificTime") else None
            venue = first((ev.get("_embedded") or {}).get("venues")) or {}
            loc = venue.get("location") or {}
            vlat = float(loc["latitude"]) if loc.get("latitude") else None
            vlon = float(loc["longitude"]) if loc.get("longitude") else None
            commune = (venue.get("city") or {}).get("name") or ""
            if t:
                s_dt = dt.datetime.combine(d, t, TZ)
                e_dt, all_day = s_dt + dt.timedelta(hours=2, minutes=30), False
            else:
                s_dt, e_dt, all_day = d, d, True
            info = "\n\n".join(x for x in (ev.get("info"), ev.get("pleaseNote")) if x)
            item = make_event("Ticketmaster", ev.get("name") or "", s_dt, e_dt, all_day, venue.get("name") or "",
                              commune, ev.get("url") or "", info, vlat, vlon, ev.get("id") or "")
            cls = first(ev.get("classifications")) or {}
            seg = (cls.get("segment") or {}).get("name")
            genre = (cls.get("genre") or {}).get("name")
            cats = [c for c in (TM_GENRES.get(genre or ""), TM_SEGMENTS.get(seg or "")) if c]
            prices = []
            for pr in ev.get("priceRanges") or []:
                lo, hi, cur = pr.get("min"), pr.get("max"), "€" if pr.get("currency") == "EUR" else pr.get("currency", "")
                if lo is not None:
                    prices.append(f"de {lo:g} à {hi:g} {cur}" if hi and hi != lo else f"{lo:g} {cur}")
            artistes = []
            for at in ((ev.get("_embedded") or {}).get("attractions") or [])[:4]:
                links = {k: (v[0] or {}).get("url") for k, v in (at.get("externalLinks") or {}).items() if v}
                artistes.append({"nom": at.get("name"), "photo": tm_image(at.get("images"), "16_9", 600),
                                 "liens": {k: u for k, u in links.items() if u},
                                 "genre": ((first(at.get("classifications")) or {}).get("genre") or {}).get("name", "")})
            addr = venue.get("address") or {}
            item.update(
                categories=list(dict.fromkeys(cats)), image=tm_image(ev.get("images")), fiche=ev.get("url") or "",
                prix=prices, adresse=", ".join(x for x in (addr.get("line1"), venue.get("postalCode"), commune) if x),
                artistes=artistes, billetterie=ev.get("url") or "",
                genre=", ".join(x for x in (genre, ((cls.get("subGenre") or {}).get("name"))) if x and x != "Undefined"),
            )
            out.append(item)
        pg = (data or {}).get("page") or {}
        if pg.get("number", 0) + 1 >= pg.get("totalPages", 1):
            break
        time.sleep(0.25)  # 5 requêtes/s au plus
    return out


def jambase_quota(use: int = 0) -> int:
    """Compte les appels JamBase du mois ; renvoie le nombre d'appels déjà faits."""
    month = dt.datetime.now(TZ).strftime("%Y-%m")
    q = read_json(JAMBASE_QUOTA_FILE, {})
    if q.get("mois") != month:
        q = {"mois": month, "appels": 0}
    if use:
        q["appels"] += use
        write_json(JAMBASE_QUOTA_FILE, q)
    return q["appels"]


def src_jambase(cfg, lat, lon, start, stop) -> list:
    """JamBase Data API (concerts et festivals ; offre Developer gratuite, usage personnel)."""
    key = cfg.get("jambase_api_key") or ""
    params = {
        "geoLatitude": f"{lat:.5f}", "geoLongitude": f"{lon:.5f}", "geoRadiusAmount": str(int(cfg.get("rayon_concerts_km") or cfg["rayon_km"])),
        "geoRadiusUnits": "km", "eventDateFrom": f"{start:%Y-%m-%d}",
        "eventDateTo": f"{min(stop, start + dt.timedelta(days=180)):%Y-%m-%d}", "perPage": "100",
    }
    headers = {"Authorization": f"Bearer {key}"}
    out = []
    for page in range(1, 4):
        if jambase_quota() >= JAMBASE_MAX_MOIS:
            raise RuntimeError(f"quota mensuel atteint ({JAMBASE_MAX_MOIS} requêtes), reprise le mois prochain")
        params["page"] = str(page)
        data = http_json("https://api.data.jambase.com/v3/events?" + urllib.parse.urlencode(params), headers=headers)
        jambase_quota(1)
        for ev in (data or {}).get("events") or []:
            s_dt = parse_datetime(ev.get("startDate")) if "T" in (ev.get("startDate") or "") else None
            d1 = parse_date(ev.get("startDate"))
            if not d1:
                continue
            d2 = parse_date(ev.get("endDate")) or d1
            loc = ev.get("location") or {}
            geo = loc.get("geo") or {}
            addr = loc.get("address") or {}
            vlat = float(geo["latitude"]) if geo.get("latitude") not in (None, "") else None
            vlon = float(geo["longitude"]) if geo.get("longitude") not in (None, "") else None
            commune = addr.get("addressLocality") or ""
            if s_dt and d2 == d1:
                if s_dt.tzinfo is None:
                    s_dt = s_dt.replace(tzinfo=TZ)
                item_start, item_end, all_day = s_dt, s_dt + dt.timedelta(hours=3), False
            else:
                item_start, item_end, all_day = d1, d2, True
            offer = next((o for o in ev.get("offers") or [] if o.get("url")), {})
            name = ev.get("name") or ""
            if loc.get("name") and name.endswith(f" at {loc['name']}"):
                name = name[: -len(f" at {loc['name']}")]  # « Artiste at Salle » → « Artiste »
            item = make_event("JamBase", name, item_start, item_end, all_day, loc.get("name") or "",
                              commune, ev.get("url") or "", "", vlat, vlon, ev.get("identifier") or "")
            artistes, genres = [], []
            for pf in sorted(ev.get("performer") or [], key=lambda p: p.get("x-performanceRank") or 99)[:5]:
                g = pf.get("genre") or []
                g = [g] if isinstance(g, str) else g
                genres += g
                artistes.append({"nom": pf.get("name"), "photo": pf.get("image") or "", "genre": ", ".join(g[:3]),
                                 "liens": {"jambase": pf["url"]} if pf.get("url") else {},
                                 "tete_affiche": bool(pf.get("x-isHeadliner"))})
            item.update(
                categories=["Festival" if ev.get("@type") == "Festival" else "Concert"],
                image=ev.get("image") or (artistes[0]["photo"] if artistes else ""), fiche=ev.get("url") or "",
                adresse=", ".join(x for x in (addr.get("streetAddress"), addr.get("postalCode"), commune) if x),
                artistes=artistes, billetterie=offer.get("url") or "",
                genre=", ".join(dict.fromkeys(genres)) if genres else "",
            )
            if ev.get("eventStatus") and "Cancel" in str(ev.get("eventStatus")):
                item["titre"] = "ANNULÉ – " + item["titre"]
            out.append(item)
        pg = (data or {}).get("pagination") or {}
        if not pg.get("nextPage") and page >= int(pg.get("totalPages") or 1):
            break
    return out


# --------------------------------------------------------------------------
# Fiches d'artistes : Deezer (photo, extraits) et Wikipédia (biographie)
# --------------------------------------------------------------------------

MUSIC_WORDS = re.compile(r"chant|groupe|musi|trompett|saxophon|batteu|accord[eé]on|rappe|rappeu|compositeu|pianist|guitarist|violon|orchestre|dj\b|"
                         r"interpr[eè]te|jazz|rock|slam|chorale|choeur|ch[oœ]ur|quatuor|trio|ensemble|"
                         r"humoriste|com[eé]dien|artiste", re.I)


def norm_words(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", s))


WIKI_PAUSE = {"jusqu_a": 0.0}


def wikipedia_summary(name: str) -> dict | None:
    """Résumé Wikipédia d'un artiste (une seule requête de recherche).

    Renvoie None si Wikipédia n'a pas répondu ou limite le débit (à réessayer plus tard).
    """
    if time.time() < WIKI_PAUSE["jusqu_a"]:
        return None
    params = {"action": "query", "format": "json", "formatversion": "2", "generator": "search",
              "gsrsearch": name, "gsrlimit": "4", "prop": "extracts|pageimages|description|info",
              "exintro": "1", "explaintext": "1", "exsentences": "4", "piprop": "original", "inprop": "url",
              "redirects": "1"}
    try:
        data = http_json("https://fr.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params), timeout=15)
    except urllib.error.HTTPError as err:
        if err.code == 429:
            WIKI_PAUSE["jusqu_a"] = time.time() + 900  # pause de 15 min
            log("Wikipédia limite le débit : fiches complétées plus tard")
        return None
    except Exception:
        return None
    time.sleep(1)  # politesse envers Wikipédia
    want = norm_words(name)
    pages = sorted(((data or {}).get("query") or {}).get("pages") or [], key=lambda p: p.get("index", 99))
    for pg in pages:
        title = norm_words(re.sub(r"\s*\(.*\)$", "", pg.get("title") or ""))
        desc = f"{pg.get('description') or ''} {pg.get('extract') or ''}"
        if title == want and MUSIC_WORDS.search(desc):
            return {"bio": (pg.get("extract") or "")[:900], "wikipedia": pg.get("fullurl") or "",
                    "photo_wiki": (pg.get("original") or {}).get("source", ""),
                    "description": pg.get("description") or ""}
    return {}


def deezer_artist(name: str, title_norm: str | None = None) -> dict:
    """Artiste Deezer dont le nom figure en toutes lettres dans le titre (si title_norm est donné)."""
    try:
        data = http_json("https://api.deezer.com/search/artist?" + urllib.parse.urlencode({"q": name, "limit": 5}),
                         timeout=15)
    except Exception:
        return {}
    for a in (data or {}).get("data") or []:
        n = norm_words(a.get("name") or "")
        if title_norm is not None:
            if len(n) < 4 or (a.get("nb_fan") or 0) < 3000 or not re.search(rf"(^| ){re.escape(n)}( |$)", title_norm):
                continue
        elif n != norm_words(name) or (a.get("nb_fan") or 0) < 500:
            continue  # homonyme peu connu : risque de confusion
        return {"nom": a.get("name"), "photo": a.get("picture_xl") or a.get("picture_big") or "",
                "deezer": a.get("link") or "", "deezer_id": a.get("id"), "fans": a.get("nb_fan") or 0}
    return {}


def deezer_top(artist_id: int) -> list:
    """Extraits de 30 s (liens temporaires : demandés à l'ouverture de la fiche)."""
    tr = http_json(f"https://api.deezer.com/artist/{int(artist_id)}/top?limit=5", timeout=15)
    return [{"titre": t.get("title"), "album": (t.get("album") or {}).get("title", ""),
             "pochette": (t.get("album") or {}).get("cover_medium", ""), "extrait": t.get("preview"),
             "lien": t.get("link")} for t in (tr or {}).get("data") or [] if t.get("preview")]


def enrich_artists(events: list, cfg: dict, cache_only: bool = False) -> int:
    """Complète les concerts et spectacles avec une fiche artiste (cache 30 jours).

    Renvoie le nombre de recherches faites (0 si tout venait du cache).
    """
    if not cfg.get("fiches_artistes", True):
        return 0
    cache = read_json(ARTISTES_FILE, {})
    now = time.time()
    lookups = 0
    for ev in events:
        if not set(ev.get("categories") or []) & {"Concert", "Spectacle", "Festival", "Humour", "Théâtre"}:
            continue
        names = [a["nom"] for a in ev.get("artistes") or [] if a.get("nom")]
        guess = not names
        if guess:  # pas de liste d'artistes : on cherche un nom d'artiste connu dans le titre
            names = [re.split(r"\s[-–:|]\s|\(", ev["titre"])[0].strip()]
        atts = ev.get("artistes") or []
        merged = []
        for i, name in enumerate(names[:4]):
            base = atts[i] if not guess and i < len(atts) else {}
            key = ("?" if guess else "") + norm_title(name)
            hit = cache.get(key)
            if not hit or now - hit.get("_t", 0) > 30 * 86400:
                if cache_only or lookups >= 60:
                    hit = {}
                else:
                    lookups += 1
                    dz = deezer_artist(name, norm_words(ev["titre"]) if guess else None)
                    wk = wikipedia_summary(dz.get("nom") or name) if (dz or not guess) else {}
                    hit = {"_t": now, **(wk or {}), **{k: v for k, v in dz.items() if v}}
                    if wk is not None:  # Wikipédia indisponible : on réessaiera au prochain passage
                        cache[key] = hit
                    time.sleep(0.2)
            if not (hit.get("nom") or hit.get("bio") or base):
                continue
            m = {**{k: v for k, v in hit.items() if not k.startswith("_")}, **{k: v for k, v in base.items() if v}}
            m["nom"] = base.get("nom") or hit.get("nom") or name
            m["photo"] = base.get("photo") or hit.get("photo") or hit.get("photo_wiki", "")
            m["probable"] = guess
            merged.append(m)
        if not merged:
            continue
        ev["artistes"] = merged
        if not ev.get("image") and merged[0].get("photo"):
            ev["image"] = merged[0]["photo"]
    try:
        write_json(ARTISTES_FILE, cache)
    except OSError as err:
        log(f"cache artistes non écrit : {err}")
    if lookups:
        log(f"fiches artistes : {lookups} recherche(s)")
    return lookups


FESTIVALS_CSV = "https://www.data.gouv.fr/api/1/datasets/r/47ac11c2-8a00-46a7-9fa8-9b802643f975"


def norm_key(k: str) -> str:
    k = unicodedata.normalize("NFKD", k or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", k).strip("_")


def src_festivals(lat, lon, rayon) -> list:
    """Liste des festivals en France (ministère de la Culture, Licence Ouverte 2.0).

    Pas de dates précises (seulement une période, ex. « Saison estivale ») : ces
    festivals sont affichés à part, pas dans le calendrier.
    """
    import csv
    import io
    raw = http_get(FESTIVALS_CSV, timeout=120).decode("utf-8-sig", "replace")
    sample = raw[:5000]
    delim = ";" if sample.count(";") > sample.count(",") else ","
    out = []
    for rec in csv.DictReader(io.StringIO(raw), delimiter=delim):
        rec = {norm_key(k): (v or "").strip() for k, v in rec.items() if k}
        geo = pick(rec, "geocodage", "geo_point", "coordonnees")
        m = re.match(r"\s*\[?\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", geo or "")
        if not m:
            continue
        flat, flon = float(m.group(1)), float(m.group(2))
        d = distance_km(lat, lon, flat, flon)
        if d > rayon:
            continue
        nom = pick(rec, "nom_du_festival", "nom")
        if not nom:
            continue
        site = pick(rec, "site_internet") or ""
        if site and not site.startswith("http"):
            site = "https://" + site
        out.append({
            "nom": nom,
            "commune": pick(rec, "commune_principale", "commune") or "",
            "periode": pick(rec, "periode_principale", "periode") or "",
            "discipline": pick(rec, "discipline_dominante", "discipline") or "",
            "sous_categorie": pick(rec, "sous_categorie_spectacle_vivant", "sous_categorie_musique",
                                   "sous_categorie") or "",
            "site": site,
            "email": pick(rec, "adresse_e_mail", "email") or "",
            "lat": flat, "lon": flon, "distance_km": round(d, 1),
        })
    out.sort(key=lambda f: f["distance_km"])
    return out


def unfold_ics(raw: str) -> list:
    lines = []
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def ics_value_to_dt(params: str, value: str):
    value = value.strip()
    if "VALUE=DATE" in params.upper() or re.fullmatch(r"\d{8}", value):
        return dt.datetime.strptime(value[:8], "%Y%m%d").date(), True
    tzid = re.search(r"TZID=([^;:]+)", params)
    d = dt.datetime.strptime(value.rstrip("Z")[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        d = d.replace(tzinfo=dt.timezone.utc)
    else:
        try:
            d = d.replace(tzinfo=ZoneInfo(tzid.group(1).strip('"')) if tzid else TZ)
        except Exception:
            d = d.replace(tzinfo=TZ)
    return d.astimezone(TZ), False


def ics_unescape(s: str) -> str:
    return s.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def src_ics(url, start, stop) -> list:
    raw = http_get(url).decode("utf-8", errors="replace")
    host = urllib.parse.urlparse(url).hostname or url
    out, cur = [], None
    for line in unfold_ics(raw):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            try:
                if "DTSTART" in cur and cur.get("SUMMARY"):
                    s, all_day = ics_value_to_dt(*cur["DTSTART"])
                    if "DTEND" in cur:
                        e, _ = ics_value_to_dt(*cur["DTEND"])
                        if all_day:
                            e = e - dt.timedelta(days=1)  # DTEND exclusif en iCalendar
                    else:
                        e = s if all_day else s + dt.timedelta(hours=2)
                    sd = s if all_day else s.date()
                    ed = e if all_day else e.date()
                    if ed >= start and sd <= stop:
                        out.append(make_event(f"ICS {host}", ics_unescape(cur["SUMMARY"][1]), s, e,
                                              all_day, ics_unescape(cur.get("LOCATION", ("", ""))[1]), "",
                                              cur.get("URL", ("", ""))[1],
                                              ics_unescape(cur.get("DESCRIPTION", ("", ""))[1]),
                                              uid_hint=cur.get("UID", ("", ""))[1]))
            except (ValueError, KeyError) as err:
                log(f"ICS {host} : événement ignoré ({err})")
            cur = None
        elif cur is not None and ":" in line:
            name_params, value = line.split(":", 1)
            name, _, params = name_params.partition(";")
            cur.setdefault(name.upper(), (params, value))
    return out


# --------------------------------------------------------------------------
# Rafraîchissement
# --------------------------------------------------------------------------

DEFAULTS = {"rayon_km": 25, "marches_hebdomadaires": False, "jours": 60, "mobilizon": True,
            "mobilizon_instance": "https://mobilizon.fr", "musees_isere": False, "festivals": True,
            "ics_urls": [], "heure_mise_a_jour": 4, "carte_ha": True, "carte_ha_jours": 14,
            "categories_exclues": [], "mots_exclus": [], "sorties_masquees": {},
            "ticketmaster": True, "fiches_artistes": True, "jambase": True, "rayon_concerts_km": 50,
            "concerts_dans_ha": False}
# Réglages modifiables depuis l'écran « Réglages » de l'app
SETTING_KEYS = {"rayon_km", "jours", "lieu", "marches_hebdomadaires", "mobilizon", "musees_isere",
                "festivals", "ics_urls", "carte_ha", "carte_ha_jours", "categories_exclues",
                "mots_exclus", "sorties_masquees", "ticketmaster", "fiches_artistes", "jambase", "rayon_concerts_km", "concerts_dans_ha"}


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json(path, data) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    os.replace(tmp, path)


def load_options() -> dict:
    cfg = dict(DEFAULTS)
    cfg.update(read_json(OPTIONS_FILE, {}))
    cfg.update({k: v for k, v in read_json(SETTINGS_FILE, {}).items() if k in SETTING_KEYS})
    return cfg


def clean_settings(data: dict) -> dict:
    """Valide ce qui arrive de l'écran Réglages."""
    out = {}
    if "rayon_km" in data:
        out["rayon_km"] = max(1, min(100, int(data["rayon_km"])))
    if "rayon_concerts_km" in data:
        out["rayon_concerts_km"] = max(1, min(150, int(data["rayon_concerts_km"])))
    if "jours" in data:
        out["jours"] = max(1, min(180, int(data["jours"])))
    if "carte_ha_jours" in data:
        out["carte_ha_jours"] = max(1, min(60, int(data["carte_ha_jours"])))
    for k in ("marches_hebdomadaires", "mobilizon", "musees_isere", "festivals", "carte_ha", "ticketmaster",
              "fiches_artistes", "jambase", "concerts_dans_ha"):
        if k in data:
            out[k] = bool(data[k])
    if "ics_urls" in data:
        urls = data["ics_urls"]
        if isinstance(urls, str):
            urls = urls.split()
        out["ics_urls"] = [u.strip() for u in urls if re.match(r"^(https?|webcal)://\S+$", u.strip())][:20]
        out["ics_urls"] = [re.sub(r"^webcal://", "https://", u) for u in out["ics_urls"]]
    if "categories_exclues" in data:
        out["categories_exclues"] = [str(c)[:40] for c in data["categories_exclues"]][:60]
    if "mots_exclus" in data:
        mots = data["mots_exclus"]
        if isinstance(mots, str):
            mots = re.split(r"[,;\n]", mots)
        out["mots_exclus"] = [m.strip()[:40] for m in mots if m.strip()][:50]
    if "sorties_masquees" in data and isinstance(data["sorties_masquees"], dict):
        out["sorties_masquees"] = {str(k)[:60]: str(v)[:120] for k, v in data["sorties_masquees"].items()}
    if "lieu" in data:
        lieu = data["lieu"]
        if not lieu:
            out["lieu"] = None  # retour à la maison
        else:
            lat, lon = float(lieu["lat"]), float(lieu["lon"])
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("coordonnées invalides")
            out["lieu"] = {"nom": str(lieu.get("nom") or "Lieu choisi")[:80], "lat": lat, "lon": lon}
    return out


def save_settings(data: dict) -> dict:
    current = read_json(SETTINGS_FILE, {})
    current.update(clean_settings(data))
    write_json(SETTINGS_FILE, current)
    return current


def masked_reason(ev: dict, cfg: dict) -> str:
    """Pourquoi une sortie est masquée par les réglages ('' si elle est affichée)."""
    if ev["uid"] in (cfg.get("sorties_masquees") or {}):
        return "masquée"
    excl = set(cfg.get("categories_exclues") or [])
    cats = ev.get("categories") or ["Autre"]
    if excl and all(c in excl for c in cats):
        return "catégorie"
    title = norm_title(ev["titre"])
    for mot in cfg.get("mots_exclus") or []:
        if mot and norm_title(mot) in title:
            return f"mot « {mot} »"
    return ""


def shown_events(cfg: dict | None = None) -> list:
    """Sorties à publier (calendrier HA, capteur, carte HA) : sans celles masquées."""
    cfg = cfg or load_options()
    with LOCK:
        events = list(STATE["events"])
    events = [e for e in events if not masked_reason(e, cfg)]
    if not cfg.get("concerts_dans_ha", False):
        # les concerts des grandes salles (JamBase, Ticketmaster) restent dans l'app et dans
        # concerts.ics ; dans Home Assistant, seulement ceux mis en favori
        favs = load_favoris()
        events = [e for e in events if e["source"] not in CONCERT_SOURCES or e["uid"] in favs]
    return events


CONCERT_SOURCES = ("JamBase", "Ticketmaster")


def search_communes(q: str) -> list:
    """Recherche de commune (API Découpage administratif, geo.api.gouv.fr, Licence Ouverte)."""
    q = q.strip()
    if len(q) < 2:
        return []
    params = {"fields": "nom,centre,codesPostaux,codeDepartement", "limit": "8", "boost": "population"}
    if re.fullmatch(r"\d{5}", q):
        params["codePostal"] = q
    else:
        params["nom"] = q
    data = http_json("https://geo.api.gouv.fr/communes?" + urllib.parse.urlencode(params), timeout=15)
    out = []
    for c in data or []:
        coords = (c.get("centre") or {}).get("coordinates") or []
        if len(coords) != 2:
            continue
        cps = c.get("codesPostaux") or []
        out.append({"nom": c.get("nom"), "cp": cps[0] if cps else "", "dep": c.get("codeDepartement", ""),
                    "lat": coords[1], "lon": coords[0]})
    return out


def ha_api(path: str, data: dict | None = None, method: str | None = None):
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        # s6-overlay ne transmet pas toujours l'environnement du conteneur au processus
        try:
            with open("/run/s6/container_environment/SUPERVISOR_TOKEN", encoding="utf-8") as fh:
                token = fh.read().strip()
        except OSError:
            token = None
    if not token:
        log("jeton Supervisor introuvable : pas d'accès à Home Assistant")
        return None
    return http_json(f"http://supervisor/core/api{path}",
                     headers={"Authorization": f"Bearer {token}"}, data=data, method=method)


HOME: dict = {}


def home_position(cfg) -> tuple[float, float]:
    if cfg.get("latitude") is not None and cfg.get("longitude") is not None:
        return float(cfg["latitude"]), float(cfg["longitude"])
    conf = None
    try:
        conf = ha_api("/config")
    except Exception as err:
        log(f"position de la maison non lue : {err}")
    if conf:
        HOME.update(lat=float(conf["latitude"]), lon=float(conf["longitude"]),
                    nom=conf.get("location_name") or "Maison")
        return HOME["lat"], HOME["lon"]
    if HOME:
        return HOME["lat"], HOME["lon"]
    raise RuntimeError("position de la maison inconnue (renseigner latitude/longitude)")


def search_position(cfg) -> dict:
    """Centre de la recherche : lieu choisi dans les Réglages, sinon la maison."""
    lieu = cfg.get("lieu")
    if lieu and lieu.get("lat") is not None:
        return {"nom": lieu.get("nom") or "Lieu choisi", "lat": float(lieu["lat"]),
                "lon": float(lieu["lon"]), "maison": False}
    lat, lon = home_position(cfg)
    return {"nom": "la maison", "lat": lat, "lon": lon, "maison": True}


def event_day(ev, key) -> dt.date:
    return dt.date.fromisoformat(ev[key][:10])


def dedupe(events: list) -> list:
    seen, out = {}, []
    for ev in sorted(events, key=lambda e: (e["debut"], e["source"] != "DATAtourisme")):
        k = (norm_title(ev["titre"]), ev["debut"][:10])
        if k in seen:
            kept = seen[k]
            for field in ("url", "lieu", "commune", "description", "image", "artistes", "billetterie", "prix"):
                if not kept.get(field) and ev.get(field):
                    kept[field] = ev[field]
            continue
        seen[k] = ev
        out.append(ev)
    return out


def refresh() -> None:
    cfg = load_options()
    today = dt.datetime.now(TZ).date()
    stop = today + dt.timedelta(days=int(cfg.get("jours", 60)))
    pos = search_position(cfg)
    lat, lon = pos["lat"], pos["lon"]
    rayon = float(cfg.get("rayon_km", 25))
    log(f"recherche autour de {pos['nom']} ({lat:.4f}, {lon:.4f}), {rayon:g} km, {cfg.get('jours')} jours")

    jobs = []
    if cfg.get("datatourisme_api_key"):
        jobs.append(("DATAtourisme", lambda: src_datatourisme(cfg, lat, lon, today, stop)))
    if cfg.get("jambase_api_key") and cfg.get("jambase", True):
        jobs.append(("JamBase", lambda: src_jambase(cfg, lat, lon, today, stop)))
    if cfg.get("ticketmaster_api_key") and cfg.get("ticketmaster", True):
        jobs.append(("Ticketmaster", lambda: src_ticketmaster(cfg, lat, lon, today, stop)))
    if cfg.get("mobilizon", True):
        jobs.append(("Mobilizon", lambda: src_mobilizon(cfg, lat, lon, today, stop)))
    if cfg.get("musees_isere"):
        jobs.append(("Musées de l'Isère", lambda: src_musees_isere(cfg, lat, lon, today, stop)))
    for u in cfg.get("ics_urls") or []:
        jobs.append((f"ICS {u}", lambda u=u: src_ics(u, today, stop)))

    events, errors, sources = [], [], {}
    for name, job in jobs:
        try:
            got = job()
            kept = []
            for ev in got:
                if ev["lat"] is not None and ev["lon"] is not None:
                    d = distance_km(lat, lon, float(ev["lat"]), float(ev["lon"]))
                    ev["distance_km"] = round(d, 1)
                    limit = max(rayon, float(cfg.get("rayon_concerts_km") or 0)) \
                        if name in ("JamBase", "Ticketmaster") else rayon
                    if d > limit and not name.startswith("ICS"):
                        continue
                kept.append(ev)
            events.extend(kept)
            sources[name] = len(kept)
            log(f"{name} : {len(kept)} événement(s)")
        except Exception as err:  # une source en panne ne bloque pas les autres
            errors.append(f"{name} : {err}")
            log(f"{name} : ERREUR {err}")
            traceback.print_exc()

    if not cfg.get("datatourisme_api_key"):
        errors.append("DATAtourisme : clé API non renseignée (onglet Configuration de l'app)")

    festivals = []
    if cfg.get("festivals", True):
        try:
            festivals = src_festivals(lat, lon, rayon)
            log(f"Festivals (ministère de la Culture) : {len(festivals)}")
        except Exception as err:
            errors.append(f"Festivals : {err}")
            log(f"Festivals : ERREUR {err}")

    events = dedupe(events)
    for ev in events:
        categorize(ev)
    # fiches d'artistes déjà connues tout de suite, recherches nouvelles après publication
    try:
        enrich_artists(events, cfg, cache_only=True)
    except Exception as err:
        log(f"fiches artistes : ERREUR {err}")
    with LOCK:
        STATE.update(events=events, updated=dt.datetime.now(TZ).isoformat(timespec="seconds"),
                     errors=errors, sources=sources, festivals=festivals,
                     lieu={**pos, "rayon_km": rayon, "jours": int(cfg.get("jours", 60))})
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as fh:
            json.dump(STATE, fh, ensure_ascii=False)
    except OSError as err:
        log(f"cache non écrit : {err}")
    log(f"{len(events)} événement(s) au total")
    push_sensor()
    push_geo_locations()
    try:
        if enrich_artists(events, cfg):
            with LOCK:
                STATE["events"] = events
            write_json(CACHE_FILE, STATE)
    except Exception as err:
        log(f"fiches artistes : ERREUR {err}")


# --------------------------------------------------------------------------
# Favoris (partagés par toute la maison, conservés même si la source retire la fiche)
# --------------------------------------------------------------------------

FAV_LOCK = threading.Lock()


def load_favoris() -> dict:
    return read_json(FAVORIS_FILE, {})


def set_favori(uid: str, on: bool) -> dict:
    with FAV_LOCK:
        favs = load_favoris()
        if on:
            with LOCK:
                ev = next((e for e in STATE["events"] if e["uid"] == uid), None)
            if ev is None:
                raise KeyError(uid)
            favs[uid] = ev
        else:
            favs.pop(uid, None)
        # on oublie les favoris passés depuis plus de 7 jours
        limit = dt.datetime.now(TZ).date() - dt.timedelta(days=7)
        favs = {k: v for k, v in favs.items() if event_day(v, "fin") >= limit}
        write_json(FAVORIS_FILE, favs)
    push_sensor()
    return favs


def favoris_events() -> list:
    """Favoris avec les données les plus récentes de la source quand la fiche existe encore."""
    favs = load_favoris()
    with LOCK:
        live = {e["uid"]: e for e in STATE["events"] if e["uid"] in favs}
    return [live.get(uid, ev) for uid, ev in favs.items()]


def push_sensor() -> None:
    events = shown_events()
    with LOCK:
        updated, errors = STATE["updated"], list(STATE["errors"])
        lieu = STATE.get("lieu") or {}
    today = dt.datetime.now(TZ).date()
    upcoming = [e for e in events if event_day(e, "fin") >= today]
    week = [e for e in upcoming if event_day(e, "debut") <= today + dt.timedelta(days=7)]
    favs = load_favoris()

    def light_event(e: dict) -> dict:
        return {k: e[k] for k in ("titre", "debut", "fin", "journee", "commune", "lieu", "url", "source")} | {
            "distance_km": e.get("distance_km"), "uid": e["uid"], "image": e.get("image") or "",
            "categories": (e.get("categories") or [])[:2], "gratuit": bool(e.get("gratuit")),
            "favori": e["uid"] in favs, "lien": e.get("billetterie") or e.get("url") or e.get("fiche") or "",
            "artiste": next((a.get("nom") for a in e.get("artistes") or [] if a.get("nom")), ""),
        }

    later = [e for e in upcoming if today + dt.timedelta(days=7) < event_day(e, "debut") <= today + dt.timedelta(days=14)]
    light = [light_event(e) for e in (week + later)[:40]]
    # les attributs d'état doivent rester sous 16 ko (sinon le recorder ne les garde pas)
    while light and len(json.dumps(light, ensure_ascii=False).encode()) > 12000:
        light.pop()
    try:
        ha_api(f"/states/{SENSOR}", data={
            "state": len(week),
            "attributes": {
                "friendly_name": "Sorties dans les 7 jours",
                "icon": "mdi:calendar-star",
                "unit_of_measurement": "événements",
                "evenements": light,
                "total": len(upcoming),
                "periode": f"14 prochains jours ({len(light)} au plus)",
                "panneau": "/4d5ff05d_agenda_local",
                "mise_a_jour": updated,
                "erreurs": errors,
                "lieu": lieu.get("nom"),
                "rayon_km": lieu.get("rayon_km"),
                "favoris": [{k: e[k] for k in ("titre", "debut", "fin", "journee", "commune", "url")}
                            for e in sorted(favoris_events(), key=lambda e: e["debut"])
                            if event_day(e, "fin") >= today][:20],
                "attribution": "DATAtourisme (Licence Ouverte 2.0), Mobilizon, JamBase, Ticketmaster, Deezer, Wikipédia",
            },
        })
    except Exception as err:
        log(f"capteur non publié : {err}")


def push_geo_locations() -> None:
    """Publie les prochaines sorties en entités geo_location.* pour les cartes de Home Assistant.

    Carte HA :  type: map / geo_location_sources: [agenda_local]
    """
    cfg = load_options()
    old = set(read_json(GEO_FILE, []))
    new = {}
    if cfg.get("carte_ha", True):
        today = dt.datetime.now(TZ).date()
        horizon = today + dt.timedelta(days=int(cfg.get("carte_ha_jours", 14)))
        events = [e for e in shown_events(cfg) if e["lat"] is not None
                  and event_day(e, "fin") >= today and event_day(e, "debut") <= horizon]
        favs = load_favoris()
        events.sort(key=lambda e: e["debut"])
        for ev in events[:GEO_MAX]:
            eid = "geo_location.sortie_" + hashlib.sha1(ev["uid"].encode()).hexdigest()[:10]
            d = dt.date.fromisoformat(ev["debut"][:10])
            quand = f"{d:%d/%m}" + ("" if ev["journee"] else " " + ev["debut"][11:16].replace(":", "h"))
            new[eid] = {
                "state": ev.get("distance_km") if ev.get("distance_km") is not None else 0,
                "attributes": {
                    "friendly_name": f"{ev['titre']} ({quand})",
                    "latitude": float(ev["lat"]),
                    "longitude": float(ev["lon"]),
                    "source": GEO_SOURCE,
                    "unit_of_measurement": "km",
                    "icon": "mdi:star" if ev["uid"] in favs else "mdi:calendar-star",
                    "debut": ev["debut"], "fin": ev["fin"],
                    "commune": ev["commune"], "lieu": ev["lieu"],
                    "categories": ev.get("categories", []),
                    "url": ev["url"] or ev.get("fiche", ""),
                    "favori": ev["uid"] in favs,
                },
            }
    published = set()
    for eid, body in new.items():
        try:
            ha_api(f"/states/{eid}", data=body)
            published.add(eid)
        except Exception as err:
            log(f"{eid} non publié : {err}")
            break
    for eid in old - published:
        try:
            ha_api(f"/states/{eid}", method="DELETE")
        except Exception as err:
            if "404" not in str(err):
                log(f"{eid} non retiré : {err}")
    try:
        write_json(GEO_FILE, sorted(published))
    except OSError as err:
        log(f"liste geo_location non écrite : {err}")
    if new or old:
        log(f"carte HA : {len(published)} sortie(s) publiée(s), {len(old - published)} retirée(s)")


# --------------------------------------------------------------------------
# Sortie iCalendar et page web
# --------------------------------------------------------------------------

def ics_escape(s: str) -> str:
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n")
    s = "".join(c for c in s if c == "\n" or c == "\t" or ord(c) >= 32)
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line: str) -> str:
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, cur = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(cur) + len(b) > (75 if not parts else 74):
            parts.append(cur.decode("utf-8"))
            cur = b""
        cur += b
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


def build_ics(only_uid: str | None = None, favoris: bool = False, concerts: bool = False) -> str:
    if favoris:
        events = favoris_events()
    elif concerts:
        cfg = load_options()
        with LOCK:
            events = [e for e in STATE["events"] if e["source"] in CONCERT_SOURCES and not masked_reason(e, cfg)]
    else:
        if only_uid:
            with LOCK:
                events = [e for e in STATE["events"] if e["uid"] == only_uid]
        else:
            events = shown_events()
        if only_uid and not events:
            events = [e for e in favoris_events() if e["uid"] == only_uid]
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = "Mes sorties favorites" if favoris else "Concerts" if concerts else "Sorties autour de chez moi"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//agenda-local//Home Assistant//FR",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{name}"]
    for ev in events:
        lines += ["BEGIN:VEVENT", f"UID:{ev['uid']}", f"DTSTAMP:{stamp}"]
        if ev["journee"]:
            d1 = dt.date.fromisoformat(ev["debut"][:10])
            d2 = dt.date.fromisoformat(ev["fin"][:10]) + dt.timedelta(days=1)
            lines += [f"DTSTART;VALUE=DATE:{d1:%Y%m%d}", f"DTEND;VALUE=DATE:{d2:%Y%m%d}"]
        else:
            s = dt.datetime.fromisoformat(ev["debut"]).astimezone(dt.timezone.utc)
            e = dt.datetime.fromisoformat(ev["fin"]).astimezone(dt.timezone.utc)
            lines += [f"DTSTART:{s:%Y%m%dT%H%M%SZ}", f"DTEND:{e:%Y%m%dT%H%M%SZ}"]
        lines.append(f"SUMMARY:{ics_escape(ev['titre'])}")
        where = ", ".join(x for x in (ev["lieu"], ev["commune"]) if x)
        if where:
            lines.append(f"LOCATION:{ics_escape(where)}")
        desc = ev["description"]
        extra = []
        if ev.get("prix"):
            extra.append("Tarifs : " + " ; ".join(ev["prix"]))
        elif ev.get("gratuit"):
            extra.append("Gratuit")
        if ev.get("telephone"):
            extra.append(f"Tél. : {ev['telephone']}")
        if extra:
            desc = f"{desc}\n\n" + "\n".join(extra) if desc else "\n".join(extra)
        if ev["url"]:
            desc = f"{desc}\n\n{ev['url']}".strip()
            lines.append(f"URL:{ev['url']}")
        if desc:
            lines.append(f"DESCRIPTION:{ics_escape(desc)}")
        lines += [f"CATEGORIES:{ics_escape(ev['source'])}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(ics_fold(line) for line in lines) + "\r\n"


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body: str, ctype: str):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n or n > 100_000:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8") or "{}")

    def _static(self, rel: str) -> bool:
        """Fichiers de www/leaflet (carte). Pas de remontée de dossier possible."""
        full = os.path.realpath(os.path.join(WWW_DIR, rel))
        if not full.startswith(os.path.join(WWW_DIR, "leaflet") + os.sep) or not os.path.isfile(full):
            return False
        ctype = {".js": "application/javascript", ".css": "text/css", ".png": "image/png"}.get(
            os.path.splitext(full)[1], "application/octet-stream")
        with open(full, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(data)
        return True

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        full_path = parsed.path.lstrip("/")
        path = parsed.path.rstrip("/").rsplit("/", 1)[-1]
        query = urllib.parse.parse_qs(parsed.query)
        if "leaflet/" in full_path and self._static(full_path[full_path.index("leaflet/"):]):
            return
        if path in ("", "index.html"):
            with open(INDEX_FILE, encoding="utf-8") as fh:
                self._send(200, fh.read(), "text/html; charset=utf-8")
        elif path == "agenda.ics":
            self._send(200, build_ics(), "text/calendar; charset=utf-8")
        elif path == "concerts.ics":
            self._send(200, build_ics(concerts=True), "text/calendar; charset=utf-8")
        elif path == "favoris.ics":
            self._send(200, build_ics(favoris=True), "text/calendar; charset=utf-8")
        elif path == "favoris":
            self._json(200, sorted(load_favoris().keys()))
        elif path == "settings":
            cfg = load_options()
            try:
                maison = dict(zip(("lat", "lon"), home_position(cfg)))
            except Exception:
                maison = None
            self._json(200, {
                "rayon_km": cfg["rayon_km"], "rayon_concerts_km": cfg.get("rayon_concerts_km", 50), "jours": cfg["jours"], "lieu": cfg.get("lieu"),
                "maison": maison, "marches_hebdomadaires": cfg["marches_hebdomadaires"],
                "mobilizon": cfg["mobilizon"], "musees_isere": cfg["musees_isere"],
                "festivals": cfg["festivals"], "ics_urls": cfg.get("ics_urls") or [],
                "carte_ha": cfg["carte_ha"], "carte_ha_jours": cfg["carte_ha_jours"],
                "datatourisme": bool(cfg.get("datatourisme_api_key")),
                "ticketmaster_cle": bool(cfg.get("ticketmaster_api_key")),
                "jambase_cle": bool(cfg.get("jambase_api_key")), "jambase": cfg.get("jambase", True),
                "concerts_dans_ha": cfg.get("concerts_dans_ha", False),
                "jambase_appels": jambase_quota() if cfg.get("jambase_api_key") else 0,
                "ticketmaster": cfg.get("ticketmaster", True), "fiches_artistes": cfg.get("fiches_artistes", True),
                "mobilizon_instance": cfg.get("mobilizon_instance"),
                "categories_exclues": cfg.get("categories_exclues") or [],
                "mots_exclus": cfg.get("mots_exclus") or [],
                "sorties_masquees": cfg.get("sorties_masquees") or {},
            })
        elif path == "extraits":
            try:
                self._json(200, deezer_top(int(query.get("id", ["0"])[0])))
            except Exception as err:
                self._json(502, {"erreur": f"extraits indisponibles : {err}"})
        elif path == "communes":
            try:
                self._json(200, search_communes(query.get("q", [""])[0]))
            except Exception as err:
                self._json(502, {"erreur": f"recherche de commune impossible : {err}"})
        elif path == "event.ics":
            uid = query.get("uid", [""])[0]
            body = build_ics(uid)
            if "BEGIN:VEVENT" not in body:
                self._send(404, "événement introuvable", "text/plain; charset=utf-8")
                return
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="sortie.ics"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif path == "events.json":
            cfg = load_options()
            with LOCK:
                data = dict(STATE)
                data["events"] = [dict(e, masque=masked_reason(e, cfg)) for e in STATE["events"]]
                body = json.dumps(data, ensure_ascii=False)
            self._send(200, body, "application/json; charset=utf-8")
        elif path == "refresh":
            threading.Thread(target=safe_refresh, daemon=True).start()
            self._send(200, '<meta http-equiv="refresh" content="20;url=./">Actualisation lancée…',
                       "text/html; charset=utf-8")
        else:
            self._send(404, "introuvable", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/").rsplit("/", 1)[-1]
        if path == "refresh":
            threading.Thread(target=safe_refresh, daemon=True).start()
            self._send(202, '{"ok": true}', "application/json")
        elif path == "settings":
            try:
                saved = save_settings(self._body())
            except (ValueError, TypeError, KeyError) as err:
                self._json(400, {"erreur": f"réglage invalide : {err}"})
                return
            log(f"réglages enregistrés : {json.dumps(saved, ensure_ascii=False)[:500]}")
            if self.headers.get("X-Sans-Actualisation"):
                # filtres d'affichage seulement : pas besoin de réinterroger les sources
                threading.Thread(target=lambda: (push_sensor(), push_geo_locations()), daemon=True).start()
            else:
                threading.Thread(target=safe_refresh, daemon=True).start()
            self._json(202, {"ok": True})
        elif path == "favoris":
            try:
                body = self._body()
                favs = set_favori(str(body["uid"]), bool(body.get("on", True)))
            except KeyError:
                self._json(404, {"erreur": "sortie introuvable"})
                return
            threading.Thread(target=push_geo_locations, daemon=True).start()
            self._json(200, sorted(favs.keys()))
        else:
            self._send(404, "introuvable", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        pass


def safe_refresh():
    try:
        refresh()
    except Exception as err:
        log(f"actualisation impossible : {err}")
        traceback.print_exc()
        with LOCK:
            STATE["errors"] = [f"actualisation impossible : {err}"]


def scheduler():
    last_day = None
    while True:
        now = dt.datetime.now(TZ)
        hour = int(load_options().get("heure_mise_a_jour", 4))
        if now.hour == hour and last_day != now.date():
            last_day = now.date()
            safe_refresh()
        elif now.minute % 30 == 0:
            push_sensor()  # republie après un redémarrage de Home Assistant
            push_geo_locations()
        time.sleep(60)


def main():
    try:
        with open(CACHE_FILE, encoding="utf-8") as fh:
            STATE.update(json.load(fh))
        log(f"cache chargé : {len(STATE['events'])} événement(s)")
    except (OSError, ValueError):
        pass
    threading.Thread(target=safe_refresh, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    log(f"serveur sur le port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
