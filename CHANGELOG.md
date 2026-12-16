# Changelog

## [v2.0.6](https://github.com/IFRCGo/go-api/compare/v2.0.5..v2.0.6) - 2026-12-16
### Changes:

#### 🚀  Features

- *(dref)* Add public-active-dref endpoint for public pages - ([858704d](https://github.com/IFRCGo/go-api/commit/858704da5ddf6db3f9fe10b1055fd1df13039435))
- *(dref)* Add status filter to dref list filters - ([8925d0f](https://github.com/IFRCGo/go-api/commit/8925d0ff403126f89d5a1e16d6478a2ef5d7b47d))
- *(eap)* Make active-eap list public - ([76e5598](https://github.com/IFRCGo/go-api/commit/76e5598ecc1808b3f2cf932409744df0e8d2624a))

#### 🐛 Bug Fixes

- *(dref)* Restrict dref share endpoints to users with access - ([7e436c7](https://github.com/IFRCGo/go-api/commit/7e436c7f3d616da1feefe35faf78c537b7ee2972))
- *(eap)* Allow only users with edit access to share an EAP - ([0ecef8d](https://github.com/IFRCGo/go-api/commit/0ecef8d2d4cec833f56b37eb920772f6481b5098))
- *(event)* Apply visibility on event slug lookup - ([3229a74](https://github.com/IFRCGo/go-api/commit/3229a746cd2d3df9463922dba4802c3b90393f3e))

#### ⚙️ Miscellaneous Tasks

- *(schema)* Update openapi schema - ([dd374bf](https://github.com/IFRCGo/go-api/commit/dd374bfce0e7eeee2426f34cde77caaf6a374393))

### 🍻 Pull Requests (1)
- (#2911) [Feat(dref): public DREF and EAP lists for the landing page](https://github.com/IFRCGo/go-api/pull/2911)


## [v2.0.5](https://github.com/IFRCGo/go-api/compare/v2.0.4..v2.0.5) - 2026-12-16
### Changes:

#### 🚀  Features

- *(dref)* Limit challenges and lessons summaries to one paragraph - ([2f5be00](https://github.com/IFRCGo/go-api/commit/2f5be0015ee531bd6ed2f6c26c66f104a1dfd53a))
- *(dref)* Refine summary section lengths - ([195c016](https://github.com/IFRCGo/go-api/commit/195c016f988ec5f5e5d3c04f38fa00e61de493ad))

#### 🐛 Bug Fixes

- *(appeals)* APD_endDate or APP_endDate in ingest_appeals - ([6d02073](https://github.com/IFRCGo/go-api/commit/6d0207301029f30f4dc282d36bc602f8b8a20b72))
- *(dref)* Cap summary section lengths - ([b16f66f](https://github.com/IFRCGo/go-api/commit/b16f66fb407d7312278ec29343e748d75f336c95))
- *(dref)* Stop padding short situational overview summaries - ([3dd0fd9](https://github.com/IFRCGo/go-api/commit/3dd0fd9f3ca2b8326eb6730073c15a724fe556c7))

### 🍻 Pull Requests (3)
- (#2883) [Feat/ Refine dref summary section](https://github.com/IFRCGo/go-api/pull/2883)
- (#2922) [Chore(deps): bump django from 5.2.17 to 5.2.20](https://github.com/IFRCGo/go-api/pull/2922)
- (#2925) [Fix(appeals): APD_endDate or APP_endDate in ingest_appeals](https://github.com/IFRCGo/go-api/pull/2925)


## [v2.0.4](https://github.com/IFRCGo/go-api/compare/v2.0.3..v2.0.4) - 2026-12-04
### Changes:

#### 🐛 Bug Fixes

- *(appeals)* Give warning to Django log about missing country - ([42a90cc](https://github.com/IFRCGo/go-api/commit/42a90ccf44c9e97d4d0f6f20f9305aa654fe55b6))
- *(field-report)* Only allow IFRC and NS visibility for review countries - ([10fb5ca](https://github.com/IFRCGo/go-api/commit/10fb5ca96f0d15c0afaa02ec15ca47739bcc2a67))

#### 🧪 Testing

- Replace snapshottest with behaviour assertions - ([5a75c16](https://github.com/IFRCGo/go-api/commit/5a75c16bd801e551d9e1f689af248d847980d981))

### 🍻 Pull Requests (3)
- (#2918) [Test: replace snapshot tests with behaviour assertions](https://github.com/IFRCGo/go-api/pull/2918)
- (#2919) [Fix(field-report): only allow IFRC and NS visibility for review countries](https://github.com/IFRCGo/go-api/pull/2919)
- (#2920) [Fix(appeals): give warning to Django log about missing country](https://github.com/IFRCGo/go-api/pull/2920)


## [v2.0.3](https://github.com/IFRCGo/go-api/compare/v2.0.2..v2.0.3) - 2026-12-03
### Changes:

#### 🚀  Features

- *(dref)* Use Django Group-based regional focal points for Alerts cc - ([cd17687](https://github.com/IFRCGo/go-api/commit/cd17687502f2545eb6f76340cb82bcc01a31a4c4))
- *(dref)* Add tester bcc recipients list as env var to Final Report Alerts - ([789a85a](https://github.com/IFRCGo/go-api/commit/789a85ae37ea3cd9c556d85c6ae39e94a1cb075c))
- *(event)* Hide_field_report_map for critical sensitive countries - ([f491cf8](https://github.com/IFRCGo/go-api/commit/f491cf8b9e07671713d0954e88cefd85602669f0))

#### 🐛 Bug Fixes

- *(api)* Restore country key figure serializer - ([f8673e1](https://github.com/IFRCGo/go-api/commit/f8673e1020477c2cd6c3fd66275cba7e274d24fc))
- *(es)* Skip merged events when indexing in index_and_notify - ([0fc9026](https://github.com/IFRCGo/go-api/commit/0fc9026167668cde6157ea61e2d32cf884876bf8))
- *(es)* Use index op to avoid create/update conflicts - ([0936980](https://github.com/IFRCGo/go-api/commit/0936980d7b108c6961ab6624a7c0d248cc01a898))
- *(notify)* Handle surge alerts without start/end dates - ([187471c](https://github.com/IFRCGo/go-api/commit/187471c51f7fac434734a310df2db73fb0176e11))
- *(sentry)* Raise sync_molnix max runtime to 90 min - ([820545b](https://github.com/IFRCGo/go-api/commit/820545bc34ce8de354bb0aacd17970e149dc7ad0))

#### 🚜 Refactor

- *(es)* Drop unused is_create param - ([6f8433a](https://github.com/IFRCGo/go-api/commit/6f8433a11749d2159b233eeed1f5ae4c967fdde3))
- *(notify)* Reuse surge alert name and log indexed event counts - ([023e36a](https://github.com/IFRCGo/go-api/commit/023e36a0b297d4849072fa6e310b5c55aec27d3a))

#### 📚 Documentation

- Update readme and release process - ([28e16d9](https://github.com/IFRCGo/go-api/commit/28e16d9df0a268d15f049d2e7a818f3c2d74b38a))

#### ⚙️ Miscellaneous Tasks

- *(ci)* Bump banjo-action to v0.6.0 and fugit to v0.3.3 ([#2916](https://github.com/IFRCGo/go-api/issues/2916)) - ([d35de25](https://github.com/IFRCGo/go-api/commit/d35de25e48637e463a57b44be7d2da4a856d3f63))
- *(schema)* Update schema for country key figure - ([6198452](https://github.com/IFRCGo/go-api/commit/6198452aeda0066a00bb3adc4903d6e1fc96a29c))

### 🍻 Pull Requests (5)
- (#2912) [Fix: sync_molnix timeout, ES index errors, country key figure endpoint](https://github.com/IFRCGo/go-api/pull/2912)
- (#2914) [Feature/dref final rept alerts fix](https://github.com/IFRCGo/go-api/pull/2914)
- (#2915) [Docs: update the readme files](https://github.com/IFRCGo/go-api/pull/2915)
- (#2916) [Chore(ci): bump banjo-action to v0.6.0 and fugit to v0.3.3](https://github.com/IFRCGo/go-api/pull/2916)
- (#2917) [Feat(event): hide_field_report_map for sensitive countries](https://github.com/IFRCGo/go-api/pull/2917)


## [v2.0.2](https://github.com/IFRCGo/go-api/compare/v2.0.1..v2.0.2) - 2026-12-01
### Changes:

#### 🚀  Features

- *(dref)* Hide expenditure related fields from final report - ([0983a15](https://github.com/IFRCGo/go-api/commit/0983a15d2a84c3dc3ff94a06f8d3ed228a4db26a))

#### 🐛 Bug Fixes

- *(dref)* Alert recipients should see each other, no bcc - ([6bee7ef](https://github.com/IFRCGo/go-api/commit/6bee7ef81902eb66b1f758783124c2c4e5aab671))
- *(dref)* Only reject past hazard date when it changes - ([9e4ca25](https://github.com/IFRCGo/go-api/commit/9e4ca25a7ae46229662f36731918c6fa4471aac6))
- *(dref)* Validate negative numbers, emails and required fields - ([c0b8b3d](https://github.com/IFRCGo/go-api/commit/c0b8b3de02c5025a0fd09a7b2b94eaeb2a5b09ec))

#### ⚙️ Miscellaneous Tasks

- *(dref)* Update error message for sub-total-budget proposed actions - ([70f8e36](https://github.com/IFRCGo/go-api/commit/70f8e3627a70ecc7538a3f3af8f53e1e1ccf0902))
- *(fugit)* Restore submodule to v0.3.1 - ([ac3dd9c](https://github.com/IFRCGo/go-api/commit/ac3dd9c7c99ec1c220c6a45df386f9d50063c073))

### 🍻 Pull Requests (2)
- (#2835) [Feature/remove expenditure final report](https://github.com/IFRCGo/go-api/pull/2835)
- (#2910) [Fix: dref final report alerts changes](https://github.com/IFRCGo/go-api/pull/2910)


## [v2.0.1](https://github.com/IFRCGo/go-api/compare/v2.0.0..v2.0.1) - 2026-11-30
### Changes:

#### Dref

- Only use APPROVED status Dref-s for Final Report alerting - ([01d9638](https://github.com/IFRCGo/go-api/commit/01d963883c1bc3f03982940eaca4fb20dcd0d615))

### 🍻 Pull Requests (1)
- (#2909) [Dref: skip DRAFT/FAILED statuses Dref-s for Final Report alerting](https://github.com/IFRCGo/go-api/pull/2909)


## [v2.0.0](https://github.com/IFRCGo/go-api/compare/1.1.509..v2.0.0) - 2026-11-30
### Changes:

#### 🚀  Features

- *(api)* Include external source fields in auto generated event from field report - ([b955674](https://github.com/IFRCGo/go-api/commit/b955674edf129ec650716e73608f1c27a3fdb660))
- *(per-dashboard)* Trim the dashboard data and describe it in the schema - ([2eaf2f0](https://github.com/IFRCGo/go-api/commit/2eaf2f0d6ededef6a7e92385c112bda79ec68f67))
- *(sentry)* Auto-create cron monitors from cronjob commands - ([59327c0](https://github.com/IFRCGo/go-api/commit/59327c0d14b488526b92c9f96bceefa772730c06))
- *(sentry)* Add sentry_cron_monitor helper with monitor config - ([e47623b](https://github.com/IFRCGo/go-api/commit/e47623b78a66191a6d5f6a3bb5835826c319ab45))

#### 🐛 Bug Fixes

- *(api)* Avoid long-running transaction in sync_molnix - ([c8e9061](https://github.com/IFRCGo/go-api/commit/c8e9061a0a8de64c123c6354b5780e54b582f8e2))
- *(databank)* Monitor ingest_acaps handle instead of load_country - ([674e1e3](https://github.com/IFRCGo/go-api/commit/674e1e3e0ae7b7271e5c22115141ec17a08a28ff))
- *(dref)* Sync nested item language on update - ([57d21c6](https://github.com/IFRCGo/go-api/commit/57d21c6fa7e2780582f29105d998ab07269da25e))
- *(notifications)* Handle surge alerts without an event - ([e34d785](https://github.com/IFRCGo/go-api/commit/e34d78504276fa4e301e2389f55222dc9c375968))
- *(per-dashboard)* Cache the dashboard data on the live API - ([0f1343e](https://github.com/IFRCGo/go-api/commit/0f1343e3cb8e1dfb094cc3513e14eedb7d38731e))
- *(reversion)* Filter global log lookup by db to use index - ([3952316](https://github.com/IFRCGo/go-api/commit/39523167f5920baf304789c32eaa10573ceecc6c))

#### 🚜 Refactor

- *(sentry)* Define cron monitor config in SentryMonitor - ([7f19fb6](https://github.com/IFRCGo/go-api/commit/7f19fb6337fa6061a2a2aa3e9c7e49302e8f3920))

#### 📚 Documentation

- *(sentry)* Cron monitors are auto-created on check-in - ([7924524](https://github.com/IFRCGo/go-api/commit/7924524304aed3c2bffae1a8d951e0d405d2744b))
- Document release, hotfix and rollback process - ([cc40b31](https://github.com/IFRCGo/go-api/commit/cc40b3149ddf7761039c40382f9d7ebbd1f1c0ec))

#### 🧪 Testing

- *(sentry)* Cover monitor config and assert every cronjob is monitored - ([487e4d7](https://github.com/IFRCGo/go-api/commit/487e4d782ba1a60e9e9342dfaa63a3c2cd0100ed))

#### ⚙️ Miscellaneous Tasks

- *(changelog)* Move hand-written changelog to CHANGELOG-legacy.md - ([84d51fa](https://github.com/IFRCGo/go-api/commit/84d51fa56b9e4c78be551dcc5293be07489b1463))
- *(ci)* Drop master and temporary banjo-stack publish triggers - ([bda4f91](https://github.com/IFRCGo/go-api/commit/bda4f91cb858840afe0be987358374774d68e8c0))
- *(dref)* Update DREF budget template to 2027.01.2 version - ([df2d47b](https://github.com/IFRCGo/go-api/commit/df2d47b025942653258d163512b934a8493bd381))
- *(eap)* Update EAP budget template to 2027.01.2 version - ([df263c4](https://github.com/IFRCGo/go-api/commit/df263c435a964d75eaa5fe371536e4e26ae5d2aa))
- *(fugit)* Bump to v0.3.1 for release tag listing fix - ([359105c](https://github.com/IFRCGo/go-api/commit/359105cb8a98c1b3af280b4e7dfd278ef641a8dd))
- *(release)* Start generated changelog after legacy and link it in footer - ([a8e18c4](https://github.com/IFRCGo/go-api/commit/a8e18c4c3c82e028f9b8bf5e05b755fe3fb10a22))

### 🍻 Pull Requests (17)
- (#2760) [Add external source fields in event ](https://github.com/IFRCGo/go-api/pull/2760)
- (#2893) [Add PotentialFunding ingestion and exposure on Appeal/AppealHistory](https://github.com/IFRCGo/go-api/pull/2893)
- (#2894) [Feat(per-dashboard): trim the dashboard data and describe it in the schema](https://github.com/IFRCGo/go-api/pull/2894)
- (#2895) [Chore(deps): bump soupsieve from 2.9.2 to 4.0](https://github.com/IFRCGo/go-api/pull/2895)
- (#2896) [Chore(deps): bump dnspython from 2.9.0 to 2.9.2](https://github.com/IFRCGo/go-api/pull/2896)
- (#2897) [Chore(release): set up versioned releases and generated changelog](https://github.com/IFRCGo/go-api/pull/2897)
- (#2898) [Chore: update DREF and EAP budget templates to 2027.01.2](https://github.com/IFRCGo/go-api/pull/2898)
- (#2899) [Chore(deps): bump svglib from 2.2.0 to 2.3.1](https://github.com/IFRCGo/go-api/pull/2899)
- (#2900) [Fix(api): avoid long-running transaction in sync_molnix](https://github.com/IFRCGo/go-api/pull/2900)
- (#2901) [  feat(sentry): auto-create cron monitors on check-in](https://github.com/IFRCGo/go-api/pull/2901)
- (#2902) [Fix DREF Final Report Alert due dates based on Status](https://github.com/IFRCGo/go-api/pull/2902)
- (#2903) [Add appeal_code exception list to DREF Final Report Alert](https://github.com/IFRCGo/go-api/pull/2903)
- (#2904) [Fix(reversion): filter global log lookup by db to use index](https://github.com/IFRCGo/go-api/pull/2904)
- (#2905) [Fix(dref): sync nested item language on update](https://github.com/IFRCGo/go-api/pull/2905)
- (#2906) [DREF Alert except Loan, and 12 months cutoff](https://github.com/IFRCGo/go-api/pull/2906)
- (#2907) [DREF Final Report Alerts: notification template changes](https://github.com/IFRCGo/go-api/pull/2907)
- (#2908) [Schedule dref_final_report_alert to later](https://github.com/IFRCGo/go-api/pull/2908)



## Older releases

For changes before the git-cliff generated changelog (releases up to `1.1.509` and its "Unreleased" section), see [CHANGELOG-legacy.md](./CHANGELOG-legacy.md).
