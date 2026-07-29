# Clever — scorebladgenerator

Genereert nieuwe scorebladen voor *Ganz schön clever* (Wolfgang Warsch) die
spelen als het origineel. Niet "ziet er ongeveer goed uit": elk blad wordt
door een bot een paar duizend potjes gespeeld en pas geaccepteerd als de
scoreverdeling in de buurt van het originele blad ligt.

```
python3 -m clever original                          # meet en teken het origineel
python3 -m clever generate --variation 0.6          # nieuw blad, matig geschud
python3 -m clever generate --count 4 --variation 1  # vier bladen voor een spelavond
python3 -m clever analyse out/blad-1.json           # meet een bestaand blad
```

Output per blad in `out/`: het JSON-model, een printbare SVG, en een
tweede SVG met het scorevak om op de achterzijde te printen. `--no-back`
slaat die achterzijde over.

## De variatieschuif

`--variation` loopt van 0 tot 1.

| waarde | wat er verandert |
|---|---|
| `0.0` | exact het originele blad |
| `0.2` | een handvol bonusiconen verschoven |
| `0.5` | bonussen flink geschud, rasters meestal intact |
| `1.0` | bonussen volledig herverdeeld, nieuw geel raster, andere groene drempels, oranje multipliers en rondetrack |

De schuif *muteert* een geldige indeling — twee bonussen wisselen, of één
schuift naar een leeg vakje — en verwerpt elke mutatie die een ontwerpregel
breekt. Daardoor is het resultaat bij elke stand geldig; de schuif bepaalt
alleen hoe ver je van het origineel af komt.

## De ontwerpregels

Uit het originele blad (`data/original-sheet.json`, overgetypt van een foto)
komen acht regels die de generator afdwingt:

1. **Geen veld geeft ooit een bonus in zijn eigen kleur.** Geldt op het
   origineel voor alle 31 bonussen, zonder uitzondering.
2. **Elke kleur krijgt precies drie gratis invoeren**, en die drie komen uit
   drie *verschillende* velden. Oranje krijgt ze als de drie verschillende
   waarden 4, 5 en 6. Dit is de belangrijkste invariant: als één kleur vier
   kruisjes cadeau krijgt en een andere twee, kantelt de hele bonusketting.
3. **Precies één vos per veld**, altijd diep in dat veld (vanaf vakje 7 van
   11, of de onderste rij). Vossen zijn evenveel waard als je zwakste veld,
   dus ze mogen nooit goedkoop zijn.
4. Vast aantal bonusplekken per veld: geel 5, blauw 7, groen 5, oranje 5,
   paars 9. Vaste voorraad fiches: vijf herworpen en zes +1's.
5. De eerste twee vakjes van groen, oranje en paars blijven leeg.
6. Geel bevat elke waarde 1-6 precies tweemaal, zonder herhaling binnen een
   rij of kolom.
7. De gele kolompunten 10/14/16/20 volgen de volgorde van de kolomsommen.
   Op het origineel: sommen 6/10/11/15 → punten 10/14/16/20.

8. **Bereikbare waarde blijft dicht bij die van het origineel.** Zie hieronder.

Regels 1 t/m 3 zijn hard. 6 en 7 zijn patronen die het origineel consequent
volgt; de generator houdt ze aan omdat afwijken geen zichtbare winst gaf.

## Bereikbare waarde

De eerste zeven regels zijn niet genoeg. Een indeling die ze allemaal
respecteert scoorde gemiddeld **elf punten boven het origineel**, ook op
lage variatie — de generator was systematisch te gul, en dat is precies
waarom er zoveel kandidaten nodig waren.

De oorzaak zit in *waar* de bonussen staan, niet in welke. Het origineel
wisselt goedkope fiches af met waardevolle gratis invoeren: paars gaat
herworp, kruis, +1, kruis, vos, herworp, kruis, kruis, +1. Een vrije shuffle
mag alle vier de kruisjes vooraan clusteren, waar ze wél bereikbaar zijn.
Van de vijf velden leverde paars alleen al +4,8 punten op.

Daarom telt niet welke bonussen een blad heeft maar welke je verwacht te
*halen*. Over 1500 potjes op het origineel gemeten haalt de bot paars vakje 3
in 93% van de potjes en vakje 9 in 8%; blauw rij 3 vrijwel nooit. Elke
bonus wordt gewogen met die kans, en een mutatie wordt alleen geaccepteerd
als de totale bereikbare waarde dicht bij die van het origineel blijft.

Let op: die tabel beschrijft *deze* bot. Verandert de speler, dan beschrijft
hij een speler die niet meer bestaat en houdt de generator bladen aan een
maatstaf die stilletjes verschoven is. `tools/measure_reach.py` meet 'm
opnieuw; draai die na elke wijziging aan `clever/bot.py`.

