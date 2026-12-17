# 0001: Obvious builds, Claude reviews, the owner decides

2026-12-17, accepted

**Question:** Who builds StateTwin, and who checks it?

**Options considered**
1. One agent system builds and reviews.
2. Obvious builds and a separate system, Claude, reviews.
3. People review every change.

**Decision:** Option 2. The owner approves protected files, gates and releases.

**Reason:** Separate systems are less likely to share a blind spot. People reviewing every change would set the pace for the whole factory.

**What changes:** `docs/TEAM_DESIGN.md`, `.github/workflows/`, `.github/CODEOWNERS`.
