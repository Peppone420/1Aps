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


## Market Agent: opportunità di lavoro pagate

Il Market Agent ora affianca alla ricerca di nicchie/prodotti una ricerca di incarichi remoti a contratto o part-time in:
- copywriting, SEO e contenuti;
- traduzione, localizzazione e proofreading;
- assistenza virtuale, data entry e operations;
- ricerca di mercato, web research e lead generation;
- customer support e gestione community;
- newsletter, social media ed email marketing.

Fonti automatiche: API pubbliche di Remotive e Arbeitnow. Remotive viene interrogata al massimo ogni 6 ore (4 volte al giorno), con attribuzione e collegamento alla scheda originale; le condizioni della fonte restano vincolanti. Le offerte sono filtrate per competenza, natura freelance/contract/part-time e compenso: quando la tariffa oraria è dichiarata viene normalizzata indicativamente in EUR; le offerte sotto €18/ora vengono scartate. Le offerte senza compenso verificabile non entrano nella shortlist prioritaria. Il punteggio è euristico, non una garanzia di pagamento o di idoneità.

Fiverr, Upwork, Freelancer e PeoplePerHour sono disponibili come link di ricerca manuale: APS non effettua scraping, non usa credenziali, non invia candidature o messaggi e non automatizza click o accettazioni. Fiverr vieta bot e scraping non autorizzati; Upwork richiede autorizzazione/API per l'automazione e vieta scraping e invii automatizzati non approvati. Nessun account viene aperto o modificato da APS.

**Autonomia e limiti:** APS può scoprire, classificare, confrontare compensi, preparare bozze di proposta e di consegna in una fase successiva. Non può garantire incarichi o incassi e non accetta contratti, svolge lavoro per conto di clienti, consegna contenuti, fattura o comunica con clienti senza una tua approvazione esplicita. Non sono previste spese, abbonamenti o acquisti automatici.
