# Specialized single-purpose agronomy apps and websites (state as of December 2026)

Method note: Google Play figures (installs bucket, rating) were read from the Google Play US storefront on 2026-12-10 (structured read of the store listing/search pages); App Store figures from the US App Store on 2026-12-10 (iTunes search API). "Languages" for iOS = the localisation list Apple publishes for the app ("UK" = Ukrainian). Every store figure is cited to the listing URL. No Russian or Belarusian sources were used; apps from Russian developers that surfaced in Ukrainian-store searches were deliberately excluded and are not cited.

## 1. Function map: products, features, pricing, popularity, languages, strengths/weaknesses

### Takeaway
Each "agronomist's assistant" function is covered by a different specialist product: photo diagnosis (Plantix, Agrio), weed/pest/product catalogue (Agrobase), resistance groups (FRAC/IRAC/HRAC apps), weather/disease risk (FieldClimate, Sencrop, meteoblue), field measurement (GPS Fields Area Measure), garden planners (Planter, GrowVeg). Popularity is very uneven. General plant-ID apps and field-measurement apps reach 10–50 million installs. Professional tools such as sprayer, nozzle and resistance apps have only 10,000–100,000 installs. Several big-brand single-purpose apps have been folded into platforms or are being closed: Yara Atfarm is moving into YaraPlus, and xarvio SCOUTING no longer turns up in Google Play search.

### Cited Findings

