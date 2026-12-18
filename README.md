# Old Band — Agenda prenotazioni

**Versione 1.0.11.** Web app Django responsive con Bootstrap 5, PostgreSQL, quattro viste calendario, agenda giornaliera, gestione delle prenotazioni e delle chiusure, esportazione PDF e integrazioni Grandstream/WhatsApp. La versione visibile nel sito deriva dal file `VERSION`.

## Account del locale

Esegui `docker compose exec app python manage.py init_locale` e scegli password distinte. Il comando crea gli account mancanti. Claudio gestisce anche chiusure, modalità manuale e statistiche. Staff gestisce le prenotazioni e stampa. Il gruppo Consultazione permette al padre di vedere agenda e statistiche senza segnare le prenotazioni come lette. Mantieni papa nel gruppo. Le operazioni manuali sono registrate nel registro amministrativo Django con account e data.

## Prova locale

Da un terminale nella cartella del repository, con Python 3.12:

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py init_admin
.venv/bin/python manage.py runserver
```

Su Windows usa `.venv\Scripts\python.exe` al posto di `.venv/bin/python`. Apri <http://127.0.0.1:8000> e accedi come **admin / admin**. L'avvio locale usa SQLite e resta su localhost. Non usare il server di sviluppo sulla rete del locale o su Internet. L'installazione di produzione richiede segreti propri e una password non banale. Per aggiungere utenti usa `/admin/`: anche un utente normale può lavorare sulle prenotazioni. Gli utenti staff possono gestire le chiusure; il superutente può amministrare gli account.

## Installazione su Aruba Linux, 4 GB

1. Installa Docker Engine e il plugin Docker Compose sulla distribuzione del VPS. Clona questo repository via SSH o HTTPS.
2. Quando conosci il dominio, crea un record DNS **A** di un sottodominio verso l'IPv4 del VPS. Lascia invariati i record del sito principale. Usa **AAAA** solo se hai configurato IPv6. Per emettere il certificato, Caddy deve poter ricevere traffico TCP su porte 80 e 443.
3. Copia `.env.example` in `.env` e proteggi il file con `chmod 600 .env`. Imposta lo stesso sottodominio in `APP_DOMAIN`, `ALLOWED_HOSTS` e in `CSRF_TRUSTED_ORIGINS` con prefisso `https://`. Per `DJANGO_SECRET_KEY` usa almeno 50 caratteri casuali (es. `openssl rand -hex 32`). Imposta una password PostgreSQL lunga e casuale e una password amministratore unica e robusta. Tieni `WA_ENABLED=0` durante la prima installazione.
4. Esegui `docker compose up -d --build`; controlla `docker compose ps` e `docker compose logs -f app proxy`. Apri `https://<sottodominio>/health/` e poi la pagina di accesso.
5. Accedi con le credenziali impostate. Il bootstrap crea l'account solo se manca. Per cambiare la password in seguito usa `docker compose exec app python manage.py changepassword admin`.

Il database vive in un volume PostgreSQL e resta accessibile solo nella rete Docker. Per un backup usa `docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > oldband-backup.sql`. Conserva una copia cifrata fuori dal VPS e prova il ripristino su un database separato. Per aggiornare, fai il backup, acquisisci la versione desiderata e riesegui `docker compose up -d --build`. Il layout combina Bootstrap e stili originali basati sui mockup; foto e logo provengono dal sito ufficiale Old Band. La copia locale di Bootstrap include la licenza MIT. Le risorse grafiche vengono servite dall’app.

## Regole dell'agenda

- Orari 19:00–22:15 ogni 15 minuti, preavviso automatico di 15 minuti, 20 coperti per fascia e 110 per serata.
- Una tavolata è un gruppo da almeno 10. Normalmente massimo 12 per gruppo e una tavolata per fascia. Se ciascuna delle due fasce precedenti ha una tavolata, il massimo per gruppo scende a 8.
- Le date chiuse bloccano le nuove prenotazioni. Una chiusura con prenotazioni richiede conferma e conserva le prenotazioni già registrate.
- Le eccezioni ai limiti sono esplicite nel form staff. Duplicati per nome normalizzato, telefono, data e fascia restano bloccati. Gli spostamenti mantengono la prenotazione originale se la nuova fascia non è disponibile.
- Il calendario mensile usa verde sotto il 50%, giallo dal 50% al 75%, rosso oltre il 75% e grigio per i giorni chiusi. Dalla vista Giorno si vedono nomi e posti in ogni fascia e si scarica il PDF di tutta la serata.

## Grandstream UCM6302A

In **Basic Call Features → IVR → Basic Settings**, abilita **IVR Webhook**, scegli le notifiche **DTMF** e lascia **Call Control** disattivato. Il Target URL è `https://<sottodominio>/api/webhooks/grandstream/`. Configura nome utente e password del webhook negli stessi campi del centralino e in `PBX_USER` e `PBX_PASSWORD`. In `PBX_IVR` imposta l'`action_type` esatto catturato durante il collaudo, ad esempio `IVR[7000]`. Il pannello UCM resta sulla LAN.

Fai riprodurre al menu il testo di consenso già concordato. L'app accetta `callDTMF` con tasto 1, sessione e numero compatibile, deduplica per sessione e accoda l'invito. Le notifiche di ingresso/uscita dall'IVR non avviano invii. La configurazione degli orari e del mancato riscontro rimane nel centralino. Documento ufficiale: <https://documentation.grandstream.com/knowledge-base/ivr-webhook-user-guide/>.

