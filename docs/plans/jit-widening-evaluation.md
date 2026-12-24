# Valutazione: JIT più ampio

Stato: completato (2026-12-22): opzione 1 implementata, opzione 2 non
applicabile a Barbie, JIT ampio (3) non necessario ora. Data: 2026-12-21.

## Domanda

Il consolidamento dei frame (`frame-consolidation.md`) richiede un JIT o una
traduzione statica più ampi?

## Risposta

Non per la correttezza dei frame. Sì, in parte, per la velocità.

### Frame persi (Panic, Flying Warriors, T2)
Tradurre più codice riduce solo la frequenza: i frame persi nascono anche da
codice già tradotto (in Panic il dispatcher `$F859` è tradotto, il frame
perso è quello del JSR interpretato). Il problema è nel modello a due pile,
non nella copertura.

### Velocità (Barbie)
A 27,7 s Barbie passa alla schermata 2. Il gestore di storie nell'NMI
(`$9E34` → `$DCD8`, `$9E09`) è interpretato e occupa quasi tutto il frame.
Il thread principale impiega circa 11 s per il ciclo di pulizia `$F296`
(182 iterazioni) e non arriva mai a `$8339`: `$0752` resta a 0, il
decodificatore di testo `$9E09` legge fuori tabella, scrive oltre `$07FF`
(specchio della zero page) e pesta `$2F`/`$32`/`$33`. A 40,8 s il gioco
riparte da `$CE1B`.

Il NES completa la stessa inizializzazione in meno di un frame.

## Dati misurati

- `learn_jumps.py` su Barbie: miss dell'interprete da 200567 a circa 100000
  in 4 giri, poi stallo (i giri 3-4 aggiungono 2 e 1 voci).
- Aggiungere a mano `- f296` fa avanzare l'inizializzazione, ma poi crasha
  `$DDF1` (argomenti in linea) nel build normale.
- Voci a metà routine (`0 9e34`, `0 806f`, `0 8310`) danno schermo rosso.
- `--faithful` risolve `$DDF1`, ma Barbie crasha a 10 s: JAM in `$0298`,
  la lista di aggiornamento VRAM è già scritta dove stava la routine RAM.

## Opzioni

1. **Voci di ingresso per routine intere** (costo basso): estendere
   `learn_jumps.py` a registrare solo ingressi di routine (bersagli di JSR) e
   a rifiutare quelli a metà routine. Limite: non traduce codice caricato in
   RAM (Barbie `$0200`, Panic).
2. **Traduzione statica dei bersagli di tabelle di salto indirette**
   (costo medio): analizzare tabelle `JMP (ind)` / PHA..RTS in
   `translator.py` per aggiungere i bersagli come ingressi. Copre gestori
   come `$F3DA`.
