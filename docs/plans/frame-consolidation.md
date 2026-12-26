# Piano di consolidamento: frame di ritorno Z80 e pila 6502

Stato: fase 1 implementata (2026-12-22), fasi 2 e 3 non necessarie. Data: 2026-12-21.

## Problema

Il runtime tiene due pile: i frame di chiamata Z80 (`[ret]`, `[xret][ret]`,
`[xret][js_far][IY]`) e la pila 6502 emulata (`s6_ptr`, NES `$C100+S`).
Si allineano solo se ogni routine ritorna con RTS. Rompono l'allineamento:

- PLA/PLA per togliere il proprio ritorno e leggere argomenti in linea
  (T2 `$CA46`, Flying Warriors `$F062`, Barbie `$DDF1`, Panic `$F859`);
- uscita con `JMP (ptr)` o `PHA/PHA/RTS` verso un indirizzo salvato
  (Panic `$F79F`, Flying Warriors `$FCE7`).

Il frame Z80 del chiamante resta sulla pila: 6 byte persi per chiamata.
Dopo qualche migliaio di iterazioni lo SP Z80 scende fino a corrompere la RAM.

Misurato su Panic Restaurant: SP da `$FFBA` a `$FC52` in 4 s, 140 frame
`[DB03][0B82][FA04]` a 17 s, crash a 19,5 s. Stesso meccanismo in Barbie.

## Riparazioni attuali (per caso, non generali)

`js_ret` da pila 6502, `x_rts` finestra PHA..RTS, `rs_main` che scarta un frame
`xret` obsoleto (4 e 6 byte), `jmp_ret` per `JMP (ind)` dopo PLA/PLA, JSR verso
stub `JMP` di un dispatcher. Ognuna copre un solo formato di frame.
Panic, Barbie e Micro Machines Aladdin cadono fuori da tutte.

## Soluzione proposta: profondità S sui frame

1. Ogni JSR che crea un frame Z80 registra S (valore di `s6_ptr` prima di
   spingere il ritorno): `js_int`, `far_call`, e (fase 2) la `call` tradotta.
2. Ad ogni RTS dopo il pop del bersaglio da `s6_ptr`, rs_main scarta dalla
   cima i frame con S0 < S corrente (saltati dal chiamato), poi confronta il
   bersaglio solo con il frame rimasto. Questo sostituisce `rs_f4`, `rs_try6`
   e lo scarto xret.
3. `rs_far` (nessuna corrispondenza) non lascia più frame sopra al punto
   corrispondente alla profondità S.

### Fasi

- **Fase 1** (solo frame `js_far`, caso Panic/Barbie): formato
  `[xret][js_far][IY][S]`. Toccano `js_int`, `far_call`, `rs_interp`,
  `js_ret`, `x_rts`. Test: Panic Restaurant (SP stabile oltre 60 s), Barbie,
  T2, Flying Warriors, Trolls, Scheherazade.
- **Fase 2** (frame vicini `[ret]` del codice tradotto): +1 byte e un `ld` per
  JSR tradotto. Costa velocità e dimensione: misurare con `tools/z80size.py`
  prima di adottarla. Da fare solo se la fase 1 non basta.
- **Fase 3**: rimuovere i casi particolari superati; regressione 72 ROM.

### Verifica

1. `cd tools && python3 -m unittest test_mappers test_jump_tables`
   (1 errore noto `KeyError: 49155`).
2. Regressione 72 ROM (scratchpad `rn/runl.py`, confronto con `pl.cmp`).
3. Per ogni ROM del set con PLA/PLA + `JMP (zp)` (scansione statica, circa 50
   ROM: Xenophobe, Baseball Simulator, Rollerblade Racer, Startropics,
   Little Ninja Brothers, Superman, Heroes of the Lance, Mega Man, Ninja
   Gaiden...) misurare lo SP Z80 a 20/40/60 s.

### Rischi

- Cambia il formato dei frame in tutto il runtime (`rs_interp` legge IY a
  offset fissi).
- Crash Dummies e Xexyz oscillano già tra ok e Crash a ogni spostamento del
  layout: valutare la regressione con più di una esecuzione.
- Non verificato se il tag S serve anche fuori da `--faithful`.

## Implementazione (2026-12-22)

Fase 1, solo `--faithful` per `x_rts`/`ie_xr`, sempre per `js_fd`/`rs_main`:

- **Tag S**: il frame `js_far` è `[xret][js_far][IY][S]` (8 byte); S è la
  parola `s6_ptr` dopo il push del JSR. `df_z80` e `js_far` tolgono la parola.
- **`js_fd`** (prima di `far_call` in `x_jsr`): scarta un frame `js_far` morto
  in cima solo se S corrente ≥ il suo S **e** IY è lo stesso (stesso sito JSR).
  La regola solo-S è stata scartata: in Lolo 3 un frame vivo di un altro sito
  ha S uguale, e scartarlo dà schermo grigio.
- **`x_rts`**: con `[js_ret][IY][js_ret]...` sotto, se il frame sotto ha IY uguale
  al PC di ritorno e quello in cima no, scarta quello in cima (`xr_f0`);
  altrimenti riscrive IY (`xr_f1`, Scheherazade).
- **`rs_dead`** (`rs_main`, nessuna corrispondenza): un frame `js_far` a sp+6
  con S = S corrente − 2 è il frame del JSR il cui chiamato ha sostituito il
  ritorno (Little Ninja Brothers `$E2D3`, tabella in linea PLA/PLA + RTS):
  si scarta con la sua voce di `bstk`. Prima perdeva 8 byte per giro.
