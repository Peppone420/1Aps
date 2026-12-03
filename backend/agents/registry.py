"""APS agent catalog. Only lifecycle=managed modules run in the central cycle."""
AGENT_CATALOG = [
{"name":"market","label":"Market Intelligence","group":"revenue","kind":"agent","lifecycle":"managed","purpose":"Ricerca domanda, problemi e opportunita di prodotti digitali.","schedule":"Ogni 24 ore","interval_min":1440},
{"name":"microtasks","label":"Microtask Scout","group":"revenue","kind":"agent","lifecycle":"managed","purpose":"Raccoglie e valuta incarichi a prezzo fisso; non invia candidature.","schedule":"Ogni 60 minuti","interval_min":60},
{"name":"basketball","label":"Basketball Research","group":"research","kind":"agent","lifecycle":"managed","purpose":"Raccoglie dati pubblici per analisi e simulazioni.","schedule":"Configurabile con BASKET_INTERVAL_MIN","interval_min":None},
{"name":"strategy","label":"Strategy","group":"coordination","kind":"agent","lifecycle":"managed","purpose":"Ordina le direzioni strategiche con criteri dichiarati.","schedule":"A ogni ciclo APS","interval_min":0},
{"name":"automation","label":"Automation & Reporting","group":"operations","kind":"agent","lifecycle":"managed","purpose":"Genera report operativi dai dati del database.","schedule":"Ogni 60 minuti","interval_min":60},
{"name":"financial","label":"Financial Monitor","group":"research","kind":"agent","lifecycle":"managed","purpose":"Monitora mercati e notizie; non esegue ordini.","schedule":"A ogni ciclo APS","interval_min":0},
{"name":"security","label":"Security & Guardrails","group":"operations","kind":"agent","lifecycle":"managed","purpose":"Controlla budget, riserva, approvazioni ed errori.","schedule":"A ogni ciclo APS","interval_min":0},
{"name":"paid_work","label":"Paid Work Scout","group":"revenue","kind":"agent","lifecycle":"dormant","purpose":"Ricerca contratti e lavoro remoto, distinto dai microtask.","schedule":"Non pianificato","interval_min":360,"note":"Presente nel codice ma non incluso in build_agents(); lasciato inattivo."},
{"name":"product_factory","label":"Product Factory","group":"revenue","kind":"support","lifecycle":"support","purpose":"Funzioni di supporto per bozze di prodotti digitali.","schedule":"Invocato da MarketResearchAgent","interval_min":None},
{"name":"gemini_builder","label":"Gemini Product Builder","group":"revenue","kind":"support","lifecycle":"support","purpose":"Genera specifiche non pubblicate per prodotti da validare.","schedule":"Invocato su segnale selezionato","interval_min":None},
{"name":"microtask_executor","label":"Microtask Draft Executor","group":"revenue","kind":"support","lifecycle":"support","purpose":"Prepara bozze private solo con autorizzazione e budget validi.","schedule":"Su richiesta locale esplicita","interval_min":None},
{"name":"public_odds","label":"Public Odds Collector","group":"research","kind":"support","lifecycle":"support","purpose":"Raccoglie dati pubblici usati dal Basketball Agent.","schedule":"Invocato dal BasketballAgent","interval_min":None},
]
def catalog_with_runtime(agent_rows):
    runtime={}
    # Normalize a legacy class-name record from earlier APS versions.
    for source in agent_rows:
        row=dict(source); name=str(row.get("name") or "")
        if name=="MarketResearchAgent":
            row["name"]="market"; current=runtime.get("market")
            if current is None or str(row.get("last_run") or "")>str(current.get("last_run") or ""):
                runtime["market"]=row
        else:
            runtime[name]=row
    output=[]; known=set()
    for item in AGENT_CATALOG:
        record=dict(item); record.update(runtime.get(item["name"],{}))
        record["registered"]=item["name"] in runtime
        if not record["registered"]:
            record.update({"enabled":None,"last_run":None,"last_status":"mai registrato","errors":0,"consecutive_errors":0})
        output.append(record); known.add(item["name"])
    for name,row in runtime.items():
        if name not in known:
            output.append({"name":name,"label":name,"group":"other","kind":"unknown","lifecycle":"unclassified","purpose":"Agente DB non presente nel catalogo.","schedule":"Non documentato","registered":True,**row})
    return output
