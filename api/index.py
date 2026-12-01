# Fonction en ligne (Vercel) : reçoit le lien d'un reel Instagram et
# renvoie le nom, l'adresse et le lien Google Maps de l'établissement.
# Ce fichier sert aussi la page web : sans paramètre « lien », il renvoie
# la page ; avec « ?lien=... », il renvoie le résultat de la recherche.
#
# La clé ProfileQuery n'est pas écrite ici : elle est enregistrée dans
# Vercel (Settings → Environment Variables → PROFILEQUERY_API_KEY),
# pour que personne ne puisse la voir.

import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, urlparse

import requests


#1 Paramètres

API_KEY = os.environ.get("PROFILEQUERY_API_KEY", "")


#2 Récupération du reel (API ProfileQuery)

def recuperer_publication(lien):
    """Interroge l'API ProfileQuery et renvoie les données du reel."""
    reponse = requests.get(
        "https://api.profilequery.com/v1/post",
        headers={"Authorization": f"Bearer {API_KEY}"},
        params={"post": lien},
        timeout=60,
    )
    reponse.raise_for_status()
    return reponse.json().get("data") or {}


#3 Extraction des informations dans la légende

def extraire_infos(texte):
    """Cherche le nom, l'adresse, le code postal et la ville dans la légende."""
    code_postal = ville = adresse = nom = None

    # Code postal + ville : '75011 Paris'
    m = re.search(r"\b(\d{5})\s+([A-Za-zÀ-ÿ' -]+)", texte)
    if m:
        code_postal = m.group(1)
        ville = re.sub(r"\s+France.*$", "", m.group(2), flags=re.I).strip(" -")

    # Adresse : '12 rue Oberkampf'
    m = re.search(r"\b\d+\s*(?:bis|ter)?\s+(?:rue|avenue|boulevard|bd|place|quai"
                  r"|chemin|allée|impasse|cours|route)\b[^,\n\d]*", texte, flags=re.I)
    if m:
        adresse = m.group(0).strip()

    # Nom : le texte après 📍, sinon la ligne au-dessus du code postal
    m = re.search(r"📍\s*([^,\n]+)", texte)
    if m:
        nom = m.group(1).strip()
    elif code_postal:
        lignes = [l.strip() for l in texte.splitlines() if l.strip()]
        for i, ligne in enumerate(lignes):
            if code_postal in ligne:
                debut = ligne.split(",")[0]
                if code_postal not in debut and not debut[0].isdigit():
                    nom = debut              # 'Chez Max, 12 rue X, 75011 Paris'
                else:
                    # nom sur une ligne au-dessus, en sautant celles de l'adresse
                    nom = next((l for l in reversed(lignes[:i]) if not l[0].isdigit()), None)
                break

    return nom, adresse, code_postal, ville


#4 Géocodage (Nominatim)

def geocoder(nom, adresse, code_postal, ville):
    """Complète l'adresse avec OpenStreetMap (Nominatim).
    Si la recherche avec le nom échoue, on réessaie avec l'adresse seule."""
    essais = [(nom, adresse, code_postal, ville)]
    if nom and adresse:
        essais.append((adresse, code_postal, ville))

    for i, morceaux in enumerate(essais):
        if i > 0:
            time.sleep(1)  # Nominatim : 1 requête par seconde maximum
        reponse = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": ", ".join(x for x in morceaux if x), "format": "jsonv2",
                    "limit": 1, "countrycodes": "fr", "addressdetails": 1},
            headers={"User-Agent": "ProjetUniversitaire-Geolocalisation/1.0"},
            timeout=30,
        )
        resultats = reponse.json()
        if resultats:
            a = resultats[0].get("address", {})
            return {
                "adresse": " ".join(x for x in (a.get("house_number"), a.get("road")) if x) or None,
                "code_postal": a.get("postcode"),
                "ville": a.get("city") or a.get("town") or a.get("village"),
            }
    return {}


#5 Traitement d'un reel