- **`ie_xr`** (`interp_entry`): `far_jump` mette `xret` sopra un frame `js_ret`
  quando codice tradotto ritorna con RTS in codice interpretato. Si scarta
  `xret` (+ `bstk`); se l'IY del frame `js_ret` è il bersaglio stesso
  (Lolo 3 `$A996`), quel JSR è ritornato: si scarta anche il frame.

Spazio: il blob comune finisce a pochi byte da `$FB00`; `rs_dead` ricade in
`rs_far` e la coda di `rs_try6` è stata accorciata per farci stare tutto.

### Risultati

- Regressione 72 ROM (`rn/st4`): solo i fallimenti già presenti
  (Dragon Warrior 4 build, Robocop 3, Target Renegade).
- SP Z80 a 20/40/60 s sulle 12 ROM PLA/PLA + `JMP (zp)`: stabile in tutte
  (Little Ninja Brothers `$FF90` contro crash a 10,7 s prima). Baseball
  Simulator 1.000 crasha prima di 20 s anche su HEAD.
- Unit test: invariati (1 errore noto).

### Fasi 2 e 3

- Fase 2 (S sui frame vicini `[ret]`) non serve: nessuna ROM del set perde
  frame vicini. Costerebbe 1 byte e un `ld` per JSR tradotto.
- Fase 3: `rs_f4`/`rs_try6` e lo scarto `xret` coprono frame senza tag S
  (`[ret]`, `[xret][ret]`) e restano necessari. Nessun caso rimosso.

## Crash nelle prime schermate (2026-12-22, secondo giro)

ROM nere o rosse a 12-45 s per crash. Correzioni, tutte nel ramo FAITHFUL
salvo dove indicato:

- **Alpha Mission** (`artifacts.py`): lo stub `call_nmi` cross-bank serve anche
  con l'interprete (`elif multi or interp`). Handler `None` ora scarta i 3
  byte del frame (`s6_ptr` +3) e ritorna; vettore IRQ in RAM (< `$2000`) va a
  `dyn_call`.
- **Gara su vblank** (`core.asm`): l'isr e `nmi_done` alzano il bit 7 di
  `ppu_status`, così un loop `BIT $2002` non perde il vblank consumato dall'NMI.
- **Bubble Bobble** (`rs_inint`): lo scheduler di task nell'NMI (`$CE8C`)
  carica la S del task e fa RTS a S − `ir_s6` = `$34`. Prima chiudeva
  l'interrupt; ora solo [2, `$20`) lo chiude, il resto va a `rs_main`
  (3 byte in meno della forma precedente).
- **A Boy and His Blob** (`translator.py`): `JMP $04AA` in RAM, che contiene
  `JMP ($04AB)` costruito a `$CA0E`. `ram_jump` → `rj_bad` → `dyn_call`
  lasciava un frame `xret` per salto. Con l'interprete il JMP in RAM ora va a
  `dyn_jump` (nessun frame).
- **Gauntlet 2** (`nestrace.py`): helper annidati con `.dw` in linea
  (`JSR $FD94` → `JSR $FE40`, che sposta il ritorno del chiamante del chiamante
  con `LDY #2`). `inline_skip` riconosce il JSR all'helper che fa PLA/STA/PLA/STA;
  `_adjusted_return` accetta `LDY #1..size`. Niente crash; la grafica del
  campo di gioco resta sbagliata (problema separato).
- **Athena** (`translator.py`): lo scheduler cooperativo (`$C36C`, ripresa con
  TXS/RTS `$C3A4`, yield `JSR $C329` + `JMP $C36C`) lasciava un frame Z80 di
  4 byte per yield. Lo stack scendeva sotto `$FE00` nella cache sprite
  (`SC_STAMP` `$FD00`) e il crash dipendeva dal contenuto della cache: anche
  HEAD perdeva, ma per caso non crashava. Stesso schema in **Solomon's Key**
  (round-robin, yield `$8DC3`, TXS `$8DD6` / RTS `$8DD8`): SP scendeva a
  `$FC74` e crashava a 12,5 s. Correzione: nelle build FAITHFUL ogni RTS in
  `stack_switch_rts` fuori da NMI/IRQ (`in_nmi` = 0) azzera stack Z80 e
  `bstk` prima di `rts_sw`; i ritorni veri restano in pagina 1. SP ora resta
  sopra `$FF90` per 30 s su entrambe; Athena arriva alla demo, Solomon al
  gioco. Un primo tentativo (azzerare su `LDX #$FF / TXS` a profondità 0)
  bastava per Athena ma non per Solomon e toccava il reset di ~40 ROM.

Provati e tolti:

- Rilascio di runtime su TXS nel translator: label duplicate nel codice
  clonato (`txs_cea2`) e `jr` fuori portata in Bubble Bobble.
- `cp 1` in `rs_inint` per Battletoads & Double Dragon: nessun effetto utile.

Aperti: Battletoads & Double Dragon (switch di task nell'NMI via `rts_sw` a
`$D252` più corpo NMI differito, resta sul logo o nero), Int'l Cricket
(serve `js_ret` con tag S), Ikari, Parodius, Rod Land, AD&D, Barbie Rev X,
Bases Loaded 2, Bugs Bunny Bash, Baseball Simulator (anche su HEAD).

Regressione `rn/c5` (61 ROM, contro `rn/c3`): 11 Crash → ok (Blob ×2,
Bubble Bobble ×2, Gauntlet 2, Pinball, Alpha Mission, Athletic World, Bible
Adventures); Athena ×2 ok → Crash, poi corretto come sopra.

