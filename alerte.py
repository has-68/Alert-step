import json, os, time, urllib.request, urllib.parse
from websocket import create_connection  # paquet websocket-client

# noms tels qu'affichés dans MT5 (mettez # devant pour en retirer un)
MARCHES = [
    "Step Index 100",
    "High Frequency Vol 10 Index",
    "High Frequency Vol 25 Index",
    "High Frequency Vol 50 Index",
    "High Frequency Vol 75 Index",
    "High Frequency Vol 100 Index",
]
RAPIDE, LENTE = 9, 10   # violet et jaune
TENDANCE = 100          # ligne blanche
DUREE = 900             # bougies de 15 minutes
ETAT = "etat.txt"

def demander(requete):
    ws = create_connection("wss://api.derivws.com/trading/v1/options/ws/public", timeout=30)
    ws.send(json.dumps(requete))
    r = json.loads(ws.recv())
    ws.close()
    if "error" in r:
        raise RuntimeError(r["error"]["message"])
    return r

def codes():
    res = {}
    for x in demander({"active_symbols": "brief"})["active_symbols"]:
        nom = x.get("underlying_symbol_name") or x.get("display_name")
        res[nom] = x.get("underlying_symbol") or x.get("symbol")
    return res

def bougies(symbole):
    r = demander({"ticks_history": symbole, "style": "candles",
                  "granularity": DUREE, "count": 1000, "end": "latest"})
    # on garde seulement les bougies terminées
    return [c for c in r["candles"] if int(c["epoch"]) + DUREE <= time.time()]

def ema(valeurs, periode):
    k = 2 / (periode + 1)
    res = [valeurs[0]]
    for v in valeurs[1:]:
        res.append(v * k + res[-1] * (1 - k))
    return res

def telegram(texte):
    url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_TOKEN']}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": os.environ["CHAT_ID"], "text": texte}).encode()
    urllib.request.urlopen(url, data, timeout=30)

def signaux(b, prix):
    """La blanche est croisée par les deux autres, puis bougie de confirmation."""
    r, l, t = ema(prix, RAPIDE), ema(prix, LENTE), ema(prix, TENDANCE)
    res, cote = [], 0
    for i in range(len(prix)):
        if min(r[i], l[i]) > t[i]:
            nouveau = 1
        elif max(r[i], l[i]) < t[i]:
            nouveau = -1
        else:
            continue          # la blanche est entre les deux : on attend
        if cote and nouveau != cote:
            sens = "HAUSSIER" if nouveau == 1 else "BAISSIER"
            res.append((i, "croisement", sens))
            j = i + 1
            if j < len(prix):
                ouverture = float(b[j]["open"])
                if nouveau == 1 and prix[j] > ouverture and prix[j] > max(r[j], l[j], t[j]):
                    res.append((j, "confirmation", "ACHAT (BUY)"))
                if nouveau == -1 and prix[j] < ouverture and prix[j] < min(r[j], l[j], t[j]):
                    res.append((j, "confirmation", "VENTE (SELL)"))
        cote = nouveau
    return res

def analyser(symbole, nom, etat):
    b = bougies(symbole)
    prix = [float(c["close"]) for c in b]
    for i, genre, sens in signaux(b, prix):
        epoch = int(b[i]["epoch"])
        # signaux récents (1 heure) et pas encore envoyés
        if i >= len(b) - 4 and epoch > etat.get(symbole + genre, 0):
            heure = time.strftime("%H:%M", time.gmtime(epoch + DUREE + 3600))
            if genre == "croisement":
                titre = f"Croisement {sens} avec l'EMA {TENDANCE}, attendez la confirmation"
            else:
                titre = f"CONFIRMÉ : {sens}"
            telegram(f"{nom} M15 : {titre}. {heure} (UTC+1), prix {prix[i]}.")
            etat[symbole + genre] = epoch
            json.dump(etat, open(ETAT, "w"))

def main():
    test = os.environ.get("TEST") == "workflow_dispatch"
    etat = json.load(open(ETAT)) if os.path.exists(ETAT) else {}
    disponibles = codes()
    bilan = []
    for nom in MARCHES:
        try:
            if nom not in disponibles:
                raise RuntimeError("introuvable")
            analyser(disponibles[nom], nom, etat)
            if test:
                bilan.append(f"OK {nom} : {bougies(disponibles[nom])[-1]['close']}")
        except Exception as erreur:
            print(nom, ":", erreur)
            bilan.append(f"ERREUR {nom} : {erreur}")
    if test:
        texte = "Test.\n" + "\n".join(bilan)
        if any(x.startswith("ERREUR") for x in bilan):
            texte += "\nDisponibles : " + ", ".join(
                n for n in disponibles if "Vol" in n or "Step" in n)
        telegram(texte[:4000])

if __name__ == "__main__":
    main()