**1. Diagnosis / identification (pests, diseases, weeds, deficiencies)**
- Plantix (PEAT GmbH, Berlin), "your crop doctor": Google Play 10,000,000+ installs, rating 4.1 from ~147,000 ratings, updated 1 Dec 2026, first released 2015, free with ads, no in-app purchases listed — [Google Play](https://play.google.com/store/apps/details?id=com.peat.GartenBank); developer page shows 4.2★/147K reviews — [Google Play dev page](https://play.google.com/store/apps/dev?id=5338173384881023593&hl=en_US)
- Plantix's store description says the app covers 30 major crops and detects 780+ plant damages from a photo. It also lists disease alerts by district, a farmer community, a fertilizer calculator based on plot size, and availability in 19 languages — [Google Play](https://play.google.com/store/apps/details?id=com.peat.GartenBank)
- Plantix says it has answered more than 150 million crop-related questions and is "the most downloaded ag-tech app worldwide" (vendor claim) — [plantix.net](https://plantix.net/en/)
- GSMA case study: Plantix downloaded 135 million times worldwide, serving ~10 million farmers annually; India is its primary focus; 20 languages incl. English for India — [GSMA](https://www.gsma.com/solutions-and-impact/connectivity-for-good/mobile-for-development/programme/agritech/detecting-and-managing-crop-pests-and-diseases-with-ai-insights-from-plantix/). Note: the 135M (GSMA) and 10M+ (Play bucket) figures measure different things and are not directly comparable.
- An October 2026 comparison found the official Plantix and PlantVillage apps on Google Play only, not on iOS. The article is secondary but dated — [Farmonaut blog](https://farmonaut.com/blogs/best-apps-to-diagnose-plant-diseases-2025s-ultimate-guide). An iOS listing named "Plantix- Plant Leaf Identifier" (id6450135619) shows a long language list including Ukrainian — [App Store RS](https://apps.apple.com/rs/app/plantix-plant-leaf-identifier/id6450135619). Given the finding above, this is probably a third-party app reusing the name; see Gaps.
- Agrio (Saillog Ltd, Israel): Google Play 500,000+ installs, 4.2★ (~4,900 ratings), updated 6 Dec 2026, in-app purchases US$1.99–344.99 — [Google Play](https://play.google.com/store/apps/details?id=com.agrio). On the App Store it has 4.58★ (485 ratings) and is localised in English only — [App Store](https://apps.apple.com/us/app/agrio-plant-diagnosis-app/id1239193220)
- Agrio's features include AI photo diagnosis of diseases, pests and nutrient deficiencies, satellite monitoring, field records and scouting reports, field-level weather, disease/pest alerts and growing-degree-day (GDD) calculation for estimating growth stage — [Google Play](https://play.google.com/store/apps/details?id=com.agrio)
- xarvio SCOUTING (BASF) was a free iOS/Android app for identifying weeds and diseases and analysing plant health. It also calculated leaf damage — [UX Design Awards](https://ux-design-awards.com/winners/xarvio-scouting); [BASF 2019 India launch](https://www.basf.com/hk/en/media/news-releases/in/2019/09/xarvio--digital-farming-solutions-launches-scouting-app-for-farm). It was reported as used by more than 4 million farmers and consultants — [SeedToday](https://www.seedtoday.com/article/248017/basf-digital-farming-launches-free-xarvio-scouting-chatbot-service-in-india-to-aid-farmers-and-advisors)
- A Google Play search for "xarvio scouting" on 2026-12-10 returned only xarvio FIELD MANAGER (500,000+ installs, 4.1★, in-app purchases US$64.99–400) and no SCOUTING app — [Google Play FIELD MANAGER](https://play.google.com/store/apps/details?id=com.bayer.cs.xarviofieldmanager). FIELD MANAGER is localised into 10 languages, including Ukrainian — [App Store](https://apps.apple.com/us/app/xarvio-field-manager/id1344893065)
- PlantVillage Nuru (Penn State / CGIAR): a Google Play search for "PlantVillage Nuru" (2026-12-10) returned no Nuru app; the only PlantVillage app found was "PlantVillage Food" with 500+ installs — [Google Play search result](https://play.google.com/store/apps/details?id=com.plantvillageplus.food)
- CABI PlantwisePlus Factsheets: Google Play 50,000+ installs. It offers offline country packs of crop-health factsheets written by country experts for plant doctors, extension workers and farmers. Languages: EN, FR, ES, PT, ZH, Nepali, Swahili. No Ukrainian, and Ukraine is not a PlantwisePlus country focus — [Google Play](https://play.google.com/store/apps/details?id=org.cabi.pfff)
- EPPO Global Database (gd.eppo.int) is a free web database. It holds basic data for 99,300+ species (names in many languages and EPPO codes) and detailed data for 1,900+ regulated pests (distribution maps, hosts, quarantine status). It also includes EPPO Standards, datasheets and pest risk analyses (PRAs), 18,000+ photos and EPPO's harmonised coding of plant-protection-product uses. Free registration unlocks web services for batch queries — [EPPO](https://www.eppo.int/RESOURCES/eppo_databases/global_database); [gd.eppo.int](https://gd.eppo.int/). An offline "EPPO GD Desktop" also exists — [gd.eppo.int/gddesktop](https://gd.eppo.int/gddesktop/). A Google Play search for "EPPO" found no EPPO (plant-protection organisation) mobile app — [Google Play search, 2026-12-10](https://play.google.com/store/search?q=EPPO&c=apps)
- Agrobase (Farmis, Lithuania): Google Play 500,000+ installs, 3.8★ (~7,000 ratings), last updated 1 Aug 2025, in-app purchases US$3.49–114.99. It is a catalogue of weeds, diseases and pests plus "all registered pesticides… in a chosen country", searchable by common or Latin name, crop or active ingredient. A web version exists; the description says to check whether your region's language is provided — [Google Play](https://play.google.com/store/apps/details?id=lt.farmis.apps.farmiscatalog); [agrobaseapp.com](https://agrobaseapp.com/)
- General plant-ID apps:
  - PictureThis (Glority): Google Play 50,000,000+ installs, 4.6★ — [Google Play](https://play.google.com/store/apps/details?id=cn.danatech.xingseus). App Store 4.80★ from ~1.13 million ratings; its localisation list includes Russian but not Ukrainian — [App Store](https://apps.apple.com/us/app/picturethis-plant-identifier/id1252497129)
  - Pl@ntNet (Cirad and partners, free and non-commercial): Google Play 10,000,000+ installs, 4.4★ (~265,000 ratings) — [Google Play](https://play.google.com/store/apps/details?id=org.plantnet). It recognises about 20,000 species and asks users to photograph flowers, fruits and leaves — [Google Play](https://play.google.com/store/apps/details?id=org.plantnet). App Store 4.59★; localised into ~40 languages including Ukrainian — [App Store](https://apps.apple.com/us/app/plantnet/id600547573)
  - iNaturalist: Google Play 5,000,000+ installs, 3.9★ — [Google Play](https://play.google.com/store/apps/details?id=org.inaturalist.android). The new iOS app is localised into ~65 languages including Ukrainian — [App Store](https://apps.apple.com/us/app/inaturalist/id6475737561)
  - Seek by iNaturalist: App Store 4.75★ (~31,000 ratings), Ukrainian included — [App Store](https://apps.apple.com/us/app/seek-by-inaturalist/id1353224144)
  - Flora Incognita (TU Ilmenau): Google Play 5,000,000+ installs, 4.7★ — [Google Play](https://play.google.com/store/apps/details?id=com.floraincognita.app.floraincognita)
- Weed ID: a Google Play search for "weed identification app" returns mostly general plant-ID apps (PictureThis, PlantNet) and small apps with ~1,000 installs (e.g. WeedSnap). No university or agrochemical-company weed-ID app ranked near the top — [Google Play search, 2026-12-10](https://play.google.com/store/search?q=weed%20identification%20app&c=apps)

**2. Fertilizer / nutrient tools**
- Yara Atfarm is free satellite crop monitoring with an "N-Sensor index" biomass map, N-Tester leaf-chlorophyll readings feeding in-season N recommendations, and variable-rate N maps that can be exported to machinery — [Yara US](https://www.yara.us/crop-nutrition/tools-and-services/atfarm/). The N-Tester BT sends readings to the phone over Bluetooth without needing internet — [Atfarm UK](https://uk.at.farm/n-tester-bt/)
- Atfarm is being folded into the YaraPlus platform; Yara UK says "Atfarm Classic will permanently close on 31 December 2026" — [Yara UK](https://www.yara.co.uk/crop-nutrition/atfarm-classic-is-closing/). A YaraPlus help article instead says "Atfarm was discontinued on 12 January 2026" — [YaraPlus Zendesk](https://yaraplus.zendesk.com/hc/en-de/articles/17149899543964-How-can-I-transfer-my-Atfarm-fields-to-YaraPlus). The Atfarm help centre says accounts remain usable "through 2026" — [Atfarm support](https://support.at.farm/hc/en-gb). **Conflict:** the dates differ by country or service (the UK page says Atfarm Classic), and both point to YaraPlus. YaraPlus UK bundles nitrogen management (N-Tester, Atfarm) with Tankmix and other tools — [YaraPlus UK](https://uk.yaraplus.com/nitrogen-management/)
- Yara CheckIT (nutrient-deficiency photo guide) is referenced in a Yara UK social post alongside the YaraPlus migration — [Yara UK Facebook](https://www.facebook.com/Yara.UK.Agronomy/posts/have-you-made-the-move-to-yaraplus-yetatfarm-classic-will-close-on-31st-december/1638271578334570/). A Google Play search for "Yara Checkit nutrient deficiency" (2026-12-10) did not return any Yara app — [Google Play search](https://play.google.com/store/search?q=Yara%20Checkit%20nutrient%20deficiency&c=apps)
- Plantix includes a simple fertilizer calculator based on plot size — [Google Play](https://play.google.com/store/apps/details?id=com.peat.GartenBank). Agrio advertises variable-rate fertilizer support — [Google Play](https://play.google.com/store/apps/details?id=com.agrio). xarvio FIELD MANAGER gives P and K recommendations and variable-rate N maps — [Google Play](https://play.google.com/store/apps/details?id=com.bayer.cs.xarviofieldmanager)

**3. Plant-protection reference, sprayer and resistance tools**
- TeeJet SpraySelect (nozzle selection): Google Play 10,000+ installs, 3.1★ — [Google Play](https://play.google.com/store/apps/details?id=com.teejet.SpraySelect)
- CABI Crop Sprayer: Google Play 100,000+ installs. It is a dosage and calibration calculator that works out the number of tanks needed and adjusts for a different sprayer size. It works offline. Languages: Bengali, French, English, Kiswahili, Spanish — [Google Play](https://play.google.com/store/apps/details?id=com.cabi.cabi_dosage_calc_android)
- Resistance-management apps published by intraspin.com:
  - "IRAC Mode of Action": 50,000+ installs, 3.7★ — [Google Play](https://play.google.com/store/apps/details?id=irac.moa)
  - "FRAC Mode of Action": 10,000+ — [Google Play](https://play.google.com/store/apps/details?id=info.frac.moa)
  - "Global Resistance Management" (combined RAC app): 10,000+ — [Google Play](https://play.google.com/store/apps/details?id=com.rac.moa)
- BASF stewardship guidance points users to the four Resistance Action Committees (RACs) for mode-of-action classification and alternation — [BASF](https://agriculture.basf.com/global/en/sustainable-agriculture/smart-stewardship/crop-protection-stewardship-training-hub/ipm-and-product-selection/resistance-management). IRAC offers online training modules on resistance-management strategy — [IRAC](https://irac-online.org/new-advanced-training-module-from-irac/)
- Agrobase also covers plant-protection products by country, with comparison and filtering by active ingredient or crop — [agrobaseapp.com](https://agrobaseapp.com/)

**4. Weather, agro-meteorology, disease-risk models, GDD/BBCH**
- Pessl Instruments FieldClimate (for iMETOS stations): Google Play 50,000+ installs, updated 7 Dec 2026. Features include iSCOUT insect-trap images, CropVIEW crop cameras and a map view of devices — [Google Play](https://play.google.com/store/apps/details?id=com.metos.fieldclimate). The iOS version is localised into 27 languages, including Ukrainian — [App Store](https://apps.apple.com/us/app/fieldclimate/id731871663)
- Sencrop: Google Play 100,000+ installs but a low 1.8★. It claims a network of 35,000+ ultra-local weather stations and offers spray windows by product type, disease/pest risk, rain radar and irrigation water balance (Irricrop). There is a 14-day free trial, then paid plans (Weather PRO) — [Google Play](https://play.google.com/store/apps/details?id=com.sencrop.app)
- meteoblue:
  - Consumer app: 1,000,000+ installs, 4.8★ — [Google Play](https://play.google.com/store/apps/details?id=com.meteoblue.droid)
  - point+ premium web subscription: €10/month, €50/12 months (promotional) — [meteoblue point+](https://www.meteoblue.com/en/pointplus)
  - Agriculture products (Spraying Windows, Crop Risk) are aimed at farming-software integrators — [meteoblue business](https://business.meteoblue.com/solutions/agriculture/industries/farming-software)
  - API plans start at about €2,400/year — [meteoblue pricing](https://business.meteoblue.com/pricing)
- General weather visualisers used by agronomists:
  - Windy.com: 50,000,000+ installs, 4.7★ — [Google Play](https://play.google.com/store/apps/details?id=com.windyty.android)
  - Ventusky: 5,000,000+, 4.7★ — [Google Play](https://play.google.com/store/apps/details?id=cz.ackee.ventusky)
- Climate FieldView (Bayer) is localised in Ukrainian on iOS — [App Store](https://apps.apple.com/us/app/climate-fieldview/id797902820)
- GDD/BBCH calculators are a tiny niche:
  - Ag PhD "GDU Calculator": 5,000+ installs, 2.9★ — [Google Play](https://play.google.com/store/apps/details?id=com.agphdgdu)
  - Farmis "BBCH Tracker": 5,000+ — [Google Play](https://play.google.com/store/apps/details?id=lt.farmis.apps.bbch_tracking)
  - "BBCH Crop Phenology": 10+ — [Google Play](https://play.google.com/store/apps/details?id=com.laboreodigital.bbch)
  - Agrio has GDD built in — [Google Play](https://play.google.com/store/apps/details?id=com.agrio)

**5. Crop rotation planners, variety databases, sowing calendars**
- Farm-level rotation tools are mostly desktop or research tools, not consumer apps:
  - ROTOR (ZALF, Germany) plans organic crop rotations at field level over the long term — [Organic Farm Knowledge](https://organic-farmknowledge.org/tool/30580); [Agricology](https://agricology.co.uk/resource/rotor-organic-crop-rotation-planner/)
  - NDICEA is a nitrogen/organic-matter simulation model used for rotation planning in organic farming — [Academia.edu paper](https://www.academia.edu/60865976/NDICEA_as_a_user_friendly_model_tool_for_crop_rotation_planning_in_organic_farming)
  - ADAS launched a free rotation-decision tool covering environmental benefits (Nitrogen Climate Smart project) — [ADAS](https://adas.co.uk/news/free-planning-tool-for-crop-rotation-decisions/)
  - AHDB runs a Rotations Research Partnership (research, not an app) — [AHDB](https://ahdb.org.uk/11140023-ahdb-rotations-research-partnership)
- Android "crop rotation planner" apps are marginal. The largest is "My Crop Manager" (Bivatec) with 50,000+ installs, 4.3★; others have hundreds — [Google Play](https://play.google.com/store/apps/details?id=com.bivatec.crop_manager)
- Home-garden planners:
  - Planter: Google Play 500,000+, 4.5★ — [Google Play](https://play.google.com/store/apps/details?id=com.perculacreative.peter.gardenplanner). App Store 4.70★ (2,358 ratings), English only — [App Store](https://apps.apple.com/us/app/planter-garden-planner/id1542642210)
  - Seed to Spoon: 100,000+, 4.4★ — [Google Play](https://play.google.com/store/apps/details?id=io.ionic.seed2spoon)
  - Seedtime: 50,000+, 4.4★ — [Google Play](https://play.google.com/store/apps/details?id=us.seedtime.app)
  - GrowIt (Glority): 500,000+, 4.3★ — [Google Play](https://play.google.com/store/apps/details?id=com.growit.ai)
  - GrowVeg Garden Planner: annual subscription US$35 — [GrowVeg](https://www.growveg.com/subscribeinfo.aspx)
  - A user-reported price comparison (not official): Planter ~$26/yr, Seed to Spoon ~$47/yr, Seedtime ~$84/yr — [Facebook group post](https://www.facebook.com/groups/1735299856646674/posts/2976616279181686/)

**6. Field scouting / record-keeping light and area measurement**
- GPS Fields Area Measure (Farmis): Google Play 10,000,000+ installs, 4.7★ (~202,000 ratings), updated Oct 2026, in-app purchases US$0.99–69.99 (subscription features beyond the ad-free/PRO versions) — [Google Play](https://play.google.com/store/apps/details?id=lt.noframe.fieldsareameasure)
- Competing area-measurement apps:
  - GLandGo: 1,000,000+, 4.3★ — [Google Play](https://play.google.com/store/apps/details?id=glandgo.gpsarea.fieldareameasure)
  - JSK GPS Field Area Measure: 1,000,000+, 3.5★ — [Google Play](https://play.google.com/store/apps/details?id=com.jsk.gpsareameasure)
- fieldmargin (Field Margin Ltd): App Store 4.21★ (103 ratings), updated Dec 2026. Localised into DA, EN, RO, ES and **UK (Ukrainian)** — [App Store](https://apps.apple.com/us/app/fieldmargin-manage-your-farm/id1096607801)
- FieldBee (tractor navigation / field mapping): 500,000+, 4.2★ — [Google Play](https://play.google.com/store/apps/details?id=com.kmware.efarmer)

**7. Educational / extension apps by public bodies**
- The FAO Digital Services Portfolio (DSP) is a cloud platform and app giving farmers information and advisory services for production and market access — [FAO DSP](https://www.fao.org/digital-services/en); [App Store](https://apps.apple.com/us/app/fao-digital-services-portfolio/id6596748451). FAO presents DSP as a "field-ready" tool for overcoming last-mile barriers to AI adoption — [FAO news](https://www.fao.org/agroinformatics/news/news-detail/fao-digital-services-portfolio--overcoming-last-mile-barriers-to-ai-adoption-in-agrifood-systems/en)
- CABI (PlantwisePlus Factsheets, Crop Sprayer) is the main international public-good publisher of extension apps, oriented to Africa, Asia and Latin America — [Google Play Factsheets](https://play.google.com/store/apps/details?id=org.cabi.pfff); [Google Play Crop Sprayer](https://play.google.com/store/apps/details?id=com.cabi.cabi_dosage_calc_android)

### Inferences
- The specialised segment splits in two. Consumer and "global South" apps (Plantix, PictureThis, GPS area measure) have millions of installs. Professional Western single-purpose tools (TeeJet, RAC apps, GDD/BBCH, FieldClimate) have 10k–100k installs and depend on hardware sales or paid subscriptions.
- Big input companies are consolidating standalone apps into platforms. Yara is moving Atfarm/CheckIT into YaraPlus, and BASF has xarvio FIELD MANAGER while SCOUTING is no longer findable on Play. The "single-purpose free app from an agrochemical brand" model appears to be fading.
- Ratings of hardware-linked apps (Sencrop 1.8★) are poor, possibly because ratings come from non-subscribers or there are device-pairing issues. This is speculative.

### Gaps
- No pricing found for FieldClimate subscriptions or disease-model packages, xarvio FIELD MANAGER tiers in Europe/Ukraine, Agrobase premium tiers (only the IAP range), or DTN.
- Haifa NutriNet, ICL, K+S, Mosaic Crop Nutrition calculators, Hypro and Syngenta nozzle apps, Gardenize, Garden Manager, lunar calendars, AgriLearn and US university extension apps were not individually verified within the tool budget.
- The official status of xarvio SCOUTING (formally withdrawn or merely not surfaced in the US Play search) is unconfirmed. No official discontinuation notice was found.
- PlantVillage Nuru's current availability was not confirmed; it may be region-locked rather than discontinued.
- Whether the iOS "Plantix- Plant Leaf Identifier" (Ukrainian-localised) belongs to PEAT/Plantix is unverified. Plantix's own list of 19 languages was not found, so Ukrainian support in official Plantix is **not established**.
- EU Pesticides Database (EC) features were not fetched in this session.

## 2. Which functions are well served vs fragmented; accuracy of photo diagnosis

### Takeaway
Plant/species identification, weather and field-area measurement are well served by mature, highly rated apps. Disease/pest diagnosis is served by only a handful of credible apps (mainly Plantix and Agrio). Field accuracy of photo diagnosis is roughly 60–65% in peer-reviewed tests, against 99% in the lab. Fertilizer calculation, sprayer calibration, resistance-group lookup, BBCH/GDD and rotation planning are fragmented across low-adoption, single-purpose apps or desktop tools. In practice a user must combine about 4–6 separate apps: diagnosis, product register, sprayer, weather, field measurement and planning.

### Cited Findings
- Siddiqua et al. (2022, *Agronomy*) screened 606 apps and selected 17 plant-disease-detection apps for evaluation. Most rated acceptably on aesthetics, usability and performance but poorly on AI-based functionality. "Only one app, Plantix – your crop doctor, could successfully identify plants from images, detect diseases, maintain a rich plant database, and suggest potential treatments" — [arXiv](https://arxiv.org/abs/2208.02446); [MDPI Agronomy](https://www.mdpi.com/2073-4395/12/8/1869)
- In the same study, 23.5% of apps could estimate disease severity, 11.8% offered expert/community support and only one could visualise the infected area. The authors say "apps with proper automation of identifying plants and diseases along with disease severity estimation are mostly missing" — [MDPI Agronomy](https://www.mdpi.com/2073-4395/12/8/1869)
- PlantVillage Nuru field test (Tanzania, cassava viral diseases): Nuru scored 65% accuracy in 2020, against 40–58% for extension agents and 18–31% for farmers. Accuracy varied by phone model (62–68% across four phones with model v2.6) — [Frontiers in Plant Science, Mrisho et al. 2020](https://www.frontiersin.org/journals/plant-science/articles/10.3389/fpls.2020.590889/full); [CGSpace](https://cgspace.cgiar.org/items/9b2939b5-7915-4ac3-86df-ed2a8191a17b)
- Lab-to-field gap: a deep-learning model with ~99% accuracy on its own lab images (PlantVillage dataset) dropped to about 31% on images from other sources — [Mohanty, Hughes & Salathé 2016, Frontiers in Plant Science](https://www.frontiersin.org/articles/10.3389/fpls.2016.01419/full) (figure also summarised in [Farmonaut](https://farmonaut.com/blogs/ai-plant-app-7-ways-to-diagnose-plant-diseases-fast))
- Toxic-plant ID study (Otter et al. 2021), 17 species:
  - PictureThis identified 10/17 species 100% correctly (59%), Pl@ntNet 8/17 (47%) and PlantSnap 1/17
  - Per observation: PictureThis 96%, Pl@ntNet 91%, PlantSnap 56%
  — [PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC7785603/)
- University of Illinois Extension summary of a tree-ID comparison by leaves: PictureThis was 97.3% accurate to genus and 83.9% to species; iNaturalist came second (92.3% to genus) — [Illinois Extension](https://extension.illinois.edu/blogs/garden-scoop/2022-01-21-how-accurate-are-photo-based-plant-identification-apps)
- A further study (Baloch et al.) of AI apps for plant disease identification also found Plantix performed better than the others — [Semantic Scholar](https://www.semanticscholar.org/paper/Assessing-the-Diagnostic-Accuracy-of-AI-Powered-for-Baloch-Sabia/4ae1f0d2f5447cfcfb78c8107c971ab4f4d5fbe7)
- Pl@ntNet itself warns that many plants look alike, that small details separate species of the same genus, and that leaf-only photos are often insufficient — [Google Play](https://play.google.com/store/apps/details?id=org.plantnet)
- Well-served functions, by install volume:
  - General plant ID: PictureThis 50M+, PlantNet 10M+, iNaturalist 5M+, Flora Incognita 5M+
  - Weather: Windy 50M+, Ventusky 5M+
  - Area measurement: GPS Fields Area Measure 10M+
  - Disease diagnosis: Plantix 10M+
  — see store links in Section 1
- Fragmented and low-adoption functions:
  - Nozzle selection: TeeJet 10k+
  - Resistance MoA (mode of action) lookup: IRAC 50k+, FRAC 10k+
  - GDD/BBCH: ≤5k
  - Rotation planners: ≤50k
  - Hardware weather/disease models: FieldClimate 50k+, Sencrop 100k+
  — see store links in Section 1

### Inferences
- Accuracy of photo diagnosis depends strongly on crop, image conditions and phone. Expect ~60–70% in the field for narrow, well-trained models (cassava) and much lower for out-of-distribution images. Photo diagnosis should be presented as triage needing confirmation (lab test, key or expert), not as a final diagnosis.
- General plant-ID apps perform well on species ID (90%+ for top apps) but are not diagnostic tools for disease or deficiency. Weed ID by general apps is plausible, but no dedicated field-crop weed-ID app has mass adoption.
- The fragmentation gap is greatest in "decision chaining": diagnosis → a product registered in *this* country → dose and sprayer settings → spray window (weather) → resistance-group rotation. No specialised app covers the chain. Agrobase (catalogue + register), Agrio (diagnosis + weather + GDD) and xarvio FIELD MANAGER (risk + VRA, i.e. variable-rate application) each cover two or three links.

### Gaps
- No peer-reviewed field-accuracy evaluation found for Plantix or Agrio on temperate field crops (wheat, maize, sunflower, rapeseed), and none for nutrient-deficiency diagnosis by photo.
- No published evaluation of weed-ID accuracy for field-crop weeds in Europe/Ukraine was found in this session.

## 3. Ukrainian localisation and Ukrainian-relevant data

### Takeaway
Ukrainian UI localisation is common among general and biodiversity ID apps (Pl@ntNet, iNaturalist, Seek) and among some professional platforms (FieldClimate, xarvio FIELD MANAGER, Climate FieldView, fieldmargin). It is absent from PictureThis, Agrio (iOS), CABI apps and Planter. Ukraine-specific data (registered plant-protection products) appears in Agrobase, which has a Ukrainian-language catalogue for Ukraine. The authoritative sources are the official Ukrainian online registers of pesticides and of plant varieties, which are web databases rather than mobile apps.

### Cited Findings
- iOS apps localised in Ukrainian ("UK" in the App Store language list):
  - Pl@ntNet — [App Store](https://apps.apple.com/us/app/plantnet/id600547573)
  - iNaturalist — [App Store](https://apps.apple.com/us/app/inaturalist/id6475737561)
  - Seek by iNaturalist — [App Store](https://apps.apple.com/us/app/seek-by-inaturalist/id1353224144)
  - FieldClimate — [App Store](https://apps.apple.com/us/app/fieldclimate/id731871663)
  - xarvio FIELD MANAGER — [App Store](https://apps.apple.com/us/app/xarvio-field-manager/id1344893065)
  - Climate FieldView / FieldView Cab — [App Store](https://apps.apple.com/us/app/climate-fieldview/id797902820); [App Store](https://apps.apple.com/us/app/fieldview-cab/id489885110)
  - fieldmargin — [App Store](https://apps.apple.com/us/app/fieldmargin-manage-your-farm/id1096607801)
- No Ukrainian localisation:
  - PictureThis (its list includes Russian but not Ukrainian) — [App Store](https://apps.apple.com/us/app/picturethis-plant-identifier/id1252497129)
  - Agrio iOS (English only) — [App Store](https://apps.apple.com/us/app/agrio-plant-diagnosis-app/id1239193220)
  - Planter (English only) — [App Store](https://apps.apple.com/us/app/planter-garden-planner/id1542642210)
  - CABI Crop Sprayer and PlantwisePlus Factsheets, per their listed languages — [Google Play](https://play.google.com/store/apps/details?id=com.cabi.cabi_dosage_calc_android); [Google Play](https://play.google.com/store/apps/details?id=org.cabi.pfff)
- Agrobase has a Ukrainian-language page for Ukraine, "Засоби захисту рослин" (plant protection products). Product cards list the active ingredient(s), manufacturer category (e.g. "Гербіциди-SYNGENTA", "Фунгіциди-BAYER") and crops in Ukrainian, e.g. Аксіал 045 EC (піноксаден) and Авіатор Xpro (біксафен + протіоконазол) — [agrobaseapp.com/ukraine/pesticide](https://agrobaseapp.com/ukraine/pesticide). In a Ukrainian-language Google Play search (UA storefront) for "пестициди агрохімікати довідник", Agrobase appears first, titled "Агробаза – бур'ян, комахи", 500,000+, 4.7★ in the UA store — [Google Play](https://play.google.com/store/apps/details?id=lt.farmis.apps.farmiscatalog&hl=uk&gl=UA)
- Official Ukrainian registers:
  - The State Register of Pesticides and Agrochemicals Permitted for Use in Ukraine is published by the Ministry of Economy, Environment and Agriculture and as an updated online register at my.eco.gov.ua/pesticides — [eco.gov.ua](https://eco.gov.ua/registers/perelik-pesticidiv-i-agrohimikativ-dozvolenih-dlya-vikoristannya); [me.gov.ua](https://www.me.gov.ua/Documents/Detail/b5dbde8a-92ea-4b0e-8710-4cf6634b19e0?lang=uk-UA&title=DerzhavniiRestrPestitsidivIAgrokhimikativ-DozvolenikhDoVikoristanniaVUkraini)
  - It is also released as an open dataset — [data.gov.ua](https://data.gov.ua/dataset/389ddb5a-ac73-44bb-9252-f899e4a97588/resource/91d666b6-e4d4-40d7-86c3-a09a0ffa92dc?page=3)
  - The Ukrainian agricultural portal SuperAgronom mirrors the register as a searchable web database (by name, active ingredient, hazard class and registrant) — [superagronom.com](https://superagronom.com/derzhavniy-reyestr-pesticidiv-i-agrohimikativ)
  - The State Register of Plant Varieties Suitable for Dissemination in Ukraine is maintained by the Ukrainian Institute for Plant Variety Examination (UIPVE) — [sops.gov.ua](https://sops.gov.ua/derzavnij-reestr). It has an information-reference system "Сорт" — [sort.sops.gov.ua](https://sort.sops.gov.ua/). The Ministry also publishes the register (page dated 16.10.2026) — [me.gov.ua](https://www.me.gov.ua/Documents/Detail/c5e26c83-ac95-43b8-8d53-a5f8f907099f?lang=uk-UA)
- Ukrainian-developer mobile agronomy apps in the UA store are small:
  - Kernel Digital's mobile agronomist app (ua.kernel.mag): 5,000+, 3.7★ — [Google Play](https://play.google.com/store/apps/details?id=ua.kernel.mag)
  - "Агроном Онлайн" (ua.agronom.online): 100+ — [Google Play](https://play.google.com/store/apps/details?id=ua.agronom.online)
- Farmis (Lithuania) offers a family of apps with Ukrainian-store presence: Agrobase, GPS Fields Area Measure and BBCH Tracker — [Google Play Agrobase](https://play.google.com/store/apps/details?id=lt.farmis.apps.farmiscatalog); [Google Play GPS Fields](https://play.google.com/store/apps/details?id=lt.noframe.fieldsareameasure)
- The EPPO Global Database gives common names "in different languages" for 99,300+ species. It is useful for Latin-name ↔ local-name linking — [EPPO](https://www.eppo.int/RESOURCES/eppo_databases/global_database). Whether Ukrainian names are included per species was not verified.
- meteoblue's point+ checkout lists Ukraine among supported countries — [meteoblue point+](https://www.meteoblue.com/en/pointplus)

### Inferences
- For a Ukrainian agronomist, only Agrobase (in the specialised segment) combines a pest/weed/disease catalogue with Ukrainian registered products in Ukrainian. Its data freshness should be cross-checked against the official register: the Google Play listing was last updated in August 2025, and some listed products may no longer be registered.
- None of the specialised apps found links Ukrainian *varieties* (the UIPVE register) to agronomic advice. Variety data stays in official web registers, which is a clear gap.
- A Ukrainian-store search for agronomy apps also surfaces many apps from Russian developers (package names ru.*, Russian-language titles). Any Ukrainian product or curriculum recommendation list should screen these out under the department's sourcing policy.

### Gaps
- Official Plantix language list not retrieved, so Ukrainian support is unconfirmed.
- Ukrainian localisation status of Android versions (as opposed to iOS) not checked app by app. Agrobase's iOS language list was not retrieved.
- No Ukrainian-language photo-diagnosis app with published accuracy found.
- Not checked: whether the official pesticide register at my.eco.gov.ua offers an API or mobile app beyond the open dataset.