Regressione `rn/st7` (72 ROM, contro `rn/st6`): Magic Johnson, Target
Renegade, Xexyz Crash → ok; Solomon's Key (E) ok → Crash (su `st6` era
fermo sul titolo), corretto come sopra. `rn/c4r` (146 ROM, senza base):
107 ok, 39 Crash.

## Terzo giro (2026-12-22)

- **MMC1, scrittura di reset** (`m1_reset` in `runtime/mapper.asm`): il bit 7
  azzera lo shift register e imposta anche `control |= $0C` (PRG modo 3).
  Robocop 3 imposta il modo 2, resetta e salta a `$C000` nell'ultimo banco:
  sparito il crash a 9 s.
- **Reset dello stack sugli RTS di switch** (`translator.py`, `ret_lines`):
  solo per gli RTS raggiunti dopo un TXS vero (`P.txs_switch_rts`, nuovo in
  `nestrace._stack_depth`). Applicato anche ai bersagli `P.extra` dava 26
  reset in Flying Warriors, 94 in Star Trek, 52 in Xexyz e li mandava in
  Crash. Ora 0/0/4; Athena 3, Solomon 2.
- **`nmi_dfr` solo verso la ROM** (`isr_nmi` in `runtime/core.asm`): Dance
  Aerobics, dopo un NMI con l'interprete mappato, aveva S più basso di 2; il
  runtime prendeva `$0000` come corpo differito ed eseguiva la pagina zero.
  Ora nessun crash a 30 s (schermo nero; causa dello sbilanciamento ignota).
- Stadium Events: dump difettoso, escluso.

Regressioni (albero con queste correzioni): `c5` → `c6` 52 ok / 9 Crash
(Ikari (E), Athena ×2 Crash → ok); `st7` → `st8` 67 ok / 4 Crash / DW4 non
compila (Solomon's Key Crash → ok; FW, Star Trek, Xexyz corretti dalla
restrizione `txs_switch_rts`); `c4r` → `c4s` 115 ok / 31 Crash (CnD2, DW2,
Ghoul School, Mega Man 4, NES Open ×2, Pacmania, Snoopy, Twin Cobra
Crash → ok; Xexyz oscilla).

Aperti: Robocop 3 crash deterministico a 36 s (`bad=$00F4`: stato `$865D`
della macchina a stati del banco 5, mai raggiunto su NES; S più alto di 3
già prima), CnD2 grigio, Pacmania nero.

## Quarto giro (2026-12-23)

- **Dispatcher a tabella con il byte basso in X** (`is_engine` in
  `tools/nestrace.py`): Adventure Island 3 chiama `JSR $FF84`, uno stub
  `JMP $EF63` verso un dispatcher a tabella di parole inline che tiene il byte
  basso in X (`TAX`/`STX`) invece che sulla pila (`PHA`/`PLA`). Non era
  riconosciuto come engine: ogni `JSR` diventava `call` e lasciava un frame
  Z80 di 8 byte. SP scendeva fino a SC_STAMP, crash a ~13,5 s. Ora le 8
  chiamate sono `jp`; SP resta tra `$FF9E` e `$FFE6`. Test in
  `tools/test_jump_tables.py`.
- **RTS di switch con bersaglio a runtime** (`translator.py`, `ret_lines`):
  in FAITHFUL, se l'RTS non è in `P.txs_switch_rts`, esce con
  `jp rs_resume` invece di `jp rts_sw`: ritorna attraverso il frame del
  chiamante quando c'è (Immortal, Sword Master: Crash → ok). `rr_n` resta 4.
- Provato e scartato: `jmp_ret` che scarta i frame sopra il ritorno.
  Il blob runtime finiva a `$FB54`, 84 byte oltre `$FB00` (liberi ~7 byte).

Regressioni sulle 146 ROM: `c4s` 115 ok / 31 Crash, `c4t` 112 / 34,
`c4u` 116 / 30 (Adventure Island 3, Immortal, Sword Master, Casino Kid
Crash → ok). I 4 timeout di `c4u` erano istanze openMSX bloccate insieme;
rilanciati due volte: Skate or Die 2, Star Soldier, Star Wars ok, Stadium
Events Crash (dump difettoso). Set mirato da 12 ROM (`g3`): stessi stati di
`g2` tranne Adventure Island 3 ok.

Aperti: Dragon Warrior 2 e Ghoul School (ok in `c4s`, Crash in `c4t`/`c4u`,
oscillano con lo spostamento del runtime), Xexyz, Solomon's Key (U),
Robocop 3 (36 s), CnD2 grigio, Pacmania nero.

## Quinto giro (2026-12-23)

- **PHA/PHA/JMP (ind) interpretato** (`x_jmpi`, non FAITHFUL): se in cima
  alla pagina 1 c'è l'indirizzo dopo il `JMP` meno 1, è una chiamata come
  nel codice tradotto. Spinge un frame `[jp_ret][IY]`; `jp_ret` ripristina IY
  e fa S += 2. `x_rts` ora riconosce anche `jp_ret` e `rts_empty` in cima
  (`xr_emp`/`xr_em2`). Mario is Missing: Crash → ok.
- **JSR in bank ignoto verso routine inline unica** (`inline_callee` in
  `tools/nestrace.py`, `jp dyn_jump` in `translator.py`): Three Stooges ok.
- **Slot di tabella JMP tra le entry extra** (`tools/nestrace.py`): un'entry
  `JMP abs` con un altro `JMP abs` a ±3 si raggiunge con `JSR`/`JMP (ind)`,
  non come entry di task. Prima veniva percorsa come "switched" e il suo
  RTS diventava `jp rts_sw` (Ivan Ironman: trampolino `JSR $8000`,
  `JMP ($22)`, `$8060 JMP $B376`, RTS a `$B40E` verso `$0000`). Ivan: ok.
  Test `test_jmp_table_slot_is_not_a_task_entry`.

