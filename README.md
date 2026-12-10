![Version](https://img.shields.io/badge/version-1.4.0-blue.svg)
![Home Assistant](https://img.shields.io/badge/home%20assistant-2026.10%2B-orange.svg)

# Avancerad Elbilsladdning (`smart_ev_charging`)

**Avancerad Elbilsladdning** är en modern Home Assistant Custom Component (2026-standard) för smart, händelsestyrd och pålitlig styrning av **Easee-laddboxar** tillsammans med kvartsspotpriser från **Elpris Kvart**.

Integrationen är byggd för att fungera friktionsfritt i vardagen: den reagerar direkt (< 1 sekund) på prisskiften och statusändringar, använder exakt de styrkommandon (`resume` / `pause` och heltalsbaserad `set_charger_dynamic_limit`) som `nordicopen/easee_hass` rekommenderar utan att slita på laddboxens flashminne, och ger alltid en tydlig svensk förklaring på dashboarden till varför laddningen pågår eller väntar.

---

## Förutsättningar (Krav)

Innan du lägger till **Avancerad Elbilsladdning** måste följande två integrationer finnas i Home Assistant:

1. **`Elpris Kvart` (`elpris_kvart`) – Obligatoriskt krav:**
   Integrationen kräver att `Elpris Kvart` är installerad och konfigurerad i Home Assistant. Om `Elpris Kvart` saknas går det inte att slutföra installationen, och prissensorlistan filtrerar enbart fram sensorer från `Elpris Kvart` (stödjer både sensorer i `öre/kWh` och `SEK/kWh`, med eller utan moms och påslag).
2. **`Easee EV Charger` (`nordicopen/easee_hass`):**
   Din Easee-laddbox med statussensor (`sensor.<laddbox>_status`) och huvudströmbrytare (`switch.<laddbox>_is_enabled`).

---

## Huvudfunktioner

* **Smart laddning (Pris & Tid) med stenhårt pristak:**
  Laddar automatiskt på laddboxens maximala tillgängliga ström när elpriset från `Elpris Kvart` är lägre än eller lika med ditt inställda **Max elpris** (och inom ditt valfria tidsschema). Stödjer även `0,00 SEK/kWh` och minuspriser (`-5,00` till `20,00 SEK/kWh`).
* **Max laddtid (`Ingen begränsning`, `1 h` – `8 h`) + paus-tålig tidräknare (`Laddad tid`):**
  Välj hur många timmar bilen ska ladda aktivt under inkopplingen – perfekt när bilens batterisensor är offline eller när du bara vill fylla på en viss mängd energi.
  * Tidräknaren tickar **enbart** medan laddboxen faktiskt levererar ström (`charging`).
  * Om priset stiger över pristaket mitt i natten pausas både laddaren och tidräknaren, och fortsätter från exakt samma tid när priset sjunker under pristaket igen.
  * Tidräknaren sparas över en omstart av Home Assistant och **nollställs automatiskt både när laddkabeln tas ur bilen och när den sätts i bilen** – medan ditt val i listan `Max laddtid` står kvar till nästa laddning.
* **Optimera billigaste kvartar (inom nattfönster, `Färdig senast` och pristak):**
  När `Optimera billigaste kvartar` är PÅ tillsammans med en vald `Max laddtid` (`1 h`–`8 h`) analyseras kommande kvartar i `Elpris Kvart` och väljer ut exakt de billigaste kvartarna som behövs för återstående laddtid:
  * **`Färdig senast` (standard `07:00`) + stopp vid nattfönstrets slut:** Integrationen begränsar alltid urvalet till det tidigaste av ditt valda klockslag i **`Färdig senast`** (t.ex. `07:00` på morgonen) och slutet på pågående/närmast kommande sammanhängande fönster i ditt `Tidsschema`. Om du kopplar in bilen kl. `20:00` ikväll kan den alltså **aldrig** skjuta upp laddningen till kl. `21:00` nästa kväll!
  * **Respekterar alltid godkänt tidsschema:** Om ett `schedule`-schema är valt läser integrationen hela veckoschemat och filtrerar bort alla kvartar som ligger utanför godkända laddtider – en billig dagskvart väljs alltså aldrig om schemat bara tillåter nattladdning.
  * **Stenhårt pristak:** **Max elpris** gäller alltid som en absolut övre gräns – ingen kvart över ditt pristak väljs eller laddas någonsin.
  * **Loggning och visning av valda kvartar (med hopslagna tidsblock):** Varje gång planen uppdateras skrivs en tydlig rad i Home Assistants logg (`INFO`-nivå) och i attributen `selected_quarters` / `selected_quarters_count` på sensorn `Laddningsbeslut`. Om flera utvalda kvartar hänger ihop tidsmässigt slås de automatiskt samman till ett enda block från start till slut (t.ex. `2026-12-11 02:00-03:00 (4 kvartar, 0,30–0,45 kr/kWh, snitt 0,38 kr/kWh)`), medan enstaka fristående kvartar visas var för sig.
* **Ladda nu (Boost) med automatisk återställning:**
  Behöver du ladda direkt inför en resa trots högt elpris eller uppnådd maxtid? Slå PÅ `Ladda nu (Boost)` så startar laddningen omedelbart på maxström. När du kopplar ur laddkabeln återställs Boost-knappen automatiskt till **AV**.
* **Tydliga prognos- och beslutssensorer (`Planerad laddstart` & `Laddningsbeslut`):**
  Så fort du ansluter bilen ser du direkt när laddningen beräknas starta, när en tillfälligt pausad laddning väntas fortsätta – eller om inget kommande pris/tid accepteras (fungerar både **med** och **utan** kvartsoptimering!):
  * Vid ny inkoppling: `Beräknad start: Idag kl. 22:00 (0,45 kr/kWh)` eller `Beräknad start: Imorgon kl. 02:00 (0,30 kr/kWh)`
  * Vid paus i väntan på billigare kvart: `Pausad – väntar in imorgon kl. 02:00 för fortsatt laddning (0,15 kr/kWh)`
  * Vid tillfälligt högt pris i vanlig Smart laddning: `Pausad – förväntas fortsätta idag kl. 23:15 (0,85 kr/kWh)`
  * Om inget kommande pris/tid accepteras i publicerade priser: `Startar ej – inget godkänt pris/tid i prognos` respektive `Pausad – återupptas ej (inget godkänt pris/tid)`
  * Vid aktiv laddning / klar: `Laddar nu`, `Klar: Max laddtid uppnådd (3 h)` eller `Klar: Avslutad av bilen`
* **Realtidsberäkning av elkostnad (`Laddningskostnad` & `Senaste laddningskostnad`):**
  Håller exakt koll på vad elen kostat i kronor (`SEK`) under hela laddningen:
  * **Kontinuerlig och paus-tålig:** Uppdateras löpande medan bilen laddar (`charging`), fryser vid paus (utan att nollställas) och fortsätter räkna uppåt när laddningen återupptas – med exakt avgränsning vid varje kvartsskifte/prisbyte samt stöd för minuspriser och omstart av Home Assistant.
  * **Flexibla källsensorer i inställningarna:** Stödjer både laddboxens realtidseffektsensor (t.ex. `sensor.easee_power` i `kW`/`W` – rekommenderas för täta uppdateringar) och kumulativa energisensorer (`kWh`/`Wh`), samt en valfri separat prissensor för totalkostnad (t.ex. inkl. elnätsavgift, energiskatt och moms; lämnas den tom används `Elpris Kvart`-sensorn).
  * **Automatisk nollställning + historik:** Nollställs till `0,00 SEK` både när laddkabeln kopplas från bilen och när den ansluts till bilen. Precis före nollställning sparas den avslutade laddningens slutkostnad, laddade `kWh`, volymvägda snittpris (`kr/kWh`) och aktiva laddtid i sensorn **`Senaste laddningskostnad`** (en kort i-/urkoppling utan laddning skriver aldrig över föregående laddning).
* **Smart hantering av otillgänglig bil-SoC (t.ex. Kia EV9 i viloläge):**
  Om en batterisensor (`SoC %`) är konfigurerad stoppas laddningen när målnivån nås. Om bilens SoC-sensor tillfälligt blir `Otillgänglig` blockeras **inte** laddningen i onödan – istället tillåts Pris/Tid-laddning som vanligt (bilen har sin egen interna laddgräns) samtidigt som statussensorn tydligt markerar `(SoC otillgänglig)`.
* **Exakt Easee-anpassning (`nordicopen/easee_hass`):**
  * Använder `resume` och `pause` (och `start` endast vid `awaiting_authorization`, samt `override_schedule` vid `awaiting_scheduled_start`).
  * Skickar omedelbart `pause` om bilen kopplas in under högt elpris (eftersom Easee återställer dynamisk strömgräns till `32 A` vid ny session), utan att spamma upprepade anrop i viloläge.
  * Skickar aldrig nya startkommandon när bilen rapporterar `completed`.
  * Respekterar laddboxens huvudströmbrytare (`is_enabled`) som en hård säkerhetsspärr ("kill-switch").
* **Valfri solenergiladdning med eget på/av-val i inställningarna:**
  Du kan fylla i och spara alla dina solenergifält i inställningarna men ändå ha valet **Aktivera solenergiladdning (skapa sol-entiteter)** satt till **AV**. Då skapas och visas inga solenergi-entiteter alls på din dashboard, men du kan när som helst slå PÅ valet under Alternativ om du vill börja använda dem.

---

## Installation

### Via HACS (Rekommenderat)
1. Kontrollera att **`Elpris Kvart`** och **`Easee EV Charger`** är installerade och konfigurerade i Home Assistant.
2. Öppna **HACS** -> **Integrationer**, lägg till detta repo (om det inte redan finns i listan) och installera **Avancerad Elbilsladdning**.
3. Starta om Home Assistant.
4. Gå till **Inställningar** -> **Enheter och tjänster** -> **Lägg till integration** och sök efter **Avancerad Elbilsladdning**.

### Manuell installation
1. Kopiera mappen `custom_components/smart_ev_charging` till `<config>/custom_components/smart_ev_charging`.
2. Starta om Home Assistant och lägg till **Avancerad Elbilsladdning** under **Inställningar** -> **Enheter och tjänster**.

---

## Konfigurationsfält

| Fält | Krav | Beskrivning |
| :--- | :---: | :--- |
| **Easee Laddarenhet** | Obligatoriskt | Din Easee-laddboxenhet i Home Assistant. |
| **Statussensor för Laddaren** | Obligatoriskt | Easees statussensor (t.ex. `sensor.easee_status`). |
| **Huvudströmbrytare för Laddboxen** | Obligatoriskt | Easees aktiveringsbrytare (t.ex. `switch.easee_is_enabled`). Fungerar som hård säkerhetsbrytare. |
| **Elprissensor (Elpris Kvart)** | Obligatoriskt | Kvartsuppdaterad prissensor från **Elpris Kvart** – rekommenderat är **`Spotpris + påslag inkl. moms`** (eller `Spotpris inkl. moms`). Både `öre/kWh` och `SEK/kWh` fungerar. *(Välj inte påslags- eller dygnssnittssensorn.)* |
| **Tidsschema för Smart laddning** | Valfritt | En `schedule`-entitet som begränsar vilka tider Smart laddning får köra. |
| **Sensor för Bilens Batterinivå (SoC %)** | Valfritt | Bilens batterisensor (t.ex. `sensor.ev9_battery_level`). |
| **Övre SoC-gräns för Laddning (%)** | Valfritt | Stoppar laddning när bilens SoC når denna nivå (`0`–`100 %`). |
| **Sensor för Laddboxens Max Strömgräns (A)** | Valfritt | Hårdvarans maxström (standard `16 A` eller avläst från statussensorns säkringsattribut). |
| **Sensor för Laddboxens Dynamiska Strömgräns (A)** | Valfritt | Easees diagnostiska sensor `dynamic_charger_limit` för extra verifiering av aktiv gräns. |
| **Sensor för Laddboxens Laddeffekt eller Energi (W/kW/kWh)** | Valfritt | Krävs för att räkna ut `Laddningskostnad`. Rekommenderat är Easees effektsensor (t.ex. `sensor.easee_power` i `kW`/`W`), men även energisensorer (`kWh`/`Wh`) stöds. |
| **Prissensor för Kostnadsberäkning (valfri)** | Valfritt | Valfri prissensor i `SEK/kWh` eller `öre/kWh` för kostnadsuträkningen (t.ex. en mallsensor som inkluderar spotpris + elnätsöverföring + energiskatt + moms). Lämnas fältet tomt används din **Elprissensor (Elpris Kvart)**. |
| **Aktivera solenergiladdning (skapa sol-entiteter)** | Valfritt | Styr om sol-entiteterna skapas och visas i Home Assistant (standard `AV`). Kan ändras när som helst utan att du förlorar dina ifyllda solfält nedan. |
| **Effektsensor för Solproduktion (W/kW)** | Valfritt | Solcellernas aktuella produktion i `W` eller `kW`. Kan lämnas ifylld även när sol-entiteterna är avstängda ovan. |
| **Effektsensor för Huset (W/kW)** | Valfritt | Husets förbrukning vid beräkning av nettoöverskott för solenergi. |
| **Tidsschema för Solenergiladdning** | Valfritt | Tidsfönster för solenergiladdning. |
| **Uppdateringsintervall (sekunder)** | Valfritt | Säkerhetsintervall för tidräknare och kontroll (`10`–`3600 s`, standard `30 s`). Alla sensorändringar hanteras dessutom omedelbart via händelselyssnare. |
| **Aktivera debug-loggning** | Valfritt | Slår på detaljerad loggning för `custom_components.smart_ev_charging`. |

---

## Skapade entiteter

Samtliga entiteter grupperas under tjänsteenheten **Avancerad Elbilsladdning**:

### Alltid tillgängliga entiteter
* `switch.<namn>_aktivera_smart_laddning` (`smart_charging_enabled`) – **Smartladda** (slår på/av automatisk Pris/Tid-laddning).
* `switch.<namn>_ladda_nu_boost` (`boost_charge_now`) – Tvingar omedelbar laddning oavsett pris/schema/maxtid; slås automatiskt av när laddkabeln kopplas ur.
* `switch.<namn>_optimera_billigaste_kvartar` (`optimize_cheapest_quarters`) – Väljer de billigaste kvartarna inom pristaket när en `Max laddtid` (`1 h`–`8 h`) är vald.
* `number.<namn>_max_elpris` (`max_charging_price`) – Pristak i `SEK/kWh` (`-5,00` till `20,00`, steg `0,01`, standard `1,50`).
* `select.<namn>_max_laddtid` (`max_charge_duration`) – Val av maximal aktiv laddtid per inkoppling (`Ingen begränsning`, `1 h` .. `8 h`). Kvarstår på valt värde mellan laddningar.
* `select.<namn>_fardig_senast` (`ready_by_time`) – Val av senast klockslag då kvartsoptimerad laddning ska vara klar (`Ingen sluttid`, `05:00` .. `22:00`, standard `07:00`). Kvarstår på valt värde mellan laddningar.
* `sensor.<namn>_aktivt_styrningslage` (`active_control_mode`) – Visar `PRIS_TID`, `BOOST`, `SOLENERGI` eller `AV`.
* `sensor.<namn>_laddningsbeslut` (`charging_status_reason`) – Klartextförklaring på svenska samt attributen `current_price_sek`, `max_price_sek`, `charger_status`, `target_current_a`, `ev_soc_percent`, `ev_soc_available`, `charged_minutes`, `remaining_minutes`, `max_duration_option`, `cheapest_quarters_active`, `next_planned_quarter`, `planned_charging_start`, `planned_start_price_sek`, `will_start_or_resume`, `is_paused_mid_session`, `selected_quarters` och `selected_quarters_count`.
* `sensor.<namn>_planerad_laddstart` (`planned_charging_start`) – Dedikerad översiktssensor för dashboarden som visar när laddningen beräknas starta, när en pausad laddning väntas återupptas eller om inget kommande pris accepteras, med attributen `planned_start_iso`, `planned_start_price_sek`, `will_start_or_resume`, `is_paused_mid_session`, `cheapest_quarters_active`, `selected_quarters` och `selected_quarters_count`.
* `sensor.<namn>_laddad_tid` (`charged_duration`) – Ackumulerad aktiv laddtid i minuter (`min`) med attributen `accumulated_seconds`, `formatted_duration` (t.ex. `1 h 24 min`), `max_duration_hours`, `remaining_minutes` och `remaining_formatted`.
* `sensor.<namn>_laddningskostnad` (`session_charging_cost`) – Pågående laddnings ackumulerade elkostnad i `SEK` (paus-tålig, uppdateras i realtid under laddning och nollställs vid kabel ur/i) med attributen `accumulated_cost_sek`, `session_energy_kwh`, `average_price_sek_per_kwh`, `active_cost_price_sek_per_kwh`, `cost_price_entity_id`, `power_energy_entity_id` och `cost_tracking_configured`.
* `sensor.<namn>_senaste_laddningskostnad` (`last_session_charging_cost`) – Slutkostnaden i `SEK` för den senast avslutade laddningssessionen med attributen `last_session_cost_sek`, `energy_kwh`, `average_price_sek_per_kwh`, `charged_duration` och `ended_at`.

### Villkorade solenergi-entiteter (skapas endast när solenergiladdning aktiveras i inställningarna)
* `switch.<namn>_aktivera_solenergiladdning` (`solar_surplus_charging_enabled`)
* `number.<namn>_solenergibuffert` (`solar_charging_buffer`, `0`–`5000 W`)
* `number.<namn>_minsta_laddstrom_solenergi` (`min_solar_charging_current`, `1`–`16 A`)

---

## Hur prioriteringen fungerar under huven

Vid varje händelse utvärderar `SmartEVChargingCoordinator` tillstånden i denna ordning:

1. **Frånkopplad (`disconnected`) / Ny inkoppling:** Sparar nyss avslutad laddning i `Senaste laddningskostnad` (om energi förbrukats), nollställer `Laddad tid` till `0 min` och `Laddningskostnad` till `0,00 SEK`, samt stänger av `Ladda nu (Boost)` vid urkoppling.
2. **Offline / Laddarfel:** Väntar säkert utan att skicka kommandon.
3. **Laddboxens huvudströmbrytare AV:** Hård säkerhetsspärr – inga kommandon skickas.
4. **Färdigladdad av bilen (`completed`):** Bilen har själv avslutat laddningen – inga nya startkommandon skickas.
5. **Målnivå SoC uppnådd:** Om bilens SoC-sensor är tillgänglig och `>= Övre SoC-gräns` pausas laddningen.
6. **Ladda nu (Boost) PÅ:** Laddar direkt på maxström oavsett pris, tidsschema och max laddtid.
7. **Max laddtid uppnådd:** Om `Laddad tid` nått vald gräns (`1 h`–`8 h`) pausas laddningen.
8. **Smart laddning (Pris/Tid):** Laddar om tidsschemat är PÅ, `aktuellt pris <= Max elpris` och (om `Optimera billigaste kvartar` är PÅ) innevarande kvart tillhör de billigaste återstående kvartarna.
9. **Solenergiladdning:** Om Smart laddning inte laddar just nu och solsensor är konfigurerad justeras laddströmmen i heltals-ampere efter solöverskottet.

---

## Dashboard-kort (Inbyggt Custom Card + Lovelace YAML)

Integrationen levereras med ett **inbyggt, skräddarsytt Lovelace Custom Card** (`custom:smart-ev-charging-card`) som registreras automatiskt i Home Assistant vid uppstart – du behöver **inte** installera några extra kort via HACS eller lägga till resurs-URL:er manuellt!

* **Automatisk entitetsupptäckt:** Kortet hittar själv alla dina `smart_ev_charging`-entiteter (även om du döpt om dem).
* **Inbyggd kvartsprisgraf, svenska Easee-statusar & SoC-mål:** Visar kommande kvartar med streckad pristakslinje och markerade utvalda laddkvartar, svensk laddarstatus, klickbar `SoC % → Mål %`, kostnad, tid, veckoschema (öppnar schemaredigeraren direkt vid tryck) och laddboxens huvudbrytare.
* **Smidig lägesväljare (`Av` / `Smartladda` / `Solenergiladda`):** Välj mellan en snygg rullgardinsmeny (`mode_selector_style: dropdown`, standard) eller en segmenterad flikkontroll (`mode_selector_style: segmented`) där endast ett läge är aktivt åt gången.
* **Visa/göm knappar och sektioner både i kod (`show_*`) och i visuell editor:** Varje del (lägesväljaren för *Smartladda* / *Solenergiladda*, *Ladda nu (Boost)*, *Billigaste kvartar*, *Laddningstider schema*, *Huvudbrytare*, prisgraf, sifferrutor och reglage) kan slås på/av med `true` / `false` i YAML **eller** via kryssrutor när du trycker på pennan (*Redigera kort*) i Home Assistant.
* **Smart auto-döljning (`auto_hide: true`):** Döljer automatiskt solknappar när solenergi är avstängt i integrationens inställningar, samt *Färdig senast* och *Utvalda kvartar* när *Billigaste kvartar* är AV (och visar alltid en röd varningsknapp om laddboxens huvudbrytare råkat stängas av).

Välj **Avancerad Elbilsladdning** i kortväljaren (eller lägg till ett **Manuellt kort**) och använd:

```yaml
type: custom:smart-ev-charging-card
title: Avancerad Elbilsladdning
auto_hide: true
compact: false
price_step: 0.10
mode_selector_style: dropdown    # "dropdown" (standard) eller "segmented"

# Visa / göm informationspaneler & prisgraf (true / false)
show_header: true
show_connection_badge: true      # Tydlig bricka: Bil ansluten / Ej ansluten
show_soc: true
show_status_banner: true
show_price_chart: true
show_metrics: true
show_price: true
show_cost: true
show_duration: true
show_last_cost: true
show_selected_quarters: true

# Visa / göm lägesväljare & styrknappar (true / false)
show_controls: true
show_mode_selector: true         # Dropdown/flikar: Av / Smartladda / Solenergiladda
show_smart_button: true          # Smartladda
show_solar_button: true          # Solenergiladda
show_boost_button: true          # Ladda nu (Boost)
show_optimize_button: true       # Billigaste kvartar
show_schedule_button: true       # Laddningstider schema (öppnar schemat)
show_main_switch_button: false   # Huvudbrytare laddbox (visas alltid om AV)

# Visa / göm reglage i kortet (true / false)
show_settings: true
show_max_price: true
show_max_duration: true
show_ready_by: true
show_solar_settings: true

# Ordning på VARJE ruta (standard = nedan). Flytta raderna fritt – en ruta kan läggas före
# eller efter vilken annan ruta som helst. Du kan också dra och släppa i kortets visuella
# redigerare. Saknade nycklar läggs till sist. Sammanhängande rutor av samma typ grupperas.
layout_order:
  - header
  - banner
  - chart
  - tile_price
  - tile_cost
  - tile_duration
  - tile_last_cost
  - quarters
  - mode_selector
  - btn_boost
  - btn_optimize
  - btn_schedule
  - btn_main_switch
  - set_max_price
  - set_max_duration
  - set_ready_by
  - set_solar_buffer
  - set_solar_min
```

> Vill du hellre använda en ren Lovelace YAML-mall byggd på 100 % av Home Assistants standardkort (`vertical-stack`, `markdown`, `tile`, `conditional`) ligger båda varianterna färdiga att kopiera i [`custom_components/smart_ev_charging/frontend/dashboard_card.yaml`](custom_components/smart_ev_charging/frontend/dashboard_card.yaml).

---

## Exempel på automation i YAML

Skicka en pushnotis till mobilen när vald `Max laddtid` har uppnåtts under natten:

```yaml
automation:
  - alias: "Notis när Max laddtid är klar"
    triggers:
      - trigger: state
        entity_id: sensor.avancerad_elbilsladdning_laddningsbeslut
    conditions:
      - condition: template
        value_template: "{{ 'Klar: Max laddtid uppnådd' in trigger.to_state.state }}"
    actions:
      - action: notify.mobile_app_min_telefon
        data:
          title: "Elbilsladdning klar"
          message: "{{ trigger.to_state.state }}"
```

---

## Licens

Detta projekt licensieras under [MIT License](LICENSE) – Copyright (c) 2026 AlleHj.
