# Sources

Ballast is a simulation of a fictional island. This page says which of its numbers come from real documents, which real
events it leans on, and what nobody should conclude from it. Everything here was read on 22 December 2026. Page numbers
are pages of the PDF.

A value in [`scenario/island.toml`](../scenario/island.toml) is marked `[sourced]` when it sits inside a range from a document
below, and `[chosen]` when it is ours. A sourced value makes the island plausible. It does not make it a real grid.

## The numbers with a source

| Value | Ours | What the source says | Source |
|---|---|---|---|
| Inertia after the loss | 3.0 s, chosen | 2.21 to 2.71 s in Spain and Portugal on 28 April 2025 at 12:30 | [ICS], table 2-4, p. 51 |
| Demand that falls with frequency | 2 % per Hz | 2 % per Hz for its 2020 scenarios, 1.5 % for 2030 | [Inertia], p. 29 |
| Lag of the conventional reserve | 10 s, first order | the same, for primary control taken as one | [Inertia], p. 29 |
| Droop of the conventional reserve | 5 % | 5 % as an example | [Criteria], p. 18 |
| Where customers are cut off | nine stages, 48.8 to 47.8 Hz | the same nine stages, Great Britain, 2019 | [LFDD], p. 6; [E3C], p. 24 |
| How many at each stage | 5, 5, 10, 7.5, 7.5, 7.5, 7.5, 5, 5 % | the same, England and Wales, 2019 | [E3C], p. 24 |
| Where a battery starts to help | 0.015 Hz below 50 Hz | the deadband of Dynamic Containment, Great Britain | [Wang], p. 3; [Fan], p. 3 |
| Where it gives everything | 0.5 Hz below 50 Hz | the same product | [Wang], p. 3; [Fan], p. 3 |

Three differences from the real thing:

- The real Dynamic Containment curve has a knee: about 5 % at 0.2 Hz, then steeply to 100 % at 0.5 Hz. Ours is one straight
  line, so our batteries help earlier.
- Real cutting is less useful than ours. On 9 August 2019 the relays in Great Britain disconnected 931 MW, but about 581 MW of
  small generators went with it, so the grid gained only 350 MW ([ESO-A], p. 62). On our island a cut is a clean gain.
- Our replacement plant starts 30 seconds after the trip. A real system takes minutes.

## The physics

One equation for the whole island, the swing equation with a load that falls as frequency falls ([Susanto], eq. 1). It has an
exact answer when nothing reacts, and the property tests of [`services/edge`](../services/edge/README.md) hold the simulator to
it. The model knows one frequency for the whole island. It has no voltage, no lines and no local swings.

## The idea is not ours

**That each battery should measure frequency for itself is a rule in Germany.** The German grid operators write: "Die
Frequenzmessung hat grundsätzlich dezentral zu erfolgen" ([PQ], p. 64), in English: frequency must in principle be measured
decentrally. A central controller is allowed, but when it or its link fails, each unit has to fall back to its own measurement.

**Homes have done it.** In South Australia, in a trial run by the market operator, a power station in Queensland tripped, frequency fell to
49.61 Hz, and the virtual power plant "detected this frequency excursion and responded immediately" ([AEMO-1], p. 7). The
operator's second report says: "Given FCAS is locally detected and delivered, AEMO understands that communication dropouts will
not impede households delivering FCAS." ([AEMO-2], p. 20). FCAS is the Australian name for this kind of reserve.

**It also failed there once, in a way worth knowing.** On 16 November 2019 the same plant delivered "83% of the expected
response, or 828 kilowatts (kW) rather than 1 MW bid" ([AEMO-1], p. 8): fewer homes than expected had the right settings. That is
why Ballast counts a home as armed only after the home itself has confirmed its settings.

What Ballast adds is a system around the idea that anyone can run, break and check on one computer.

## The real evening behind the story

On 9 August 2019 lightning struck a line in Great Britain. There was "a cumulative power loss of more than 1,130MW of generation
within around 1 second of the fault" ([Ofgem], p. 17), more than the reserve held for the loss of 1,000 MW. The fall was stopped at
49.1 Hz, then another turbine tripped, frequency crossed 48.8 Hz, and about 1.15 million customers were cut off
([Ofgem], p. 18 and 19; [ESO], p. 13). Batteries were part of the reserve that evening: "this included 472MW of battery
storage" ([ESO], p. 3). None of the reports scores them
separately, so nobody should say that batteries saved the grid that day, or that they failed.

## What not to conclude

- **Home batteries would not have prevented the blackout in Spain and Portugal on 28 April 2025.** The expert panel writes: "the
  key phenomenon in the incident was the non-effectiveness of voltage control within the Spanish power system" ([ICS], p. 22).
  Ballast is about frequency.
- **Nobody has shown 40 MW of home batteries at this speed, as far as we found.** The proofs we read are blocks of about 1 to 2 MW
  within seconds, and hundreds of MW of discharge that was planned in advance, which is a different thing.
- **The cloud is not always too slow.** With a round trip of 0.6 s or less, or on a grid with more inertia, commanding the homes from
  the cloud cuts nobody off on this island either. [`reports/sweep.json`](../reports/sweep.json) has the whole map.

## Paying for it