I risultati di `c4u` non sono affidabili: senza `set vsync off` in
`tools/omsx/run.tcl`, con il display in stop, l'emulatore si bloccava e
risultava "ok". Casino Kid, Gumshoe e Stadium Events vanno in crash anche su
HEAD. Regressione `c4v` (dopo `vsync off`): 122 ok / 24 Crash.

## Sesto giro (2026-12-24)

Nuovo modello per i build FAITHFUL, provato in una copia separata e ora nel
progetto: lo stack 6502 è l'unica fonte dei ritorni, e gli NMI arrivano nei
punti in cui arriverebbero su un NES. Le correzioni caso per caso sui frame
Z80 dei build FAITHFUL, descritte nei giri precedenti, non servono più.

- **Ritorni** (`rts_sw` in `runtime/core.asm`): `JSR` scrive l'indirizzo in
  pagina 1 e salta, `RTS` lo rilegge da lì. La pagina `RC` (`$FE00`) ricorda
  l'indirizzo Z80 di ogni posizione dello stack; se non corrisponde si passa
  da `dyn_jump`. Sullo stack Z80 non resta nessun frame, quindi niente perdite.
- **Interrupt** (`int_run`, `ctx_save`, `ctx_go`): il PC spinto è una maniglia,
  uno di 8 indirizzi dove il gioco non ha codice (`handle_window` in
  `tools/artifacts.py`, scelti gioco per gioco). Se il gestore passa a un altro
  task, il programma fermato resta in uno di 8 slot e un salto alla maniglia lo
  riprende. Un gestore che non torna più diventa il programma principale
  (`go_main`). La posizione delle maniglie conta: sotto `$8000` Tecmo Bowl
  mostra la sua schermata di errore, a `$FFxx` Treasure Master (`$F068`) crede
  di avere interrotto la propria routine di cambio banco e la richiama.
- **PC vero nei punti d'attesa** (`idle_pc`, `at_wait`): se l'NMI ferma il
  programma in un ciclo d'attesa noto, sullo stack c'è il PC 6502 vero. 19 ROM
  leggono quel PC; Dragon Warrior (`$FE6D`) lo confronta con il proprio ciclo e
  senza restava nero. Vale solo se anche S è quello dell'attesa: in Legends of
  the Diamond (`$80C8`) l'NMI può cadere mentre l'interprete esegue l'`RTS` del
  ciclo, con l'indirizzo già tolto dallo stack. Il segno "in attesa" da solo non
  basta: dopo un'attesa interpretata resta acceso per qualche salto (King of
  Kings), e va spento se l'NMI trattenuto è appena girato (Xexyz, Days of
  Thunder).
- **NMI trattenuti** (`isr`, `idle_poll`, `ij`): il vblank aspetta che il
  programma principale sia in attesa. Nel codice interpretato l'attesa si
  riconosce a run time: stesso salto con gli stessi A, X, Y per la terza
  volta. Senza attese l'NMI parte dopo 1024 salti interpretati, e dopo 255
  vblank non viene più trattenuto (Castle of Dragon). Nei giochi con attese
  note, dopo l'accensione dell'NMI il programma ha 3 frame per arrivare alla
  prima (Spider-Man - Return of the Sinister Six: il gestore salta tramite un
  puntatore in RAM non ancora scritto).
- **Un frame al programma tra due NMI forzati** (`isr_old`): dopo 8 vblank senza
  attese l'NMI gira comunque in mezzo al lavoro del programma. Se il gestore
  dura più di un frame, ne partivano tre di fila e al programma restava 1 ms
  ogni 65 (Devil World: l'NMI finiva per cadere nel dispatcher `$E026`, che usa
  gli stessi byte del gestore). Ora il frame dopo un gestore lungo è del
  programma.
- **Un solo NMI in coda dietro un gestore lungo** (`isr_busy`): ne restavano
  due, che poi giravano di fila. Simpsons - Bartman Meets Radioactive Man
  (`$F0E0`) aspetta che il contatore dei frame sia un multiplo di 8: ne vedeva
  un valore sì e uno no, solo dispari, e restava nero per sempre. WWF
  Wrestlemania Challenge ora ha pause nere molto più brevi.
- **NMI trattenuti e mai attesi** (`isr_now`): se il programma non arriva a
  un'attesa entro 8 vblank, ora gira un solo NMI e gli altri si perdono. Prima
  partivano tutti e nove di fila a metà del lavoro. In Ms. Pac-Man il gestore
  svuotava la coda video (`$9B24`) oltre l'ultima voce completa e si bloccava.
  Anche Michael Andretti's World Grand Prix non diventa più nero.
- **Cache degli sprite** (`spr_update` in `runtime/ppu.asm`): 0 è il segno delle
  posizioni mai usate, ma il contatore dei passaggi ci tornava ogni 256. Se i
  primi sprite di un gioco comparivano proprio in quel passaggio, tutte le 256
  posizioni sembravano occupate e `su_find` girava per sempre, con lo schermo
  fermo. Dipendeva dal caso: visto in AD&D Dragon Strike, ma poteva capitare a
  qualunque gioco, anche nella 1.7.
- **Un solo NMI per attesa fuori dal ciclo principale** (`nmi_late`,
  `idle_s`): gli arretrati si recuperano tutti solo se l'attesa ha lo stesso S
  della precedente. Simpsons World aspetta un NMI durante un caricamento; con
  tre di fila il gestore sovrascriveva il codice copiato nella pagina sprite.