Effect op vier vaste seeds, variatie 0,8: van 159 seconden met 3 van de 4
mislukt naar 79 seconden met 4 van de 4 geaccepteerd.

## Groene drempels en rondetrack

Deze twee worden niet uit een handgemaakt lijstje gekozen maar afgeleid uit
regels, zodat de generator niet stiekem de moeilijkheid verschuift.

**Groen** is twee strikt oplopende reeksen drempels met één reset in het
midden — op het origineel 1-5 en dan 1-6. Geldig is elke ramp met dezelfde
elf vakjes, dezelfde tweedeling, een makkelijk eerste vakje, een zwaarst
laatste vakje, en een totale drempelsom tussen 34 en 38 (origineel: 36).
Dat levert vijf ramps op. Een hogere som betekent een krenteriger veld, dus
die band is precies wat groen ervan weerhoudt de beste of slechtste rij van
het blad te worden.

**De rondetrack** houdt twee herworpen en één +1 over de eerste drie rondes,
in willekeurige volgorde. Ronde 4 biedt de twee **jokers**: een kruisje dat
je overal mag zetten, of een 6 die je overal mag neerzetten. Die noemen geen
kleur en worden niet gevarieerd — ze zijn het sterkste wat er op het blad
staat, en er één inruilen voor een kleurgebonden bonus zou die kleur een
vierde gratis invoer geven en de drie-per-kleur-balans kantelen.

Het joker-kruisje gaat naar geel, blauw of groen: velden waar een invoer
alleen een kruisje is. Oranje en paars willen een waarde, dus daar kan een
kaal kruisje niet heen. De joker-6 gaat juist wél naar oranje en paars, haalt
elke groene drempel, en kruist een 6 in geel — maar niet naar blauw, dat de
som van twee stenen leest in plaats van één waarde.

## Monte Carlo

Er zijn te veel mogelijke dobbelreeksen om exact door te rekenen, dus wordt
het benaderd: de bot speelt hetzelfde blad een paar duizend keer en we lezen
de verdeling af. Bij N potjes is de standaardfout op het gemiddelde
sd/√N — rond een halve punt bij N=2500, ruim genoeg om twee bladen te
scheiden. Potjes draaien parallel over alle cores in blokken van vaste
grootte, dus een uitkomst hangt alleen af van (blad, aantal potjes, seed) en
nooit van hoeveel cores er toevallig beschikbaar waren.

Kandidaat en origineel krijgen dezelfde seed, en elk potje wordt apart
geseed zodat "potje 17" op beide bladen met dezelfde worp begint. Dat scheelt
ongeveer 9% op de standaardfout van het verschil — niet meer, want zodra de
bot op twee bladen een andere keuze maakt lopen de dobbelstromen uit de pas
en zijn de potjes feitelijk onafhankelijk. Nagemeten, niet aangenomen.

Een kandidaat moet twee horden nemen:

- gemiddelde score binnen `--tolerance` (default 4%) van het origineel;
- geen enkel kleurveld dat meer dan `--field-tolerance` punten (default 12)
  verschuift. Zonder die tweede eis kan een blad het juiste totaal halen en
  ondertussen stiekem een groen-blad worden — hetzelfde getal, ander spel.

De rapportage geeft gemiddelde, spreiding, percentielen, bijdrage per veld,
en een moeilijkheidscijfer van 1 tot 10 waarbij 5,5 gelijk staat aan het
origineel.

## De bot

Een heuristische speler, geen optimale. Dat hoeft ook niet — dezelfde
speler speelt elk blad, dus een blad dat hoger scoort deelt echt meer uit.
Wat de bot niet mag hebben is een blinde vlek, en daar zaten er vijf in:

- **Convexe ladders.** Het eerste kruisje in blauw is 1 punt waard, het
  elfde 10. Een bot die alleen naar direct gescoorde punten kijkt begint
  nooit aan blauw of groen, en dan is elke wijziging in die velden
  onzichtbaar voor de balanscheck. De evaluatie weegt daarom banksaldo tegen
  wat de ladder gemiddeld per invoer uitkeert, en is vroeg in het spel
  optimistischer dan aan het eind.
- **Je eigen beurt beëindigen.** Een hoge steen kiezen veegt alle lagere
  stenen van tafel. Puur op directe winst kiezen kostte gemiddeld een derde
  van de dobbelstenen: 2,15 in plaats van 3 invoeren per beurt. Een zet
  wordt nu ook beoordeeld op wat hij laat liggen.
- **De bonusketting.** Gratis kruisjes zijn de motor van het spel, dus ze
  zijn hoger gewaardeerd dan hun directe puntwaarde.