Real markets pay such reserve mostly for being ready. In the decision we read for Germany, from 2020, the capacity price covers both
holding and delivering, and no energy has to be billed ([BNetzA], section 15). Ballast pays for both, because the energy is what can
be checked against a meter. The prices are chosen.

One rule we did take over: data that does not arrive counts as not delivered ([BNetzA], section 16).

## What we could not read

- The service terms of the British system operator. Its website refused us, so the curve of Dynamic Containment comes from two
  papers and not from the operator.
- The current text of the European regulations. We read them as adopted in 2017 and do not cite them for today's law.
- Whether the British cut-off stages changed after 2020.

## Documents

- [ICS]: ENTSO-E expert panel, *Final Report on the Grid Incident in Spain and Portugal on 28 April 2025*, 20 March 2026
- [Inertia]: ENTSO-E, *Inertia and Rate of Change of Frequency (RoCoF)*, version 17, 16 December 2020
- [Criteria]: ENTSO-E, *Frequency stability evaluation criteria for the synchronous zone of Continental Europe*, 2016
- [LFDD]: National Grid ESO, *Interim Report into the Low Frequency Demand Disconnection (LFDD) following Generator Trips and
  Frequency Excursion on 9 Aug 2019*, 16 August 2019
- [E3C]: Energy Emergencies Executive Committee, *GB power system disruption on 9 August 2019*, final report, January 2020
- [Ofgem]: Ofgem, *9 August 2019 power outage report*, 3 January 2020
- [ESO]: National Grid ESO, *Technical Report on the events of 9 August 2019*, 6 September 2019, and [ESO-A], its appendices
- [Susanto]: Susanto and others, *Closed-Form Solutions for a Low-Order System Fast Frequency Response Model*, 2020
- [Wang]: Wang and others, *Energy Management and Planning Methods for Battery Energy Storage Systems under End-State Frequency
  Response Service Markets in the UK*, Electric Power Systems Research 263
- [Fan]: Fan, Nwobu and Campos-Gaona, *Co-located Battery Energy Storage Optimisation for Dynamic Containment under the UK
  Frequency Response Market Reforms*, CSEE Journal of Power and Energy Systems
- [PQ]: German transmission system operators, *PQ-Bedingungen*, version 1.05, 5 July 2024
- [BNetzA]: Bundesnetzagentur, decision BK6-18-004 of 1 October 2020
- [AEMO-1] and [AEMO-2]: AEMO, *Virtual Power Plant Demonstrations*, knowledge sharing reports 1 (March 2020) and 2 (July 2020)

[ICS]: https://eepublicdownloads.blob.core.windows.net/public-cdn-container/clean-documents/Publications/2025/iberian-blackout/Final%20Report%20on%20the%20Grid%20Incident%20in%20Spain%20and%20Portugal%20on%2028%20April%202025.pdf
[Inertia]: https://eepublicdownloads.entsoe.eu/clean-documents/SOC%20documents/Inertia%20and%20RoCoF_v17_clean.pdf
[Criteria]: https://eepublicdownloads.entsoe.eu/clean-documents/SOC%20documents/RGCE_SPD_frequency_stability_criteria_v10.pdf
[LFDD]: https://www.ofgem.gov.uk/sites/default/files/docs/2020/07/national_grid_eso_report_lfdd_9_august_2019.pdf
[E3C]: https://assets.publishing.service.gov.uk/media/5e0e1fa9e5274a0fa7b4d96a/e3c-gb-power-disruption-9-august-2019-final-report.pdf
[Ofgem]: https://www.ofgem.gov.uk/system/files/docs/2020/01/9_august_2019_power_outage_report.pdf
[ESO]: https://www.ofgem.gov.uk/sites/default/files/docs/eso_technical_report_-_final.pdf
[ESO-A]: https://www.ofgem.gov.uk/sites/default/files/docs/eso_technical_report_-_appendices_-_final.pdf
[Susanto]: https://arxiv.org/pdf/2010.13401
[Wang]: https://strathprints.strath.ac.uk/96965/1/Wang-etal-EPSR-2026-Energy-management-and-planning-methods-for-battery-energy-storage-systems.pdf
[Fan]: https://strathprints.strath.ac.uk/86798/1/Fan_etal_CSEE_JPES_2023_Co_located_battery_energy_storage_optimisation_for_dynamic_containment.pdf
[PQ]: https://www.regelleistung.net/xspproxy/api/StaticFiles/Regelleistung/Infos_f%C3%BCr_Anbieter/Wie_werde_ich_Regelenergieanbieter_Pr%C3%A4qualifikation/Pr%C3%A4qualifikationsbedingungen_FCR_aFRR_mFRR/PQ-Bedingungen-2024_07_05_(DEUTSCH).pdf
[BNetzA]: https://bundesnetzagentur.de/DE/Beschlusskammern/1_GZ/BK6-GZ/2018/BK6-18-004/Abrechnung/BK6-18-004-Abrechnung_beschluss_vom_01.10.2020.pdf?__blob=publicationFile&v=1
[AEMO-1]: https://arena.gov.au/assets/2020/03/aemo-virtual-power-plant-demonstration-knowledge-sharing-report-1.pdf
[AEMO-2]: https://arena.gov.au/assets/2020/07/aemo-virtual-power-plant-demonstrations-report-2.pdf