- **Ritorni fedeli per tutti** (`build` in `tools/nes2msxtr.py`): prima il
  translator sceglieva gioco per gioco se tenere i ritorni solo sullo stack
  Z80, e quando indovinava male il gioco andava in crash (Monopoly, Ferrari,
  Widget, Devil World, International Cricket, Section Z). Sui 227 giochi che
  usavano ancora quel modello la prova completa ha dato 4 crash in meno e 4
  giochi neri che ora mostrano l'immagine; anche Arch Rivals e Flight of the
  Intruder hanno titoli corretti. Costo misurato su 24 giochi: da 0 a 4% per
  quasi tutti, 10% Track & Field, 16% Gradius. L'opzione `--faithful` non serve
  più. Il vecchio modello resta nel codice solo per i test unitari.
- **Video con NMI più lunghi di un frame** (`isr`): `chr_flush` gira anche
  quando il vblank cade dentro il gestore. Ultimate Air Combat non mostrava lo
  sfondo; Contra e Castlevania ora perdono meno NMI.
- **JIT** (`runtime/jit.asm`): dal 19 dicembre il segno "valido" dei blocchi
  non veniva scritto, quindi ogni blocco era ricompilato a ogni passaggio. Ora
  la cache funziona, e la sua chiave contiene anche la modalità PRG del mapper.
- **Modalità PRG 1 di MMC3** (`tools/translator.py`): le letture da
  `$C000-$DFFF` fatte da fuori quella finestra erano costanti o andavano al
  banco fisso (`rom_rd1`), ma in modalità 1 lì c'è R6. Ora passano da `rom_rd`
  quando il gioco può cambiare modalità, con la stessa regola dei salti
  (`mapper_dynamic`). Startropics confronta `$C000` con il numero di banco e si
  fermava apposta; Super Mario Bros. 3 restava su uno schermo vuoto. Nessun
  costo di velocità nei 13 giochi misurati. Chi scrive la modalità 1 usa
  anche i ritorni FAITHFUL: Startropics 2 ora parte, Star Wars mostra
  l'immagine 25 secondi prima. Riguarda 12 ROM che erano ancora semplici.
- **Azzeramento di MMC1 con `INC $FFFF`** (`tools/translator.py`, `rmw_w` in
  `runtime/interp.asm`): un'istruzione che legge, modifica e scrive fa due
  scritture, e MMC1 accetta solo la prima, con il valore vecchio (`$FF`:
  azzera il registro). Il runtime scriveva solo il risultato, `$00`, che
  entrava nel registro come un bit in più. 219 ROM MMC1 contengono questa
  istruzione. Bill & Ted e Rocket Ranger non mostravano niente.
- **RTI verso un altro PC** (`rti_out`, `rti_pc` in `runtime/core.asm`): se il
  gestore cambia il PC nel frame dell'interrupt, il programma fermato resta in
  uno slot. Se il codice nuovo salta alla maniglia prima di un altro interrupt
  (il driver audio di Mega Man 3-5), da lì in poi quel codice conta come parte
  dell'interrupt (`tail_ok`); altrimenti lo slot va perso (Mad Max `$F2D4`).
  Cercare la maniglia in pagina zero non funziona: Simpsons World ha un -4
  (`FC FF`) tra i suoi dati. Il PC si legge subito, prima degli IRQ di riga
  dello stesso frame (Bases Loaded 4).
- **S preso in prestito** (`txs_rt`): `TSX` / `LDX #$FF` / `TXS` / `PLA`…, il
  trucco per leggere dati dalla pagina 1, faceva credere che il gestore avesse
  lasciato l'interrupt, quando i byte letti superavano `$01FF`. Il resto del
  gestore girava come programma principale e poteva essere interrotto a metà
  da un altro NMI. Trovato con Bases Loaded 4 (`$C4CF`).
