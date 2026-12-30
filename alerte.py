import json, os, time, urllib.request, urllib.parse
from websocket import create_connection  # paquet websocket-client

# noms tels qu'affichés dans MT5 (mettez # devant pour en retirer un)
MARCHES = [
    "Step Index 100",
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
    return r["candles"]   # la dernière bougie est encore en cours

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

def analyser(symbole, nom, etat):
    b = bougies(symbole)
    prix = [float(c["close"]) for c in b]
    r, l, t = ema(prix, RAPIDE), ema(prix, LENTE), ema(prix, TENDANCE)
    # seulement la bougie en cours et la précédente : pas de vieux signaux
    for i in (len(b) - 2, len(b) - 1):
        if r[i-1] <= t[i-1] and r[i] > t[i]:
            sens = "HAUSSIER (vers le haut)"
        elif r[i-1] >= t[i-1] and r[i] < t[i]:
            sens = "BAISSIER (vers le bas)"
        else:
            continue
        # la violette doit être encore du même côté maintenant
        if (r[-1] > t[-1]) != (r[i] > t[i]):
            continue
        epoch = int(b[i]["epoch"])
        if epoch <= etat.get(symbole, 0):
            continue
        debut = time.strftime("%H:%M", time.gmtime(epoch))
        telegram(f"{nom} M15 : la violette croise la blanche, {sens}.\n"
                 f"Bougie de {debut} (heure MT5 si GMT). Prix {prix[-1]}\n"
                 f"Violette {r[-1]:.2f} | Jaune {l[-1]:.2f} | Blanche {t[-1]:.2f}")
        etat[symbole] = epoch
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
