# Backlog

| Initiative | Status | Depends on | Target | Waiting for |
|---|---|---|---|---|
| [I01 Contracts and foundation](initiatives/I01-contracts.md) | **Ready** | — | 2027-01-15 | Setup checklist |
| [I02 Sandbox core](initiatives/I02-sandbox-core.md) | **Ready** | I01 | 2027-01-31 | |
| [I03 Battery pack](initiatives/I03-battery-pack.md) | **Ready** | I01, I02 | 2027-02-14 | |
| [I04 Engine, margin, evaluation](initiatives/I04-engine-and-evaluation.md) | **Ready** | I01, I02, I03 | 2027-02-28 | |
| [I05 ThermoPulse Dynamic](initiatives/I05-thermopulse-dynamic.md) | **In progress** | I01, I02, I04 | 2027-03-31 | I05-6 and I05-7 after the reference system (I05-4) |
| [I06 Service and park platform](initiatives/I06-service-and-park-platform.md) | **Ready** (I06-6, I06-7 blocked) | I04 | 2027-06-30 | D-03 for real data |
| [I07 PowerHubX](initiatives/I07-powerhubx.md) | **Ready** after G1 | G1, I06 | 2027-10-31 | D-05 power module targets |
| [I08 UptimeTwin](initiatives/I08-uptimetwin.md) | **Ready** after I07 | I07 | From 2027-11 | D-05 motor and chiller targets |

Statuses: Ready, In progress, Done, Blocked. Obvious works only on "Ready" items whose dependencies are done.

Approved items from update requests are added to the matching initiative file.

Requirements not assigned to a task: REQ-ARC-01 and 02 are already tested in this starter; REQ-CON-07 is an approval rule enforced by `CODEOWNERS`; REQ-SBX-11 (FMU export) waits for the test bench project.