- **Gestori che aspettano un IRQ di riga** (`idle_hnd`, `idle_loops`): gli IRQ
  MMC3 girano dopo il gestore NMI, quindi l'attesa era infinita. Ora quel
  gestore diventa il programma principale (Bucky O'Hare `$FBD9`).
- **Ritorno con un banco diverso** (`rs_key`): se nel banco ora mappato non c'è
  un `JSR` in quel punto, il chiamante era una copia in RAM (Wizardry `$876B`)
  o il gioco ha lasciato il banco sbagliato perché qui è più lento (Bigfoot
  `$84E6`). In entrambi i casi il ritorno va al codice che ha chiamato.
- **Scrittura di `$8001`** (`mm_8001`): i registri tornano al loro valore prima
  di `ei` (Bases Loaded 4 `$C1E1`).
- **Ricarica dei CHR** (`isr`, `chr_late`): non mentre un gestore è ancora in
  corso, ma quando finisce. La barra di stato di Mickey Mousecapade cambia
  banco e lo rimette a posto a ogni frame, e le ricariche non finivano mai. Con
  MMC3 si ricarica comunque a ogni vblank: il set dell'ultima fascia dello
  schermo può essere vuoto (Ren & Stimpy).
- **Tracer** (`tools/nestrace.py`): dispatcher dietro uno stub `JMP` anche
  fuori da MMC3 (Bionic Commando: da 1.827 a 18.419 istruzioni tracciate);
  niente più ciclo infinito su un salto condizionato verso se stesso
  (Startropics).
- Altri: S preso solo in prestito con `TSX`/`TXS` (Tiny Toon 2, Zen), flag di
  vblank dopo gli IRQ di riga (Low G Man), cicli di ritardo `DEX`/`DEY`
  eseguiti in un colpo solo, `--no-interp` sulle schede senza banchi.
- **Test**: `make test` era rotto da qualche giorno (import di `bg_vram` in
  `compare.py`, formato dei blocchi in `test_jit.py`). Ora passa tutto.

Libreria (1089 ROM, 45 s ciascuna):

| Verifica | Convertiti | In crash | Senza immagine |
|---|---:|---:|---:|
| 19 dicembre | 1017 | 158 | 234 |
| 21 dicembre | 1018 | 133 | 164 |
| 22 dicembre | 1028 | 102 | 161 |
| 24 dicembre, versione 1.8 | 1028 | 5 | 19 |
| 25 dicembre, versione 1.9 | 1028 | 3 | 11 |
| 26 dicembre, versione 1.10 | 1028 | 4 | 10 |

Aperti, con la causa se nota:

- Tessere cambiate a metà schermo (MMC3: Bucky O'Hare, Might and Magic): il
  runtime usa un solo set CHR per frame. 85 dei 282 giochi misurati lo cambiano
  in almeno il 5% dei frame. Proposta: due set di tessere e una copia della mappa per fascia.
- Super Jeopardy e Beauty and the Beast (E): attesa dentro un gestore
  interpretato, che `ij` non riconosce.
- Attack of the Killer Tomatoes: crash durante l'avvio, anche ora che gli NMI
  trattenuti non partono più tutti insieme. Causa da rivedere.
- 3-in-1 (E): `RTI` verso `$E376`, crash in ogni versione provata.
- Neri dopo il titolo, causa non cercata: Teenage Mutant Ninja Turtles 3 (il
  gestore NMI è quasi tutto interpretato, quindi lentissimo), Star Trek - The
  Next Generation, Isolated Warrior. Nella 1.7 non andavano meglio (crash, nero,
  tessere rovinate).
- Flight of the Intruder: crash a 44,5 s. Il gestore chiama `$81F9` nel banco
  4, ma l'NMI trattenuto arriva dopo che il gioco ha cambiato banco.
- Tecmo World Wrestling (due ROM): il vettore NMI `$BF00` è nella finestra
  commutabile, e il programma principale finisce nei dati a `$CC1C`.
- Fantasy Zone: il gestore NMI resta in un ciclo a `$C6AD`-`$C6B1`, causa non
  cercata.
- Cobra Triangle, Snake Rattle'n Roll, Solstice (E), Dracula: neri a lungo
  mentre convertono le tessere in CHR RAM. È lentezza, non un blocco.
- Attese che chiamano una routine (`JSR` casuale / `LDA $01` / `BNE`, Panic
  Restaurant `$FA49`): `idle_loops` non le riconosce e l'NMI arriva in mezzo al
  lavoro. 349 giochi su 1028 non hanno attese note; in un campione di 21 lo
  schema con il `JSR` c'è in 3. Criterio possibile: l'uscita dipende da un byte
  che il gestore scrive e il ciclo no.
- Partono tardi: NES Test Cart a 40 s, Port Test Cartridge a 50 s, NES Open a
  55 s, Mickey's Safari in Letterland a 60 s, Cartoon Workshop a 70 s, Ultima -
  Exodus a 90 s.
- Rolling Thunder, King's Quest V e Wayne Gretzky Hockey mostrano l'immagine
  solo a tratti (provati fino a 100 s). Causa non cercata.
- Nessuna immagine in 100 s, causa non cercata: Probotector 2 (E), Stealth ATF
  (due ROM), Jordan vs Bird, Micro Machines (Aladdin). In Mesen funzionano.
- Non sono difetti nostri: Stadium Events, Bugs Bunny Birthday Bash (Prototype)
  e Pro Action Replay restano vuoti anche in Mesen.
- Da togliere: il modello semplice nel translator e nel runtime.

## Settimo giro (2026-12-25)

Tema: schermi rossi rimasti e blocchi di caratteri sbagliati. Il dettaglio del
nuovo disegno dei tile è in `docs/TECHNICAL.md` ("Switched CHR ROM").

- **Tile per zona** (`runtime/vid.asm`): sulle schede che cambiano la CHR ROM
  ogni riga usa i banchi della zona di schermo in cui si vede. Prima c'era un
  solo set per frame, quindi quadro e barra di stato si rovinavano a vicenda.
- **Split sprite 0**: riconosciuti anche `LDA #$40 / BIT $2002` (Back to the
  Future), `LDA $2002 / ASL` (Blades of Steel) e l'attesa con un flag che la
  annulla (Fantasy Zone `$D1F4`). Sotto lo split valgono scroll, tavola e colori
  propri, fino a quando il gioco spegne il video (Castelian).
- **Bit 8 dello scroll verticale**: il V9990 lo legge solo a inizio frame. Con il
  mirroring orizzontale le righe che servono sono copiate nell'altra metà della
  mappa.
- **Attese del vblank** (`idle_vbl`): `LDA $2002 / BPL` con l'NMI acceso ora è un
  punto in cui l'NMI trattenuto può girare (Greg Norman's Golf Power `$DB66`).
- **Attese dentro un gestore**: riconosciute anche nel codice interpretato
  (Fantasy Zone `$C6AD`).
- **Punti d'attesa attraversati al volo** (`pass_n`): un ciclo passato una volta
  sola, senza NMI trattenuti, non conta più come attesa del programma principale.
  T&C Surf Designs 2 riceveva un NMI ogni 9 frame.
- **Gestori dietro un puntatore in RAM** (`_ram_ptr_handlers`): `JMP ($04DB)` con
  il puntatore scritto in due metà (Back to the Future).
- **MMC1**: il cambio banco ripetuto identico in ogni banco prosegue nel banco
  nuovo (Stealth ATF `$8004`); il vettore NMI può stare in un banco pari (Tecmo
  World Wrestling, banco 4).
- **Cicli dentro un gestore**: lo stesso salto conta come attesa solo dopo 64 giri
  uguali. Con 3 anche la lettura del joypad sembrava un'attesa (Mickey's Safari
  `$E445`, Indiana Jones Taito).
