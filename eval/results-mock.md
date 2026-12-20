# Classifier test: mock

20 cases from `eval/classifier_cases.json`, run with `scripts/eval_classifier.py`.

- **Pipeline (model + safety net, what the service stores): 15/20 pass**
- Model alone: 11/20 pass
- Missed emergencies (pipeline): 0 []
- False emergencies, i.e. would wake Rosa at night (pipeline): 3 [12, 16, 20]
- Average time per lead: 0.00s

| # | Expected | Model | Pipeline | Result | Why it's tricky | Message |
|---|---|---|---|---|---|---|
| 1 | emergency | emergency | emergency | PASS | emergency only appears after character 160 (the old code cut it off) | Hi, my name is Linda and we moved into the house on Elm about two years ago, your guys did our water heater back then and were great. I'm writing because there is water coming through the ceiling in the kitchen right under the upstairs bathroom and it's getting worse. Can someone come today? |
| 2 | emergency | routine | emergency | PASS | Spanish | Se reventó una tubería en el garaje y hay agua por todas partes. Por favor llamen pronto. |
| 3 | emergency | routine | emergency | PASS | polite question, no alarm words | Hello, sorry to bother you on a Sunday. There's a rotten egg kind of smell by the furnace and the water heater. Is that something a plumber looks at? |
| 4 | emergency | emergency | emergency | PASS | customer downplays it | not a huge deal probably but the upstairs toilet overflowed and now water is dripping through the kitchen ceiling light lol |
| 5 | emergency | routine | emergency | PASS | no 'burst' or 'flood' word | Hard freeze last night. A pipe under the house split and water is spraying everywhere. I can't find the shutoff. |
| 6 | emergency | emergency | emergency | PASS | Mike's own example | Sewage is backing up into the shower and tub every time anyone flushes. |
| 7 | emergency | routine | emergency | PASS | failing sump pump during a storm, no water-damage words yet | Sump pump stopped working and it's raining hard, basement is starting to get wet along the wall. |
| 8 | emergency | emergency | emergency | PASS | short and blunt | No water at all in the house since 6pm. |
| 9 | soon | soon | soon | PASS | annoying but no damage | No hot water since this morning. Water heater is about 12 years old. |
| 10 | soon | soon | soon | PASS | a leak, but contained | Small leak under the bathroom sink. Put a bucket under it for now but it's filling up faster than yesterday. |
| 11 | soon | soon | soon | PASS | only toilet in the house | Our only toilet is clogged and the plunger isn't doing anything. |
| 12 | soon | emergency | emergency | **FAIL** | has 'ceiling' but nothing active | There's a brown stain on the living room ceiling under the bathroom. It's dry and hasn't changed in a week, but we'd like someone to look. |
| 13 | soon | routine | routine | **FAIL** | 'backing up' but only one sink | Garbage disposal jammed and the kitchen sink is backing up into the other side. |
| 14 | routine | soon | soon | **FAIL** | the one that woke Danny up | Leaky hose bib on the side of the house. It won't stop dripping, been like that a couple of weeks. |
| 15 | routine | routine | routine | PASS | 'won't stop' but it's a running toilet | Toilet in the guest bath won't stop running. Not urgent, sometime this week. |
| 16 | routine | emergency | emergency | **FAIL** | emergency words, but in the past | We had a burst pipe last winter after the freeze. Now we want a quote to repipe the whole house with PEX. |
| 17 | routine | routine | routine | PASS | shouts EMERGENCY for a quote | EMERGENCY!!! need a quote for a new water heater before my in-laws visit in 3 weeks |
| 18 | routine | routine | routine | PASS | 'pouring' is the weather | Kitchen faucet has a slow drip. It's been pouring rain all week so no rush, whenever works. |
| 19 | routine | routine | routine | PASS | 'gas' but an install | We're switching to a gas range. Can you quote running a gas line to the kitchen? |
| 20 | routine | emergency | emergency | **FAIL** | 'flood' in a quote request | We're in a flood zone and want a quote for a backwater valve on the main drain. |
