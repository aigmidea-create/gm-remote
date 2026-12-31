# GM Remote
Telecomando web personale non ufficiale per Smart TV LG webOS. Nessun abbonamento, nessun servizio a pagamento. Non affiliato a LG.

## Web app su iPhone
Apri la sezione **GitHub Pages** del progetto (una volta pubblicata), collega iPhone e TV allo stesso Wi-Fi, inserisci l'indirizzo IP locale della TV e conferma l'associazione sul televisore. Usa Safari → Condividi → Aggiungi alla schermata Home.

La connessione diretta HTTPS/WSS dalla web app è **sperimentale**: Safari può rifiutare i certificati auto-firmati webOS, l'accesso alla rete locale o l'origine web. Non disabilitare le protezioni del browser. Se il collegamento non riesce, usa il ponte Windows sottostante. Ricerca automatica non disponibile dalla pagina pubblicata: al primo abbinamento inserisci l’IP dalle informazioni di rete della TV o dal router. Dopo un abbinamento riuscito, la TV viene ricordata e GM Remote tenta la riconnessione all’apertura, se l’opzione è attiva. Safari non permette di verificare il nome esatto della rete Wi-Fi: usa l’opzione solo sulla rete domestica.

## Ponte locale Windows
1. Scarica il progetto (Code → Download ZIP) ed estrailo.
2. Installazione gratuita di [Python 3](https://www.python.org/downloads/windows/) se necessario.
3. Avvia `AVVIA_GM_REMOTE.bat` sul PC connesso alla rete domestica. Se richiesto consenti il programma sulla sola rete privata.
4. Apri su Safari il link `http://...:8765/#...` mostrato sul PC e associa la TV. Il programma deve rimanere attivo. È possibile incollare il link nella web app GitHub o aprirlo direttamente. Non condividere il link e non aprire porte sul router.

Il ponte effettua ricerca SSDP (collega automaticamente un’unica TV trovata), associazione webOS tramite TV/PIN, e invia i comandi esclusivamente alla TV sulla rete locale. La configurazione è memorizzata sul PC, non in questo repository. Il primo abbinamento con la TV usa pinning del certificato dopo il consenso; modalità legacy non cifrata solo esplicita e su rete fidata. Il browser e il ponte usano HTTP sulla LAN, pertanto non utilizzarlo su reti pubbliche o non fidate.

## Comandi
Volume, canali, home, indietro, tasti direzionali, OK, numeri, menu, spegnimento, riproduzione, scorciatoie app dove supportate. Accensione da standby non implementata. Compatibilità dipendente da modello e firmware; non supporta NetCast. Le app di streaming possono richiedere propri abbonamenti.

## Struttura
- `docs/`: web app statica/PWA per GitHub Pages; tenta WSS diretto; modalità ponte locale di riserva.
- `web/`: interfaccia del ponte locale.
- `gm_remote.py`: server HTTP e client SSAP, solo libreria standard Python.
- `test_remote.py`: test del ponte, inclusa TV simulata.

Test automatici: `python test_remote.py`. Nessun test eseguito su TV fisica o iPhone reale al momento della pubblicazione.
