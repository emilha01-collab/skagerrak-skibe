# Skibe i Skagerrak

Et lille hobbyprojekt, der hver 4. time gemmer ruterne for skibe i Skagerrak. Kun til privat brug og ikke til navigation.

- `hent.py` henter ruterne.
- `data/<dag>.json` har dagens skibe. Hvert punkt er [minut siden 1970, bredde, laengde, fart i knob, kurs].
- `data/oversigt.json` viser, hvilke dage der findes.

Data: [Open Waters AIS](https://openwaters.io/ais/). Contains data under the Norwegian licence for Open Government data (NLOD) distributed by the Norwegian Coastal Administration. Samlingen af frivillige modtagelser er under ODbL, og data her deles paa samme vilkaar.