- **Tavola dello sfondo diversa sotto lo split** (CHR RAM e NROM): la riga di
  confine si calcola nella mappa, anche con scroll verticale. Se le stesse righe
  servono sopra e sotto, vale la tavola della parte più grande (Prince of Persia,
  Super Glove Ball).
- **Fire Hawk** (mapper 71): `$9000` sceglie la nametable e non il banco. Prima il
  gioco finiva nel banco sbagliato.

## Ottavo giro (2026-12-25)

Tema: crash rimasti e prova dei livelli.

- **Prova dei livelli** (`tools/level_check.py`, `tools/omsx/level.tcl`): Mesen
  esplora il gioco da stati salvati e l'MSX riparte dagli stessi punti con lo
  stesso input. Descrizione in `docs/TECHNICAL.md` ("Level test").
- **PLA/PLA** (Ren & Stimpy `$8731`): le due istruzioni non si uniscono più se un
  salto arriva sulla seconda. Prima quel salto perdeva un PLA.
- **Controllo del vblank dentro un caricamento** (`load_check`, Bigfoot `$EFAB`):
  `LDA $2002 / BPL` attorno alla chiamata al sonoro, in un ciclo che scrive
  `$2007`. Qui il caricamento dura più frame che sul NES e il sonoro perdeva il
  banco da ripristinare: il salto ora è sempre preso.
- **Banchi del compito ripreso** (`ir_back` in `ctx_go`, Mega Man 4 (E) `$88A2`):
  il codice fermato da un NMI ritrova i banchi R6 e R7 che aveva.