3. **JIT vero per RAM e banchi non tracciati** (costo alto): tradurre a
   runtime in uno slot (esistono già 128 slot "runtime JIT" nell'interprete).
   Beneficio solo per il codice che oggi resta interpretato per sempre.
4. **Interprete più veloce** sui percorsi caldi osservati in Barbie
   (`mem_rd`, `df_fixed`, `dj_miss`, `pal_set`, `vwaddr`): vantaggio per
   tutti i giochi che ne dipendono, senza cambiare il modello.

## Raccomandazione

Prima il consolidamento fase 1 (correttezza), poi opzione 1 + 2 per Barbie.
Il JIT ampio (3) solo se dopo di esse restano ROM lente per codice in RAM.
Misurare prima: quante ROM del set passano oltre 50% del tempo
nell'interprete (`cpu.txt`/campionamento IY come in `z/mksamp.py`).

## Non verificato

- Quante ROM del set sono limitate dalla velocità e quante dai frame
  (la quota interprete sotto non lo separa).
- Se l'opzione 4 basta da sola per Barbie: superato, Barbie è riparata
  senza.

## Risultati (2026-12-22)

### Opzione 1: implementata
`learn_jumps.py` ha `routine(mem, jsrs, address)`: un miss diventa l'ingresso
della routine chiamata da JSR il cui codice lineare lo raggiunge. Gli altri
miss diventano voci solo se osservati come bersagli di salto. Niente più
voci a metà routine (le `0 9e34`/`0 806f` da schermo rosso).
Test: `test_routine_maps_a_miss_to_its_called_entry`.

Limite: il learner da solo non trova `dcd8` per Barbie. La prova
non-faithful crasha prima in `$DDF1`.

### Opzione 2: non applicabile a Barbie
Il puntatore della tabella di `$DCD8` è scritto a runtime
(`LDA #$DC / PHA / LDA #$F4 / PHA`, poi `JMP ($0006)`): nessuna tabella
statica da analizzare. Circa 13,5k dei circa 40k miss restanti sono
nell'overlay RAM `$02xx`, non traducibile staticamente.

### Barbie: riparata
Voci `- dcd8` e `- ddf1` in `entries/entries.c6f3...txt`. Con `ddf1` il
tracciatore vede gli argomenti in linea e rende il build FAITHFUL da solo.
Due cause:

1. `JSR $DDF1` interpretato in build non-faithful non spinge il ritorno:
   i suoi PLA/PLA leggevano il PC `00 00` dell'NMI di `int_run`.
2. In FAITHFUL gli NMI accodati (`isr_busy`) giravano uno dietro l'altro
   nei cicli `nl_l` e `isr_nl`: ogni NMI dura 4-10 ms e ne accodava un
   altro, il thread principale restava fermo nell'attesa `$CF9B`. Lo stato
   NMI arrivava alla fase testo e lo scrittore `$E9A5` (`$0200+X`)
   sovrascriveva l'overlay mentre girava: JAM in `$0298`. Sul NES (Mesen)
   lo scrittore pesta `$0280` solo a overlay non in uso.

Correzione in `core.asm`: entrambi i cicli eseguono solo gli NMI pendenti
all'ingresso (snapshot di `nmi_pend`); quelli accodati nel frattempo
aspettano il prossimo punto idle o vblank, e il thread principale gira.
Risultato: niente crash, intro con le nuvole a 45 e 70 s, come il NES a
20-30 s.

Alternativa scartata: scartare l'NMI accodato con `poll_seen` anche in
FAITHFUL. Barbie funzionava, ma Airwolf (E)/(U) diventavano neri a 30 s.
Varianti con lo snapshot in un solo ciclo: solo `isr_nl` lascia crashare
Barbie; solo `nl_l` lascia Airwolf nero a 30 s.

### Regressione sul set (72 ROM, `NES2MSX_PLAY=1`, 45 s)
Prima (st4) e dopo (st6):

- Meglio: Airwolf (E)/(U) titolo a 30/45 s (prima grigio), Magician (U) e
  prototipo con contenuto (prima nero), Solomon's Key (E) titolo (prima nero).
- Xexyz (U): prima grigio fisso, ora avanza (contenuto a 30 s) e crasha a
  circa 28 s: la pila Z80 cresce di frame `js_far` ripetuti (IY `$9271`,
  `$F875`, `$F8A7`, `$9268`). Il crash era già noto e instabile.
- Magic Johnson's Fast Break (U): prima grigio senza crash, ora grigio con
  crash deterministico a circa 20 s (salto a `$00AA`). Il gioco non
  funzionava in nessuna variante. Aperto.
- La similarità di `cmpb.py` segnala Airwolf/Solomon come "WORSE": falso.
  I riferimenti sono piccoli e uno schermo grigio o nero ottiene un
  punteggio più alto del titolo.

### Quota interprete sul set
Campionamento: dopo 20 s, 400 campioni ogni 13 ms; un campione conta se il
banco interprete è mappato in pagina 0. Il JIT gira nello stesso banco, quindi
la quota è interprete + JIT. 71 ROM misurate (Dragon Warrior 4 non compila).

- 51 su 71 sopra il 50%, 25 al 100%. 14 allo 0%.
- La quota segue la copertura statica: le ROM al 100% hanno da 199 a circa
  11k istruzioni tradotte, Mega Man (12k) è allo 0%.
- La quota non predice il guasto: sopra il 50% stanno 25 delle 34 ROM con
  contenuto in tutte e tre le schermate (20/30/45 s) e 20 delle 28 senza
  contenuto. Trolls, Sky Shark, Goal!, Pirates! sono al 100% e funzionano.
- Barbie riparata: 0% (prima 8%).
- Il set è quello delle ROM con vettore NMI in RAM: più codice in RAM della
  media, quindi la quota è sovrastimata rispetto all'intera libreria.

### Conclusione
Il JIT ampio (opzione 3) non è giustificato ora: la quota alta non distingue
le ROM che funzionano da quelle rotte. Le ROM rotte vanno diagnosticate una per
una (frame, NMI, mapper). L'opzione 4 resta utile per la velocità generale, ma
nessuna ROM del set la richiede come causa provata.

### Ancora aperto
- Xexyz (U) e Magic Johnson's Fast Break (U), vedi sopra.
- Dragon Warrior 4 (U): il build SUROM fallisce.

## Seconda verifica (2026-12-22, sera)

Set: le 12 ROM di `c4s` con più fallback (Thunderbirds 287 … DW2 36).
Campionamento ogni 20 ms per 28 s di `PC` e `cur_bank`; un campione conta
come interprete + JIT se `cur_bank == INTERP_BANK` e `PC < $8000`. Il byte a
`$0100` non basta: anche il codice tradotto dei banchi sta sotto `$4000`
(le quote della sezione sopra possono essere sovrastimate per questo).

- Quota interprete + JIT: 0–1% in 6 ROM; 11–25% in Last Ninja, Ultima,
  Frankenstein, Kickle Cubicle, Dudes With Attitude, Magic Johnson.
- Quasi tutto nel ciclo `il`; i blocchi JIT (`jit_cache`) non compaiono. Il
  JIT attuale compila solo sequenze lineari di load/store senza salti.
- Il resto è runtime (60–85%: `mem_rd`, PPU, attese): anche un JIT perfetto
  toglierebbe al massimo un quarto del tempo.
- `learn_jumps` fallisce su DWA e Magic Johnson ("New warnings or missing
  native targets"): un miss domina (DWA `$81F2`, 235k per run).

Causa: il vettore NMI punta in RAM (`$07FD`) e il gioco ci scrive
`JMP $80A5` (DWA) / `JMP $C1DB` (Magic Johnson). Il tracer non seguiva quel
gestore: tutto il corpo NMI veniva interpretato a ogni frame.
Correzione in `nestrace._ram_vector_targets`: le coppie `LDx #lo / STx v+1`,
`LDx #hi / STx v+2` vicine danno i gestori, tracciati come radici e usati per
`nmi_body`. Effetto: DWA 25% → 1% (da nero alla schermata titolo), Magic
Johnson 25% → 4% (6077 → 9354 istruzioni tradotte).

Regressione `rn/st9` (72 ROM con NMI in RAM, contro `st8`): 30 ROM cambiano
traduzione; contenuto a 30 s 49 → 53. Meglio: DWA, Rainbow Islands, Indiana
Jones, Solstice ×3, King's Quest V. Cool World ora nero a 12/20 s come il
riferimento NES. Solomon's Key (U) ok → Crash senza cambio di traduzione
(oscilla).

### Conclusione
Il JIT esteso resta non giustificato: le quote alte venivano da buchi di
copertura statica, che il tracer chiude a costo zero a runtime. L'app usa ora
**Learn jumps** come scoperta predefinita (fino a 3 round, si ferma al primo
che non aggiunge nulla), JIT runtime attivo, stack faithful scelto dal
traduttore; "Stop on miss" e la casella faithful sono tolti dall'app
(`make discover` resta da riga di comando).