## WhatsApp Business

1. Verifica la modalità Coexistence per il numero attivo oppure usa il numero Meta di test. Non migrare il numero del locale prima del collaudo.
2. Configura callback `https://<sottodominio>/api/webhooks/whatsapp/` e sottoscrivi `messages`. Imposta `WA_VERIFY` con un token casuale uguale alla configurazione Meta. Imposta secret dell'app, token, phone number ID e versione Graph in `.env`. Le richieste POST vengono controllate tramite firma HMAC e phone number ID.
3. Fai approvare il modello iniziale e imposta `WA_TEMPLATE` e `WA_LANGUAGE`. Per il modello con risposta rapida, configura **Prenota** come primo pulsante. L’app invia il payload `PRENOTA` al pulsante in posizione 0. Se il modello è solo testuale, imposta `WA_QUICK_REPLY=0` e invita il cliente a scrivere PRENOTA. Il bot accetta il comando PRENOTA, oltre a SPOSTA, CANCELLA e MENU, e gestisce gli orari disponibili via chat.
4. Dopo le prove su numero autorizzato, imposta `WA_ENABLED=1` e riavvia app e worker con `docker compose up -d`. La coda scarta invii oltre 15 minuti e non ritenta automaticamente una risposta ambigua di Meta. Controlla gli invii dall'admin e i log del worker. Una risposta accettata da Meta non è una ricevuta di consegna al cliente.

## Verifiche

`python manage.py test` controlla autenticazione, calendario, capienze, PDF e webhook con dati fittizi. Prima di aprire ai clienti prova una chiamata reale via FXO, un tasto diverso da 1, un numero nascosto, una notifica ripetuta e la continuità del fisso ad Aruba irraggiungibile. Verifica infine invito, prenotazione, spostamento e cancellazione con il numero WhatsApp di test.

## Continuità del servizio

Dal menu **Modalità manuale**, un utente staff può attivare **Solo prenotazioni manuali**. Il calendario e il PDF restano utilizzabili. L'app sospende gli inviti e la conversazione automatica su WhatsApp, conserva le prenotazioni già registrate e non ripropone gli inviti scartati al ritorno alla modalità normale. Un invio già trasmesso non è richiamabile.

Per ripristinare il fisso, sposta il cavo del telefono da **FXS1** del Grandstream a **Phone1** del modem TIM dopo avere scollegato da Phone1 il cavo diretto a FXO1. Il modem e la linea TIM devono essere operativi. Se anche l'agenda Aruba è irraggiungibile, usa il PDF recente e annota a parte le nuove richieste da verificare al ripristino.

Il [foglio A4 per il personale](agenda/static/foglio-emergenza-a4.pdf) è scaricabile anche dalla schermata Modalità manuale. Stampane una copia e compila indirizzo, referente e posizione del PDF della serata.

## Calendario occupato per le prove locali

`OLD_BAND_SAMPLE=1` apre un database SQLite separato (`sample-december.sqlite3`). Per
provarlo in PowerShell, dalla cartella del progetto e con la venv già installata:

```powershell
$env:OLD_BAND_SAMPLE = "1"
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py init_admin
.\.venv\Scripts\python.exe manage.py seed_december
.\.venv\Scripts\python.exe manage.py runserver
```

Apri <http://127.0.0.1:8000/?view=month&date=2026-12-01>. Le settimane di dicembre
**7–13**, **14–20** e **21–27** mostrano rispettivamente serate sotto il 50%, dal
50% al 75% e oltre il 75%. Il 31 è segnato come chiuso. I nomi e i recapiti sono
fittizi. Il comando non riscrive giornate già presenti nell'archivio di prova,
e l'invio WhatsApp è disattivato. Per riaprire l'archivio locale abituale,
ferma il server e rimuovi la variabile con `Remove-Item Env:OLD_BAND_SAMPLE`.

Dopo il login si apre la vista **Giorno** sulla data corrente in ora italiana.
In tutte le viste, **+ Aggiungi prenotazione** apre il modulo con la data corrente
del calendario. Le chiusure si modificano dalla schermata **Chiusure**. Il PDF
della serata mostra il logo, i nomi e il numero di persone per fascia.

## Statistiche

Dal menu **Statistiche**, un utente staff può navigare tra gli anni e aprire i singoli mesi.
Il riepilogo mostra prenotazioni attive, coperti prenotati e riempimento medio. L'anno
confronta i mesi, il mese confronta le settimane (tagliate sui confini del mese).
Il riempimento divide i coperti prenotati nelle date aperte per 110 volte le serate
aperte del periodo, comprese quelle future. È un indicatore di prenotazione e non misura
le presenze effettive.

## Monitor VPS di area.oldband.it

Da root in /opt/oldband eseguire `sh ops/install-monitor.sh`. Ogni minuto systemd controlla Docker, lo spazio libero su /var/lib e HTTPS locale con certificato valido. Dopo tre errori consecutivi sullo stesso container in esecuzione riprova il controllo e riavvia app o proxy al massimo una volta ogni 15 minuti. PostgreSQL e container fermi richiedono intervento manuale. Sotto il 15% di spazio libero registra un avviso. Il controllo locale esclude DNS pubblico e connettività esterna.

Consultare `journalctl -u oldband-monitor.service -n 40` e `cat /var/lib/oldband-monitor/state.json`. Per sospendere usare `systemctl disable --now oldband-monitor.timer`.
