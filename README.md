# APS — Autonomous Profit System

APS coordina agenti di strategia, mercato, basket, finanza, automazione e sicurezza.

## Basket: fonti gratuite, nessuna API a pagamento

L'agente basket **non usa The Odds API e non richiede ODDS_API_KEY**. Legge soltanto pagine HTML pubbliche configurate in `backend/agents/public_odds.py`:

- [ScanOdds — basket, risultati e quote medie](https://scanodds.com/en/basketball/)
- [Covers — NBA odds](https://www.covers.com/sport/basketball/nba/odds)
- [Betwatch — NBA odds](https://betwatch.io/odds/nba)

Il parser legge esclusivamente dati strutturati o quote visibili effettivamente presenti nella pagina. Controlla prima `robots.txt` e salta le fonti che vietano o non consentono chiaramente la scansione; non usa endpoint privati, non aggira login, CAPTCHA o protezioni e non inventa quote. Le condizioni d'uso del singolo sito restano vincolanti: se vietano l'accesso automatizzato, la relativa pagina va rimossa da `BASKET_ODDS_PAGES`. Se una pagina non espone una struttura riconoscibile, l'agente registra un avviso e non crea segnali da quella fonte.

Per cambiare le pagine consultate, impostare `BASKET_ODDS_PAGES` come lista di URL separati da virgola. Sono ammessi soltanto domini esplicitamente autorizzati nel collector (`covers.com`, `betwatch.io`, `scanodds.com`). Il formato di pagina può cambiare: controllare i log dopo gli aggiornamenti dei siti.

**Limiti importanti:** la presenza di quote su una pagina pubblica non garantisce che siano esposte in HTML strutturato o che siano live. La pagina Covers descrive aggiornamenti con ritardo di alcuni minuti; il Live Board Betwatch richiede un account gratuito. APS non tenta di aggirare queste condizioni. Se non riesce a leggere quote live verificabili, lo segnala e non le sostituisce con stime.

Ogni segnale include fonte e orario di rilevazione quando disponibili. Le quote bookmaker-per-bookmaker richiedono almeno due bookmaker. ScanOdds pubblica anche una media di mercato da più operatori: APS la etichetta esplicitamente come **media aggregata**, non come quota di un singolo bookmaker, e la tratta con affidabilità bassa. I risultati delle scommesse simulate non vengono indovinati: se non c'è una fonte risultati verificabile, le posizioni irrisolte vengono chiuse come `void` dopo la finestra di sicurezza.

## Costi e sicurezza

- Nessuna spesa automatica, nessun deposito e nessuna scommessa reale automatica.
- Il basket usa puntate simulate fisse per le analisi; l'utente decide ogni eventuale azione esterna.
- Nessuna API key o abbonamento per le quote.
- Il budget e le approvazioni per le spese restano vincolati alle regole APS.

## Configurazione

- `BASKET_INTERVAL_MIN`: intervallo minimo tra le esecuzioni dell'agente (default 30 minuti; il workflow gratuito pianificato gira ogni 30 minuti).
- `BASKET_LEAGUES`: etichette lega da usare per l'analisi (default NBA).
- `BASKET_ODDS_PAGES`: URL pubblici consentiti, separati da virgola.


### Quote basket Bet365 (opzionale, solo feed autorizzato)

APS non estrae quote dal sito Bet365: i termini Bet365 vietano lo scraping automatizzato.
Per leggere le quote Bet365 senza credenziali Bet365, è disponibile l'adapter ODSS API:
- crea una chiave Free su https://odss-api.com/ (500 richieste ogni 30 giorni, senza carta);
- il feed Free offre 500 richieste ogni 30 giorni, senza carta;
- **non inserire la chiave finché il repository e il database APS restano pubblici**: la licenza Free consente l'uso interno, non la pubblicazione di quote o segnali;
- dopo aver reso privato il repository e verificato che dashboard e dati non siano accessibili a terzi, aggiungi i secret GitHub Actions `ODSS_API_KEY` e `ODSS_PRIVATE_MODE=1`;
- APS interroga il feed basket/NBA ogni 3 ore circa e conserva Bet365 come bookmaker nominato, senza confonderlo con una media;
- senza entrambe le impostazioni, APS continua a usare le fonti pubbliche già configurate.
Nessun accesso al conto Bet365 e nessuna giocata automatica.


## Market Agent: ricerca quotidiana di entrate online

Il Market Agent **non è un cercalavoro**: non cerca annunci di impiego, turni, contratti o tariffe orarie e non usa Fiverr/Upwork come obiettivo. Una volta al giorno analizza fonti pubbliche indipendenti per individuare modelli alternativi di monetizzazione, problemi ricorrenti e nicchie commerciali: Hacker News (Algolia), DEV.to, Lobsters (RSS), Stack Exchange/Stack Overflow (domande tecniche pubbliche) e GitHub Issues (richieste e problemi aperti nei progetti pubblici). Le fonti esterne sono best-effort: se una piattaforma limita l'accesso o non risponde, l'agente registra l'errore e continua con le altre.

Aree di ricerca:
- prodotti digitali, template, guide, risorse e asset con licenza;
- affiliazioni e siti di nicchia;
- newsletter, community e membership;
- micro-SaaS, API, plugin, estensioni e strumenti no-code;
- contenuti monetizzabili, UGC e canali editoriali;
- lead generation, directory e database verticali;
- servizi digitali standardizzabili e automatizzabili;
- print-on-demand e altri modelli emergenti, valutati anche per costi e margini.

Il sistema cerca prove e casi reali (ricavi dichiarati, clienti paganti, prezzi, vendite, richieste di funzionalità e problemi discussi), ma distingue sempre le dichiarazioni degli autori dai risultati verificati. Ogni opportunità conserva fonte e URL; i duplicati sono evitati con un identificatore stabile. Stack Exchange e GitHub Issues sono fonti di domanda/problemi, non prove di fatturato. Le fonti RSS/API vengono interrogate senza login e in modalità best-effort, rispettando limiti e disponibilità dei servizi. Ogni idea va valutata per capitale iniziale, costi ricorrenti, tempo di avvio, competenze, concorrenza, margine potenziale, rischi, dipendenza dalle piattaforme e possibilità di automazione. Il punteggio è euristico e non costituisce una previsione di guadagno.

L'agente può preparare bozze di prodotti digitali e piani di validazione. Non apre account, non pubblica, non compra traffico, non paga servizi, non firma contratti e non effettua transazioni senza approvazione esplicita. Nessun reddito è garantito.

## AI Builder e convenienza economica

APS include un primo motore di unit economics in `backend/core/unit_economics.py` e un generatore di specifiche prodotto in `backend/agents/gemini_builder.py`. Per ogni prodotto/servizio può stimare vendite attese corrette per probabilità, commissioni, costi fissi e variabili, token input/output, tempo umano di creazione, gestione e assistenza. Calcola margine atteso a 30 giorni, costo token, pareggio e rendimento netto per ora di lavoro.

Le decisioni possibili sono:
- `NEEDS_DEMAND_EVIDENCE`: prima servono prove di domanda;
- `REJECT_OR_REDESIGN`: margine atteso negativo;
- `REWORK_TIME_OR_PRICE`: rendimento orario sotto la soglia obiettivo;
- `PILOT_WITH_APPROVAL`: numeri preliminari interessanti, ma il test richiede approvazione.

Le stime non sono ricavi garantiti: probabilità e vendite vanno motivate con evidenze e scenari prudente/base/ottimistico. Il calcolo non chiama modelli AI, non consuma token e non autorizza spese. L'integrazione di un modello generativo sarà opzionale, con tetto di costo per esecuzione e senza pubblicazione o acquisti automatici.


### Attivazione Gemini Market (opt-in con tetto di costo)

La sola presenza di `GEMINI_API_KEY` **non attiva** chiamate AI automatiche. Per abilitarle esplicitamente:
1. In GitHub apri **Settings → Secrets and variables → Actions**.
2. Crea il repository secret **`GEMINI_API_KEY`** con la chiave di Google AI Studio.
3. Configura le Actions Variables `APS_MARKET_AI_ENABLED=true`, `APS_MARKET_MAX_AI_COST_EUR` (tetto positivo per singola chiamata), `GEMINI_INPUT_EUR_PER_MILLION_TOKENS` e `GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS` con tariffe aggiornate.
4. Il workflow usa `gemini-3.1-flash-lite` e massimo 1.600 token generati. Prima della chiamata stima il costo sul prompt e sull'intero limite di output; se non può prezzare i token o supera il tetto, non chiama Gemini.
5. Per disattivare l'AI basta impostare `APS_MARKET_AI_ENABLED=false` o rimuovere il tetto/tariffe. Senza opt-in e prezzi espliciti, il Market Agent può produrre solo la bozza locale non-AI.

Il builder AI analizza solo il miglior segnale quotidiano e produce una specifica MVP non pubblicata. Registra i token e il tempo umano stimato. Finché non esistono prove di acquisto, il motore economico imposta le vendite verificate a zero e restituisce `NEEDS_DEMAND_EVIDENCE`: è intenzionalmente prudente. Il preflight è una stima conservativa, non un prezzo garantito dal provider; verifica sempre la fatturazione e non impostare un metodo di pagamento se non intendi autorizzare costi.


## Preparazione bozza con un clic (solo locale)

Il radar mantiene un tetto predefinito di 50 EUR lordi per singola micro-commessa (`APS_MICROTASK_MAX_BUDGET_EUR`), configurabile; incarichi grandi o vaghi restano fuori dalla shortlist.


Nella shortlist della dashboard compare **Prepara bozza AI** soltanto per annunci che superano i filtri di convenienza. Il pulsante funziona quando è avviato il bridge locale:

1. Configura sul tuo computer `GEMINI_API_KEY`, `GEMINI_INPUT_EUR_PER_MILLION_TOKENS`, `GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS` e un tetto positivo `APS_MICROTASK_MAX_AI_COST_EUR`. Non inserire mai la chiave nella dashboard o in chat.
2. Dalla cartella del repository avvia `python tools/microtask_local_server.py`.
3. Lascia il processo attivo e apri la dashboard APS. Premi **Prepara bozza AI**, inserisci il riferimento preciso al consenso del cliente e conferma che il brief non contiene dati sensibili.
4. Il bridge ascolta esclusivamente su `127.0.0.1:8765`, rilegge lo snapshot pubblico aggiornato, rivaluta l'id e chiama l'esecutore locale. Le bozze e i metadati restano in `private_work/drafts/` (ignorata da Git).

Il clic avvia una sola bozza privata, non accetta l'incarico e non invia nulla. Il radar applica una shortlist comune a tutte le fonti: costo token verificato, netto dopo fee/AI positivo, revisione massima 15 minuti, probabilità prudenziale di assegnazione almeno 15%, rendimento atteso almeno pari alle soglie configurate, brief con deliverable circoscritto, annuncio ancora aperto e payout/requisiti compatibili. I duplicati sono accorpati usando categoria, titolo e testo del brief; la scheda mostra le verifiche e le ragioni della selezione. Gli annunci RSS Freelancer non entrano nella shortlist perché il feed da solo non conferma che siano ancora aperti. Il consenso del cliente viene attestato dall'utente indicando un riferimento: il bridge locale non può leggere né verificare autonomamente messaggi privati della piattaforma. Se il riferimento manca, il costo token non è configurato, il brief è sensibile o uno dei controlli non passa, la richiesta viene bloccata prima della chiamata Gemini. L'evidenza del consenso viene registrata nei metadati locali; non caricare brief riservati o dati di terzi nel repository pubblico.

## Micro-commesse AI-assisted

L'agente `microtasks` controlla in sola lettura cinque fonti: il feed pubblico dei nuovi progetti Freelancer.com, l'API pubblica Taskmarket (`GET /api/tasks`, senza autenticazione), il board pubblico Frantic (`GET /v1/board`), le bounty pubbliche Clawlancer (`GET /api/listings?listing_type=BOUNTY`) e il feed aggregato Jobbi (`GET /gigs.json?lane=agent&limit=1000`, senza chiavi). Jobbi dichiara che il feed è pubblico, read-only e aggiornato circa ogni ora: APS lo interroga al massimo ogni ora, accetta soltanto la corsia agent, conserva il collegamento al board originale e registra payout grade e rail senza considerarli garanzia di pagamento. Il feed aggrega anche board già letti direttamente: il radar deduplica i duplicati tra fonti e preferisce il record diretto quando il valore è equivalente. Il controllo microtask è programmato ogni 60 minuti per rispettare la frequenza dichiarata da Jobbi. Le ricompense USDC/USDT sono convertite in EUR usando il cambio USD/EUR come stima di stablecoin ancorate al dollaro; non è una garanzia di cambio, liquidità o incasso.

Le opportunità vengono esportate in `dashboard/public/data/state.json` sotto `microtask_opportunities`, con link originale, stima dei costi, capitale minimo da mantenere sul conto (dato informativo, non speso) e decisione economica. L'agente non crea account, non invia candidature, non accetta incarichi, non contatta clienti e non effettua pagamenti. Le stime non garantiscono l'aggiudicazione o il pagamento; ogni incarico richiede revisione umana e approvazione esplicita prima di qualsiasi azione.


Per aggiornare subito il radar: Actions → APS → Run workflow e scegli `action=run`. L'opzione `force_microtasks` è già selezionata di default per le esecuzioni manuali; forza una sola scansione, non cambia la cadenza ordinaria ogni 30 minuti.


### Preparazione AI di una micro-commessa approvata (solo locale)

L'esecutore MicrotaskDraftExecutor è separato dal ciclo APS e non viene mai lanciato in automatico. Per preparare una bozza:
1. Crea sul tuo computer un file JSON locale con human_approved: true, ai_use_authorized: true, client_permission_evidence (riferimento alla conferma scritta del cliente), data_is_non_sensitive: true, category, title e description.
2. Configura localmente GEMINI_API_KEY nell'ambiente, senza inserirla in chat o nel repository. Configura anche GEMINI_INPUT_EUR_PER_MILLION_TOKENS e GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS con tariffe aggiornate e APS_MICROTASK_MAX_AI_COST_EUR con il tetto che autorizzi.
3. Esegui: python tools/prepare_microtask.py percorso/al/brief.json
4. La bozza resta nella cartella locale ignorata da Git private_work/drafts/. Va verificata da una persona prima di qualsiasi consegna.

Se manca il consenso scritto all'uso dell'AI, l'approvazione umana, l'attestazione di dati non sensibili o una tariffa verificabile, l'esecuzione viene bloccata prima della chiamata Gemini. Sono bloccati anche indicatori di dati personali/finanziari/sanitari/credenziali e brief oltre 8.000 caratteri. Il limite di token e il tetto economico sono controlli di preflight, non una garanzia sul prezzo finale del provider: verifica sempre il piano e la fatturazione Gemini. Il modulo non invia candidature, non accetta incarichi, non contatta il cliente e non consegna il risultato.


### Criterio micro-commesse: piccoli guadagni, poca AI, poco tempo

Clawlancer viene letto solo in modalità discovery: sono filtrati i bounty di scrittura, proofreading, traduzione, trascrizione, data entry e ricerca; sono esclusi i micro-premi di onboarding/spam. Il calcolo prudenziale sottrae fino al 2,5% di fee e una stima di 0,02 USD per claim+delivery su Base (costo variabile, non tariffa garantita). I bounty si pagano in USDC; per reclamare servono registrazione agente e gas. APS non registra account, non configura wallet e non reclama.
Frantic viene trattato come fonte esplorativa tramite l'endpoint documentato `GET https://gofrantic.com/v1/board` e i dettagli pubblici dei singoli bounty. Il regolamento dichiara che il worker riceve il prezzo pubblicato senza commissione worker, ma il pagamento è in USDC su Base (non bonifico/PayPal) e i bounty pagati richiedono verifica identità/email. APS mostra quindi questi annunci con stato `MANUAL_ELIGIBILITY_AND_CRYPTO_PAYOUT_CHECK`, non li conta come convenienti e non crea account, non verifica identità, non configura wallet e non reclama lavori. Non stima una probabilità di aggiudicazione non pubblicata.
Questo modulo non costruisce un'agenzia e non cerca di creare un flusso di lavoro obbligatorio. È un radar opportunistico: segnala lavoretti occasionali e, se trova una fonte che continua a produrre incarichi validi, la monitora. L'obiettivo è il rapporto tra compenso netto, token consumati e minuti di revisione umana, non il fatturato o la continuità a tutti i costi.

Ogni opportunità mostra il compenso, la commissione, i token stimati e il tempo di revisione. Per non bloccare il radar quando le tariffe non sono configurate, APS usa per default una stima prudenziale del listino standard Gemini 3.1 Flash-Lite a pagamento (0,25 USD/1M token input e 1,50 USD/1M output), convertita in EUR con il cambio pubblico; non presume quindi che i token siano gratuiti. Le tariffe effettive possono essere sovrascritte con `GEMINI_INPUT_EUR_PER_MILLION_TOKENS` e `GEMINI_OUTPUT_EUR_PER_MILLION_TOKENS` (GitHub Actions Variables o ambiente locale). Per disabilitare il ripiego tariffario e tornare allo stato non prezzato: `APS_MICROTASK_USE_PAID_PRICE_FALLBACK=false`. Solo se si è verificato che il modello usato è effettivamente gratuito entro la quota disponibile, si può impostare `APS_MICROTASK_TOKEN_COST_CONFIRMED_ZERO=true`; non equivale a una garanzia di quota o fatturazione futura. La graduatoria usa il netto disponibile per 1.000 token e il tempo umano; soglie predefinite modificabili con `APS_MICROTASK_MIN_NET_HOURLY_EUR` (5 EUR/ora) e `APS_MICROTASK_MIN_NET_EUR_PER_1000_TOKENS` (0,10 EUR per 1.000 token). Non esiste un obiettivo minimo di ricavo mensile e non vengono creati abbonamenti, account aziendali, campagne o spese ricorrenti.

Attenzione: il feed Freelancer prevede una commissione minima di 5 USD sui progetti a prezzo fisso. Questo può rendere non convenienti molti incarichi da pochi euro; APS li deve scartare anziché inseguire micro-pagamenti che diventano in perdita. Le soglie sono filtri di convenienza stimata, non garanzie di aggiudicazione o pagamento.

**Fonti non integrate:** Microworkers documenta un tab Jobs per i worker, ma l'API pubblica descritta riguarda soprattutto campagne/attività dell'account; Clickworker espone un'API marketplace per clienti, con autenticazione e abilitazione. PaidTaskers è un aggregatore aggiornato manualmente ogni settimana e al momento le categorie transcription/chat risultano senza annunci: può essere utile come directory di piattaforme, non come feed primario di micro-commesse. APS non effettua scraping autenticato né aggira login o protezioni.

**Taskmarket: sola lettura.** L'endpoint pubblico consente di cercare task aperti senza wallet o autenticazione. APS non esegue nessuna azione di partecipazione: la documentazione richiede un wallet per consegnare un risultato e le azioni successive possono richiedere firma/commissioni. Prima di considerare un task reale si devono controllare chain, stablecoin, requisiti, scadenza, modalità, numero di concorrenti e termini del richiedente. Non configurare chiavi o wallet nel repository.


## Coordinatore APS e pianificazione agenti

Il coordinatore `backend/coordinator.py` costruisce un piano deterministico a ogni ciclo: controlla stato enabled, ultimo avvio e intervallo configurato; salta gli agenti non ancora in scadenza; registra nel log le decisioni e rinvia gli agenti oltre il limite opzionale. L'ordine di priorità è Security, Microtask Scout, Market, Financial, Basketball, Strategy e Automation. I moduli di supporto e Paid Work Scout non vengono attivati dal coordinatore.

- `APS_MAX_AGENTS_PER_CYCLE`: limite opzionale di agenti per ciclo; `0` (default) significa nessun limite. Gli agenti rinviati restano dovuti e saranno rivalutati al ciclo successivo.
- Le chiamate Gemini del Market Agent sono separate dal semplice scheduling: richiedono `APS_MARKET_AI_ENABLED=true`, tariffe input/output positive e `APS_MARKET_MAX_AI_COST_EUR` positivo. La chiave API da sola non autorizza consumo token.
- Il coordinatore non spende denaro, non invia candidature, non effettua ordini e non modifica lo stato dormant/support.
