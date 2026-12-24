# GEMINI.md — PmCbDispecer (občanka a deník projektu)

## Co aplikace dělá
Windows 11 desktopová aplikace (Python 3.12 + PyQt6, Fluent `Setup.exe` přes Stavitele Aplikací) pro Forge of Empires.
Autopilot Cechovních bitev (CB) a Kvantových invazí (KI) pro české světy A–H (priorita Světa H). Klikání řídí povely,
které posílá prohlížečový skript **PmCbStit** (titulek okna `[CB:...]` + lokální most `127.0.0.1:17580`).

© 2026 Created by Pavel Mareš

## Architektura a klíčové soubory
| Soubor | Úloha |
|---|---|
| `main.py` | Vstupní bod (GUI + lokální server) |
| `src/autopilot_engine.py` | Hlavní smyčka autopilota, parsování povelů `OPEN:/PREP:/FIGHT:/BUILD:/NEXT:/STOP:`, telemetrie světů, WoL, F7–F9 |
| `src/autopilot_actions.py` | Kamera, zavírání oken bez Esc, vstup do CB, útok, **stavba Polních táborů** (`build_camp_in_sector`) |
| `src/win32_pixels.py` | GDI BitBlt skener (výřez 880×685) a pixelové detektory oken a tlačítek |
| `src/win32_input.py` | Win32 myš, kolečko, klávesa R, okna Chrome podle světa, displeje, spánek S3 |
| `src/multiworld_scheduler.py` | Plánovač více světů (priorita H, předávání mezi světy) |
| `src/server_api.py`, `src/mobile_web_html.py` | Lokální HTTP dispečer, PWA ovládání z mobilu |
| `src/browser_watchdog.py` | Údržba a restart Chrome s návratem do CB |
| `src/cb_trial_starter.py`, `src/cb_trial_pixels.py` | Automat startu CB před 8:00 a změna zkoušky `1–50` na další den u zapnutého světa přes klávesu `T` |
| `src/app_updater.py` | Vestavěná 1-klik automatická aktualizace programu přímo z GitHub Release `exe-latest` (mimo prohlížeč, SHA-256 + tichý restart) |
| `src/forge_hammer_sync.py` | Tichá okamžitá synchronizace JS modulů (`pm-cb-stit.js`, `pm-podhozy.js`) z GitHubu přímo do `D:\ForgeHammer\js` + kontrola `?v=${Date.now()}` v `inject.js` |
| `src/ki_autopilot.py` | Kvantové invaze |
| `src/worlds_meta.py` | Metadata světů A–H |
| `icon_gen.py` | Generátor 3D ikony bez textu |

### Stavba Polních táborů (BUILD)
- Povel ze Štítu: `BUILD:<id>:<doraz>:<x>:<y>:<needClicks>`.
- Python staví nejvýš `min(2, needClicks)` táborů. Před každým klikem `_camp_click_allowed` ověří, že nikdo nehlásí plno
  (telemetrie `campPid/campUsed/campWant` ze Štítu, pixely `count_occupied_camp_slots` = červené křížky ✖ nad budovami, vlastní počítadlo).
- `_ensure_budovy_list_at_top` + `budovy_list_scroll_state` zajistí, že seznam budov je nahoře (2. tlačítko Postavit = Polní tábor).
- Pauza na načítací štít FoE (0,34 s + 1,05 s + 1,40 s) a přerušení stavby při `PREP:/OPEN:/FIGHT:` jsou záměrné, neměnit.

