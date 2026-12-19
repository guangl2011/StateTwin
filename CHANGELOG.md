# Changelog

All notable changes to StateTwin are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1./); versions are
the release tags. Every release's notes also carry the packs' model
cards, evidence levels and known weaknesses, assembled live from the
pack code by `statetwin.evaluation.release` (REQ-REL-02).

Everything released so far is evidence level E1: validated in
simulation only, never real-world accuracy.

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