- **2048 salti interpretati** prima di un NMI trattenuto, erano 1024 (Flight of the
  Intruder `$CAB7`: 1024 giri con un banco che l'NMI non si aspetta).
- **Split sprite 0**: riconosciuti anche `LDA $2002 / ASL / ASL / BCC` (Heroes of the
  Lance, Dungeon Magic, Ultimate Basketball) e l'attesa con contatore e uscita in
  avanti (Challenge of the Dragon `$8394`).
- **IRQ del DMC** (`dmc_arm`, `dmc_run`, `dmc_apply` in `runtime/apu.asm`): usato come
  timer da Mig-29, Silent Service e Bee 52, che senza restavano fermi. Attivo solo
  se il gestore IRQ scrive `$4010`; Castelian aspetta l'NMI dentro il gestore e
  va meglio senza. Nessuno spazio nei runtime MMC1 e MMC3.
- **MMC1 da 32K in modo 32K** (`m1_pm`, `P.m1flat`): vale come modo 3 con il banco 0;
  prima quasi tutto il codice era interpretato. Con il banco 0 all'accensione e i
  puntatori NMI caricati in X e Y prima di una JSR, Snake Rattle'n Roll passa da
  791 a 9810 istruzioni tradotte e non si ferma più. Migliorano anche Adventures
  of Lolo e Airwolf.
- **Banco al reset** (`P.start` in `_bank_flow`): si aggiunge ai banchi provati, non
  li sostituisce. Da solo toglieva il codice degli altri banchi a Metroid (E),
  Bases Loaded e Xexyz.
- **Codice in RAM che si modifica** (`_patches_itself`, Digger T. Rock `$0100`): il
  testo in ROM non è quello che gira, quindi resta all'interprete. 14 giochi.
- **S usato come puntatore ai dati** (`LOW_S`, `low_s` in `runtime/core.asm`,
  Battletoads Double Dragon `$A089`): un NMI con S vicino a 0 scriveva sopra la pila
  vera. Ora quell'NMI salta. Se S è basso anche al vblank dopo, per 128 vblank non
  si salta più. Escluso dai runtime pieni (MMC3, e MMC1 con CHR ROM a banchi).
- **Fermi nascosti**: `level.tcl` usava `min()`, che il Tcl di openMSX non ha, e
  quattro fermi risultavano "ok". Corretto, e tutti i risultati ricontrollati.
- **Ancora aperto**: 3-in-1 (E) si ferma e NES Play Action Football mescola il campo
  (scheda diversa da quella dell'intestazione; il secondo è un mapper 118). Split
  a tempo, con un ritardo contato e senza sprite 0: riquadro dei dialoghi di Circus
  Caper (`$F060`), strada di Al Unser Jr., titolo di Snake Rattle'n Roll. Giochi
  con molto codice mai scoperto sono lenti nei livelli (NASCAR Challenge, Flight of
  the Intruder, Cobra Triangle): `misses-<n>.txt` elenca gli indirizzi.

## Nono giro (2026-12-25): i giochi fermi nei livelli

- **Attesa dell'IRQ di riga dentro l'NMI** (Gauntlet 2 `$FFEF`): il ciclo conta le
  letture ed esce al cambio. `idle_loops` ora lo riconosce (`self.counted`) e
  `idle_hnd` lascia finire l'NMI.
- **Attesa fra l'NMI e l'ultimo IRQ** (Red October `$B385`, `$0584` = 0): gli IRQ
  giravano subito dopo l'NMI e il programma non vedeva mai lo zero. Con `IRQ_WAIT`
  girano dopo che ha guardato. Lo spazio viene da `irq_note`, spostato nel
  segmento video.
- **Puntatori dei `JMP (ptr)`** (`_pointer_values`), file di `JMP`, parole dopo la
  `JSR` che sono indirizzi di compiti (`_keeps_inline_word`), trampolino in RAM di
  Digger T. Rock (`_bank_thunks`).
- **Modo PRG 1 dell'MMC3 e modo 2 dell'MMC1**: `$8000` è fisso, ma quel codice era
  sempre interpretato. Il modo dell'MMC1 scritto in un ciclo non era riconosciuto
  (Kid Niki `$FFD6`).
- **Pagina dell'AxROM**: la mappa si rifaceva (0,11 s) a ogni cambio di pagina, anche
  se il gioco tornava su quella già disegnata (Digger T. Rock, a ogni frame). Ora
  conta solo la pagina con cui il programma finisce il frame (`ax_shown`).
- **openMSX nascosto** (`tools/omsx/run.sh`): su macOS usa una copia dell'app senza
  icona nel Dock, che non prende mai il primo piano.
- **Codice raggiunto solo da tabelle di puntatori**: l'analisi dei banchi partiva
  solo dai vettori, quindi i salti di quel codice restavano a banco ignoto. Ora
  passa anche di lì, e dopo le chiamate che solo l'NMI fa tornare (Wizardry
  `$FCB8`). Istruzioni tradotte: Hammerin' Harry da 5425 a 17852, Wizardry da 3110
  a 18855, Greg Norman da 12021 a 20751.
- **Byte in linea contati da una routine di aiuto** (Wizardry `$EB01`, `$E161`).
- **Tabella dei salti in quattro segmenti**: due non bastavano più a Might and
  Magic e a Tecmo Super Bowl.
- **Esito dei tre giochi**: Hammerin' Harry 1,33-1,59 volte il tempo del NES e
  Wizardry 1,16-1,34; Greg Norman non è fermo, crea il percorso in 3-5 volte il
  tempo del NES.
- **Punti di livello con la RAM della cartuccia spenta**: lo stato conteneva solo il
  bus (11 punti su 152 con quella RAM). `level_check.py` ora la legge direttamente.
- **Misura sul codice eseguito**: il numero di istruzioni tradotte inganna, perché
  conta anche codice finto in banchi sbagliati. Ora si confronta il codice
  tracciato con quello che Mesen esegue davvero (contatori di accesso). Byte
  eseguiti e non tradotti, su 337 giochi: da 1.201.401 a 653.650.
- **Regole nuove del tracer** nate da quella misura: banco riletto dalla sua copia in
  RAM (`_bank_mirrors`), bit ignoto della porta seriale dell'MMC1, tabelle con una
  colonna per il banco, tabelle in linea che un altro banco chiama a metà.
- **Istruzione a cavallo di `$9FFF`** (Rampart, crash in un livello): gli operandi
  erano letti dal banco sbagliato. Ora la esegue l'interprete, e il passaggio da
  `$8000` ad `$A000` cerca il banco mappato in quel momento.
- **Driver sonoro interrotto due volte** (Mega Man 3 prototipo, crash in un livello):
  un IRQ in attesa alla fine dell'NMI azzerava `tail_h`, quindi l'NMI seguente
  non aspettava il driver e il ritorno al programma andava perso. Ora lo azzera
  solo l'NMI.
- **NMI prima che il driver parta** (Mega Man 3 prototipo, altro crash in un
  livello): un vblank arrivato durante l'handler partiva appena finito, quando il
  codice a cui l'RTI salta non aveva ancora eseguito nulla. Il driver legge da `$7C`
  il PC a cui tornare, e il nuovo NMI lo riscriveva. Quell'NMI ora si salta.
- **Limite di RAM** (`--ram-kb`, 512 per default): con il codice in più 44 giochi
  superavano i 512K del turboR (Super Mario Bros 3 da 496K a 816K). Il codice meno
  sicuro resta all'interprete (`drop`). Anche 74 degli 81 giochi che
  già superavano i 512K ora ci stanno, più lenti. `RAM_KB=1024` li fa andare a
  velocità piena.
- **Spazio del runtime**: l'MMC3 con CHR RAM aveva 2 byte liberi. Trenta `jp` sono
  diventati `jr` e lo schermo di `crash` sta nel banco dell'interprete.
- **Codice da lasciare all'interprete** (`by_use`): il primo criterio, la distanza
  dai vettori, a 512K toglieva codice che gira a ogni frame (Destiny of an Emperor
  `$C876`, 3 volte più lento). Ora conta quante volte il codice gira, stimato dal
  flusso. Misura con i contatori di esecuzione di Mesen, 107 giochi: istruzioni
  eseguite che restano fuori dal 16,0 % al 2,8 % in media. Con l'ordine ideale
  sarebbero 0. Da solo peggiorava 5 giochi (Crystalis da 1,0 a 1,75, Dragon Strike,
  Battle Chess): `by_worth` tiene 7 parti di quest'ordine e 3 di quello vecchio.
  Restano RC Pro-Am 2 (32 %), Bases Loaded 4, Star Trek, Solar Jetman e Ironsword
  (6-15 %). Provati senza guadagno: altri pesi per tabelle, banchi ignoti e copie
  del vettore NMI, altri modi di unire i due ordini.
- **Banchi pieni**: il taglio toglieva un banco intero alla volta (Tecmo Super Bowl:
  7079 istruzioni invece di 8933). Ora riempie i banchi che ci stanno e poi lima.
- **Rientro dall'interprete** (`back_in`): cerca il codice tradotto solo ai salti e ai
  branch presi, e quei bersagli non erano nella tabella.
- Resta: la copia di Greg Norman a `$8062`, che cambia banco a metà routine, è
  interpretata (circa 1,3 s per percorso).