## Poslední hotové změny
- 2026-12-24:
  - **Spolehlivé vytahování okna Chrome z pozadí / minimalizace ve Windows 11 při běhu v Tray (`--tray`):** ve `Win32Controller.bring_to_foreground` (`win32_input.py`) doplněny 64bitové Win32 typy `HWND` a odemčení zámku popředí Windows 11 (`ForegroundLockTimeout` přes neškodný `KEYUP` + `SwitchToThisWindow` + krátké zvednutí Z-pořadí `TOPMOST -> NOTOPMOST`); v `MultiWorldScheduler._read_world_live_state` (`multiworld_scheduler.py`) si plánovač podrží známý čas odemčení sektoru (`nextUnlockEpochSec`) i u minimalizovaného/uspaného okna Chrome na pozadí a vzbudí ho před odemčením i těsně po něm.
  - **Zachování zapnutého F9 / KI hlídání přes aktualizaci a automatická synchronizace s prohlížečem po restartu:** před spuštěním instalátoru aktualizace se do `config.json` uloží `resume_after_update` (`watched_worlds`, `active_world`, `ki_active`, `cbt_armed`) a nová verze v `main.py` hlídání okamžitě potichu obnoví bez pípnutí a bez stisku `F9`; v `MultiWorldScheduler.on_telemetry` (`multiworld_scheduler.py`) navíc Dispečer po jakémkoliv svém restartu automaticky převezme již běžící `armed: true` z otevřené záložky Chrome (i při `userArmSeq == 0`), takže nikdy nevznikne rozhození vyžadující `2× F9`.
  - **Trvalý start schovaný v liště u hodin (System Tray) + automatické spuštění po restartu Windows 11:** `main.py` i `Setup.exe --relaunch` spouští Dispečera rovnou schovaného v liště u hodin bez otevírání hlavního okna přes hru (včetně tiché aktualizace přímo z Tray menu bez kradení fokusu); přidána registrace `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (`PmCbDispecer.exe --tray`, přepínatelná v `gui_window.py` a čistě odebíraná v `Uninstall.exe`).
  - **Okamžitá synchronizace modulů Forge Hammeru (`D:\ForgeHammer\js`) + potvrzený kořenový certifikát `CN=Pavel Mareš`:** přidán modul `src/forge_hammer_sync.py`, který při startu Dispečera, každých 10 min na pozadí (přes GitHub API + `ETag` bez 5min CDN prodlevy), při kliknutí na `🔄 Aktualizovat` i těsně před každým restartem Chrome (`browser_watchdog.py` a `cb_trial_pixels.py`) stáhne nejnovější `pm-cb-stit.js` a `pm-podhozy.js` přímo do `D:\ForgeHammer\js` (včetně zálohy `%LOCALAPPDATA%\ForgeHammerUpdater`) a pohlídá v `inject.js` načítání s `?v=${Date.now()}` proti cache prohlížeče.
  - **Vestavěná 1-klik automatická aktualizace + Authenticode podpis `CN=Pavel Mareš` + dopočet denních bojů ze serveru (`battlesWon`):** přidán modul `src/app_updater.py` a tlačítko `🔄 Aktualizovat` v zápatí `gui_window.py` i v Tray menu (tichá kontrola každé 3 minuty i při obnovení z lišty, zelené zvýraznění `🟢 Je dostupná nová verze (1.0.XXX) — Aktualizovat`, stažení `Setup.exe` přímo přes Python mimo prohlížeč bez `Zone.Identifier` / blokace SmartScreen, ověření `SHA-256` proti `version.json` a spuštění `Setup.exe --silent --relaunch --wait-pid=...`); v `.github/workflows/build.yml` doplněno podepisování `PmCbDispecer.exe`, `Uninstall.exe` i výsledného `Setup.exe` přes `signtool.exe` (`WIN_CSC_PFX_B64` + `WIN_CSC_PASSWORD`, lokální 10letý certifikát `CN=Pavel Mareš` uložený mimo Git v `%LOCALAPPDATA%\PmCbDispecer\cert\`); v `_reconcile_world_fights_locked` přidáno sledování půlnoční základny `day_start_season_by_world` (pro 24. 12. 2026 na Světě H základna `25000` -> přesných `3095`+ dnešních bojů) a obousměrná synchronizace s prohlížečem včetně ruční úpravy `manualFightsStamp`.
  - **Oprava přičítání denních bojů při 2 otevřených záložkách téhož světa, půlnočního nulování a filtru vedlejší záložky:** v `_reconcile_world_fights_locked` (`autopilot_engine.py`) odstraněno chybné přičítání celého `raw_session` při poklesu mezi dvěma záložkami (sledování podle `tabId`, přímé čtení `fightsPersisted` z `localStorage` prohlížeče, ignorování dobíhajících včerejších paketů podle `fightsDayKey` o půlnoci a migrace na čistý `daily_fights_v2_by_world` se smazáním poškozené hodnoty); v `ingest_telemetry` odfiltrována vedlejší duplicitní záložka téhož světa ve městě (`WAIT:MIMO_CB`), když hlavní záložka běží v mapě CB (`gg`).
- 2026-12-23:
  - **Živá synchronizace zkoušky na další den (`selectedTrial`) ze hry a trvalý počet bojů (dnes + kolo CB):** v `cb_trial_starter.py` přidáno `sync_from_world_telemetry` (když hráč na PC ve hře změní nebo červeným `[X]` zruší zkoušku na další den, `selectedTrial == activeTrial` ihned vymaže `nextDayTrialsByWorld` a srovná uloženou zkoušku světa + denní expirace po půlnoci); v `autopilot_engine.py` přidáno `_reconcile_world_fights_locked`, takže denní počet bojů ani celkové boje za kolo CB (`seasonFights`) nikdy nezmizí po restartu Chrome.
  - **Změna zkoušky CB (`1–50`) na další den u zapnutého světa přes klávesu `T` (`set_next_day_trial`):** v `cb_trial_pixels.py` rozšířen `classify_cb_trial_screen` o rozpoznání všech 3 stavů karet (`SELECTABLE` = oranžové *Vybrat*, `ACTIVE` = dnešní *Aktivní*, `SCHEDULED` = *Aktivuje se o půlnoci* s červeným `[X]` — ověřeno na 5 screenshotech ze hry, včetně opravy prahu neaktivní šipky `|◀` na straně `1/17` a zavření okna horním modrým křížkem `[X]` bez `Esc`). V `cb_trial_starter.py` přidán neblokující automat `trigger_next_day_trial_async` (bez vypnutí F9: vstoupí případně z města do CB, zavře otevřené dialogy, stiskne `T`, nalistuje zkoušku `1–50`, potvrdí *Potvrdit* a zavře okno `[X]`), napojený na `/api/action` (`set_next_day_trial`), PyQt6 okno `gui_window.py`, PWA web `mobile_web_html.py` i mobilní aplikaci `cbdispecer`.
  - **Oprava zahozeného 2. kliku na prázdném `0/2` / `0/3` sektoru (`D2T`, `Stit=1/2 (server)`, `kliku=2`):** v `build_camp_in_sector` prodlouženo čekání na potvrzení kliku na `1,85 s` (včetně potvrzení ze serverové telemetrie Štítu), po potvrzení 1. tábora přidána uklidňovací pauza `0,45 s` na doznění načítacího štítu FoE před 2. klikem, zrušeno slepé přičítání `built_now += 1` při nepotvrzeném kliku a přidán 1 bezpečný opravný klik v otevřeném okně `Provinční budovy` (stále tvrdě zastropovaný na max. 2 obsazené sloty; při nepotvrzení se sektor blokuje jen na `2,5 s` místo `210 s` a uloží snímek do `diag/`).
  - **Oprava nedokončení 2. tábora na 3slotových i 2slotových sektorech (podle `dispecer.log`):** v `_should_abort_open_camp_build` zrušeno přerušování na `NEXT:OBLEH_*` (ponecháno `STOP:` a `NEXT:CHYBA_STAVBY`), aby předčasné `NEXT:` nikdy neuřízlo pauzu na štít mezi 1. a 2. táborem; v `count_occupied_camp_slots` zúženo pásmo čistě na červené křížky `[X]` nad budovami (`hdr_y + 25..74`, X `680..1334`, min. rozestup `180 px` — vylučuje falešné `occ=2` z červené střechy/praporku a křížku téže budovy na `1/3` sektoru jako `A2:T`); v logu stavby doplněn přesný počet odeslaných kliků (`kliku=`) a skutečný počáteční `occ_start`.
- 2026-12-22:
  - **Dotah pojistek stavby táborů a pixelových detektorů:** v `build_camp_in_sector` se po otevření okna Provinční budovy znovu načítá čerstvý serverový stav slotů (`getBuildings`) a případně sníží `max_clicks` (např. na sektoru 1/3 povolí nejvýš 1 klik -> 2/3); `_should_abort_open_camp_build` okamžitě ukončí stavbu i na `STOP:`, `NEXT:CHYBA_STAVBY`, `NEXT:OBLEH_HOTOV` a `NEXT:OBLEH_*` (mimo timeoutové `NEXT:OBLEH_ZKONTROLOVAN`). V `win32_pixels.py` rozšířeno pásmo `count_occupied_camp_slots` (`hdr_y + 112`, X `610..1344` po 3 px, rozestup 95 px) a v `budovy_list_scroll_state` zjemněn krok posuvníku na 1 px (`1334..1363`).
  - **Oprava zablokování na Stopce (např. A1:M s bílou rukou):** při modálním okně Stopka (`_handle_stopka`) Dispečer klikne Zrušit, uloží diagnostický snímek do `%LOCALAPPDATA%\PmCbDispecer\diag\`, zapíše zkratku sektoru a pošle Štítu `skipProvinceId` na 10 min (a lokálně blokovaný sektor v `OPEN:` už nekrade fokus okna).
  - **Oprava předčasného zastavení po 1. táboru (1/2 nebo 1/3):** Dispečer bere počet slotů ze Štítu jako brzdu pouze při zdroji `campUsedSrc == "server"` (nikoliv u optimistického odhadu `+1`, ani když na začátku chyběla telemetrie `js_used_start = None`). Při nehotové částečné stavbě (`0 < built_now < max_clicks` bez chyby) blokuje sektor jen na 2 s místo 25 s, aby stihl dostavět 2. tábor v okně `BUILD`.
  - **Trvalý log:** zápis do `%LOCALAPPDATA%\PmCbDispecer\dispecer.log` (s rotací po 1 MB) + jednořádkový souhrn každé stavby tábora.
- 2026-12-21: Oprava rizika 3. tábora na 3slotovém sektoru (strop kliků podle `need_clicks`, max 2 kliky, živá telemetrie slotů ze Štítu),
  pojistka proti posunutému seznamu Provinčních budov (kolečko nahoru, jinak stavbu přeskočí a sektor zablokuje na 90 s).
  Detektory ověřené na 8 screenshotech (dokončené i rozestavěné budovy, různé typy, prázdný prostřední slot).

## Plán / TODO
- Ověřit ve hře: stavba na 3slotovém sektoru se zastaví při 2/3, posunutý seznam se vrátí nahoru.
- Pokud by se objevil jiný layout okna Provinční budovy (jiné rozlišení než 1920×1080), přidat kalibraci.
