# Changelog

All notable changes to StateTwin are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1./); versions are
the release tags. Every release's notes also carry the packs' model
cards, evidence levels and known weaknesses, assembled live from the
pack code by `statetwin.evaluation.release` (REQ-REL-02).

Everything released so far is evidence level E1: validated in
simulation only, never real-world accuracy.

## [1.0.0] - 2026-12-22

### Added

- The release 1.0 candidate: every pack has owner-approved targets and a
  model card, the motor and chiller plants and packs are merged, the
  UptimeTwin adapter runs over the read-only service, and the requirement
  list shows no missing item except those waiting for real data
  (REQ-REL-02). The G4 evidence package (docs/g4/) states that evidence
  and ships inside these release notes, beside the G1 package.

### Fixed

- The holdout feed now injects the I02-3 declared sensor noise, so
  `interval_90_coverage` measures real interval calibration against
  noisy observations (the G3 scoring run superseding the earlier
  demonstration runs).

## [Unreleased]

### Added

- I06-8: versioned Python package and container image built by CI from a
  tagged commit (REQ-REL-01), with release notes that carry the changelog
  section, model cards, evidence levels and known weaknesses (REQ-REL-02).

## [0.0.1] - 2026-12-01

### Added

- Contracts, sandbox, engine, margin and evaluation stack (I01–I05).
- Read-only REST service for the spec 5.6 endpoints (I06-1).
- Park platform connector with a mock platform (I06-4).
