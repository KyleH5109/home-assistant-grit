# Home Assistant monitoring and discovery

Baseline v0.3.8. Each numbered row is a work item and its acceptance check.
The Hub owns configuration and actions. Reuse the authenticated client, direct
MQTT subscription, coordinator and entity IDs. No additional broker is needed.

| Work | Decision | Acceptance check or reason |
|---|---|---|
| 1. Local discovery and identity | Include | Offer the advertised Hub, keep manual setup, recognize the same Hub at another address and never move credentials on an announcement. |
| 2. Tool monitoring | Include | Report running state, threshold, battery and amperage. Seed unknown wired tool state once from detail because the list omits it. Sample periodically only while running. Discard late readings after stop. |
| 3. Update notifications | Include | Read Hub availability and counts by family independently of control traffic. Failed requests leave status unknown. |
| 4. Peripheral inventory | Include | Add and retire devices from validated inventories. Preserve offline devices and ignore failed or malformed lists. |
| 5. Individual Trigger locks | Include | Preserve read-only indicators and group behavior. Confirm a command only from the intended Trigger on the same connection. |
| 6. Air and settings | Include | Expose automatic mode, current and configuration diagnostics. Keep six particle counts and two Dylos readings disabled by default. |
| 7. Zero idle traffic and discovery from arbitrary MQTT IDs | Defer | Keep periodic reconciliation for silent devices and missed events. Reuse it for additions and active measurements. |
| Daily runtime and estimated energy | Include | Read recorded intervals through the Hub tool report. Display live interval VAh and duration when supplied. |
| Session peak and Energy Dashboard | Defer | Peak interval VAh undercounts a run. The Hub estimate lacks measured power factor. |
| Generic firmware installation and per-device release details | Defer | A count is sufficient for notifications. Reliable compatible version metadata is uneven. Preserve the existing Presence card. |
| Infer identity from peripheral records after Hub API failure | Defer | Keep authenticated setup and existing recovery for transient failures. |
| Alternative gate inference and group confirmation | Retain existing | Keep calibrated covers and device-originated confirmation under ADR 0001. |
| Additional firmware telemetry, session IDs and snapshots | Defer | Separate Hub and device work. |

v0.4.0 includes rows 1 through 6 and daily reporting on top of v0.3.10.
The network-free suite passed 530 tests. Home Assistant 2026.11.1 and
2026.12.2 each passed seven smoke tests with simulated equipment. Physical
equipment and customer installations were not tested.