- **Geel spreiden.** Geel betaalt alleen voor *volle kolommen*, maar werd
  gewaardeerd op het aantal kruisjes. Netjes spreiden leverde in een kwart
  van de potjes nul gele punten op. De kolomvoortgang wordt nu gekwadrateerd,
  zodat het vierde kruisje in een kolom veel zwaarder weegt dan het eerste
  in een verse.
- **De keten niet uitspelen.** Bij het besteden van een gratis kruisje keek
  de bot alleen naar de directe waarde, niet naar de bonus die het oplevert
  als het een rij afmaakt. Hij liep dus langs precies de cascades waar het
  spel om draait.

Die twee laatste samen brachten het gemiddelde van 89 naar 100.

De gewichten zijn gezocht in plaats van gegokt (`tools/tune_bot.py`), met
zoeken en valideren op verschillende dobbelreeksen. Dat onderscheid is niet
academisch: de beste van zestig configs kiezen op één reeks kiest
betrouwbaar de config die op die reeks het meeste geluk had. Een eerdere
run promoveerde een config die zeven punten won op de zoekreeks en er zes
verloor op verse dobbelstenen. De laatste zoekronde vond niets dat de
zittende gewichten op held-out dobbelstenen verslaat, dus die staan er nog.

**De absolute score is bot-relatief.** De bot haalt gemiddeld ~102 punten op
het origineel; een goede menselijke speler haalt aanzienlijk meer, vooral
doordat die de bonusketting veel verder doorzet en meer vossen ophaalt.
Gebruik het getal om bladen met elkaar te vergelijken, niet als voorspelling
van je eigen score.

## Speelmodel

Vier spelers, vier rondes. Per ronde drie eigen picks plus één steen van het
zilveren dienblad per medespeler — 24 basisinvoeren, plus alles wat de
bonusketting oplevert.

Het aantal rondes staat op het blad zelf: ronde 5 wordt alleen gespeeld bij
drie spelers of minder, ronde 6 alleen bij één of twee. Daardoor komt elk
spelersaantal op ongeveer diezelfde 24 invoeren uit (2 spelers: 6 rondes ×
4 stenen; 4 spelers: 4 rondes × 6 stenen), en geldt het model breder dan
alleen vier spelers. De engine leest die drempel uit het blad in plaats van
'm hard te coderen, zodat de gedrukte rondetrack en het spelmodel niet uit
elkaar kunnen lopen.
Tegenstanders spelen met een simpele willekeurige policy; het enige wat we
van ze nodig hebben is een realistische verdeling van restjes op het
dienblad.

## Wat niet gevarieerd wordt

- **Het blauwe raster** ligt vast: de trap 2-12 volgt uit de scoreladder.
- **De scoreladders zelf** (blauw 1..56, groen 1..66, gele kolompunten
  10/14/16/20) blijven zoals het origineel. Die aanpassen verschuift de
  balans veel directer dan alle andere knoppen samen.

## Bekende onzekerheden

- De drie lege vakjes linksboven op het originele blad zijn niet gelabeld;
  ze zijn niet in het model opgenomen omdat ze geen spelinvloed hebben.

## Wat niet werkte

Drie pogingen om het zoeken te versnellen, alle drie nagemeten en verworpen.
Ze staan hier omdat een gemeten nul meer waard is dan een aanname.

- **Vroegtijdig stoppen per kandidaat.** Zodra vaststaat dat een kandidaat
  buiten de band valt, stoppen met simuleren. Bespaart werk maar geen tijd:
  potjes draaien al parallel over alle cores, en sequentieel stoppen
  serialiseert ze juist. Netto trager.
- **Kandidaten in batches trechteren**, korte eerste ronde en volle sample
  alleen voor overlevers. Netto gelijk: te weinig kandidaten sneuvelen in de
  korte ronde om de extra ronde terug te verdienen.
- **Een structurele voorspeller** die de score schat zonder te simuleren
  (`tools/fit_predictor.py`). Haalt R² 0,59, maar de restfout van 4,5 punt is
  groter dan de acceptatieband van 4,0. Rangschikken op de voorspelling gaf
  36% treffers tegen 36% willekeurig — precies niets.

De echte versnelling kwam van geen van drieën, maar van de constatering dat
de generator systematisch te gulle bladen maakte.

## Ontwikkelen

```
python3 -m pytest tests/ -q
python3 tools/tune_bot.py --configs 60 --games 200
python3 tools/fit_predictor.py --sheets 200 --games 400
python3 tools/measure_reach.py --games 1500   # na elke wijziging aan bot.py
```

`clever/model.py` datamodel · `engine.py` regels · `bot.py` speler ·
`simulate.py` Monte Carlo · `generate.py` generator · `render.py` SVG ·
`scorecard.py` achterzijde