def traiter_reel(lien):
    """Renvoie ce que la page doit afficher pour ce reel."""
    lien = lien.strip().split("?")[0]
    if "instagram.com/" not in lien:
        return {"message": "Ce n'est pas un lien Instagram."}

    try:
        publication = recuperer_publication(lien)
        texte = (publication.get("caption") or "") + "\n" + (publication.get("description") or "")

        # Localisation ajoutée au reel, si elle existe
        lieu = publication.get("location") or {}
        nom = lieu.get("name")
        adresse = lieu.get("address")
        ville = lieu.get("city")
        code_postal = lieu.get("zip")

        # Compléments trouvés dans la légende
        n, a, cp, v = extraire_infos(texte)
        nom, adresse, code_postal, ville = nom or n, adresse or a, code_postal or cp, ville or v

        # S'il manque une partie de l'adresse, on la cherche dans OpenStreetMap
        if not (adresse and code_postal and ville) and (nom or adresse) and (ville or code_postal):
            geo = geocoder(nom, adresse, code_postal, ville)
            adresse = adresse or geo.get("adresse")
            code_postal = code_postal or geo.get("code_postal")
            ville = ville or geo.get("ville")

    except Exception as erreur:
        return {"message": f"Erreur : {erreur}"}

    if not nom:
        return {"message": "Aucun établissement trouvé dans ce reel."}

    # Lien Google Maps : recherche du nom + adresse de l'établissement
    recherche = ", ".join(x for x in (nom, adresse, code_postal, ville) if x)
    return {
        "nom": nom,
        "adresse": " ".join(x for x in (adresse, code_postal, ville) if x),
        "google_maps": "https://www.google.com/maps/search/?api=1&query=" + quote(recherche),
    }


#6 Page web

PAGE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Retrouver un établissement</title>
<style>
  body { font-family: Segoe UI, Arial, sans-serif; background: #f4f5f7; margin: 0;
         min-height: 100vh; display: flex; align-items: center; justify-content: center; }
  .carte { background: white; padding: 40px; border-radius: 12px; width: 600px;
           box-shadow: 0 4px 20px rgba(0,0,0,.08); text-align: center; }
  h1 { font-size: 22px; margin: 0 0 24px; color: #222; }
  form { display: flex; gap: 8px; }
  input { flex: 1; padding: 12px 14px; font-size: 15px; border: 1px solid #ccc; border-radius: 8px; }
  button { padding: 12px 20px; font-size: 15px; border: 0; border-radius: 8px;
           background: #1a73e8; color: white; cursor: pointer; }
  button:disabled { background: #9bbdf0; cursor: wait; }
  .fond { display: none; position: fixed; inset: 0; background: rgba(0,0,0,.4);
          align-items: center; justify-content: center; }
  .fenetre { background: white; padding: 28px; border-radius: 12px; width: 420px; text-align: center; }
  .fenetre h2 { margin: 0 0 8px; font-size: 20px; }
  .fenetre p { color: #555; margin: 6px 0; }
  .fenetre a.maps { display: inline-block; margin: 16px 0 8px; padding: 10px 18px;
                    background: #34a853; color: white; border-radius: 8px; text-decoration: none; }
  .fermer { background: #eee; color: #333; margin-top: 8px; }
</style>
</head>
<body>
  <div class="carte">
    <h1>Retrouver l'établissement d'un reel Instagram</h1>
    <form id="formulaire">
      <input id="lien" placeholder="Collez le lien du reel ici" required>
      <button id="bouton">Rechercher</button>
    </form>
  </div>

  <div class="fond" id="fond">
    <div class="fenetre">
      <h2 id="nom"></h2>
      <p id="adresse"></p>
      <a class="maps" id="maps" target="_blank">Ouvrir dans Google Maps</a>
      <p id="message"></p>
      <button class="fermer" onclick="fermer()">Fermer</button>
    </div>
  </div>

<script>
  const formulaire = document.getElementById("formulaire");
  const bouton = document.getElementById("bouton");

  formulaire.addEventListener("submit", async (e) => {
    e.preventDefault();
    bouton.disabled = true;
    bouton.textContent = "Recherche…";
    try {
      const lien = document.getElementById("lien").value;
      const reponse = await fetch("/api?lien=" + encodeURIComponent(lien));
      afficher(await reponse.json());
    } catch (erreur) {
      afficher({ message: "Le service ne répond pas, réessayez dans un instant." });
    }
    bouton.disabled = false;
    bouton.textContent = "Rechercher";
  });

  function afficher(r) {
    document.getElementById("nom").textContent = r.nom || "Pas de résultat";
    document.getElementById("adresse").textContent = r.adresse || "";
    document.getElementById("message").textContent = r.message || "";
    const maps = document.getElementById("maps");
    if (r.google_maps && r.google_maps.startsWith("https://www.google.com/maps/")) {
      maps.href = r.google_maps;
      maps.style.display = "inline-block";
    } else {
      maps.style.display = "none";
    }
    document.getElementById("fond").style.display = "flex";
  }

  function fermer() {
    document.getElementById("fond").style.display = "none";
    document.getElementById("lien").value = "";
    document.getElementById("lien").focus();
  }
</script>
</body>
</html>"""


#7 Réponse au navigateur

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parametres = parse_qs(urlparse(self.path).query)
        if "lien" in parametres:
            # Recherche lancée depuis la page
            contenu = json.dumps(traiter_reel(parametres["lien"][0]))
            type_contenu = "application/json"
        else:
            # Ouverture du site : on renvoie la page
            contenu = PAGE
            type_contenu = "text/html"

        donnees = contenu.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", type_contenu + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(donnees)
