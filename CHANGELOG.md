# Changelog

All notable changes to this project are documented here (Keep a Changelog, SemVer).

## [Unreleased]
### Added
- Mobile web app (PWA): camera-first home screen, chat with answer buttons and detail-photo requests,
  herbarium browser; FastAPI backend with a server-side Claude agent (Messages API, in-process tools,
  `ask_user` pause/resume), password login, GitHub sync of the herbarium, Fly.io deployment.
- Interactive determination sessions (dichotomous-key style follow-up questions) with a field trait
  catalogue, sourced differential sheets per candidate and persisted sessions; `interactive_key` prompt.
### Fixed
- GBIF facets are parsed by field name.

## [0.1.0] – 2026-11-28
### Added
- MCP server (official Python SDK 2.x, stdio and streamable-HTTP) with 29 tools, 7 resources and 7 prompts.
- Image identification via Plant.id v3 and Pl@ntNet v2, run concurrently, plus ranking of Claude's own visual
  assessment and results from other apps (e.g. Flora Incognita) as clearly labelled, non-averaged evidence.
- Evidence-ranking engine: provider-specific calibration, support-weighted agreement, GBIF geographic
  plausibility, taxonomic and image-quality modifiers, verdict rules (`confident` needs ≥2 independent engines).
- Taxonomic normalisation against GBIF with cross-checks against World Flora Online and POWO/WCVP.
- Species profiles with per-field provenance: names, synonyms, classification, native/introduced range,
  occurrences, phenology (iNaturalist annotations), habitat/ecology, conservation (IUCN via GBIF, regional via
  iNaturalist), morphology, uses, history, etymology, toxicity (Wikipedia, CC BY-SA).
- Lookalike detection (iNaturalist confusion data + congeners ranked by local records), local flora search,
  literature search (OpenAlex, Crossref, BHL), Darwin Core field observations, Markdown reports.
- Personal herbarium: inbox, species pages with photos/fun facts/stories/finds/Q&A, index, stats and milestones.
- SQLite JSON cache, retries with backoff, per-host timeouts and concurrency, request de-duplication,
  structured JSON logging, SSRF protection, Docker, CI and an offline test suite.
