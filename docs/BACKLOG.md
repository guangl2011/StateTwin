# Backlog

| Initiative | Status | Depends on | Target | Waiting for |
|---|---|---|---|---|
| [I01 Contracts and foundation](initiatives/I01-contracts.md) | **Ready** | — | 2027-01-15 | Setup checklist |
| [I02 Sandbox core](initiatives/I02-sandbox-core.md) | **Ready** | I01 | 2027-01-31 | |
| [I03 Battery pack](initiatives/I03-battery-pack.md) | **Ready** | I01, I02 | 2027-02-14 | |
| [I04 Engine, margin, evaluation](initiatives/I04-engine-and-evaluation.md) | **Ready** | I01, I02, I03 | 2027-02-28 | |
| [I05 ThermoPulse Dynamic](initiatives/I05-thermopulse-dynamic.md) | **Blocked** | I04 | 2027-03-31 | Decision D-01 |
| I06 Service and park platform | Not specified | G1 | 2027-06-30 | Decision D-03 |
| I07 PowerHubX packs | Not specified | G2 | 2027-10-31 | |
| I08 UptimeTwin | Not specified | G3 | From 2027-11 | |

Statuses: Ready, In progress, Done, Blocked, Not specified. Obvious works only on "Ready" items whose dependencies are done.

Approved items from weekly update requests are added to the matching initiative file.

Requirements not assigned to I01–I05: REQ-ARC-01 and 02 are already tested in this starter; REQ-CON-07 is an approval rule enforced by `CODEOWNERS`; REQ-SRC-02, REQ-SRC-03, REQ-SVC-01 and REQ-SVC-02 belong to I06; REQ-SBX-11 comes after gate G1.
