# IOAM Extended DEX + Alternate-Marking Device Behavior Simulation

A simulation of network device (router/switch) behavior implementing
**draft-he-bpm-ioam-dex-extensions-incorporating-am-00** (IOAM Direct Exporting (DEX)
Option Extensions for Incorporating the Alternate-Marking Method).

Pure Python standard library, no third-party dependencies (Python 3.10+).

## Background

The draft extends the IOAM DEX Option-Type of RFC 9326 by integrating the
Alternate-Marking method (RFC 9341/9343) into IOAM's postcard mode: the encapsulating
node alternately marks user packets in batches using the L bit and selects packets
within each batch with the D bit for delay measurement. Every node directly exports
(DEX) batch counters and timestamps to a collector, which correlates them to compute
per-segment packet loss and delay — compensating for the limitation of passport mode,
where telemetry data is lost together with a dropped packet.

## Draft Section → Code Mapping

| Draft section | Content | Implementation |
|---|---|---|
| §5 Figure 1 | Extended DEX Option-Type wire format (Namespace-ID/Flags/Extension-Flags/Trace-Type/D/L/Reserved/optional fields) | `sim/option.py` |
| §5 | Unknown Extension-Flag set to 1: the corresponding 4-octet field MUST be ignored; Reserved bits ignored on receipt | `option.py::decode`, tests in `tests/test_option.py` |
| §5/§11.2 | Extension-Flags: bit0=Flow ID, bit1=SN, bit4=MPN (TBA); bits 2/3 already allocated by RFC 9630 | `sim/constants.py` |
| §11.1 | New IOAM Option-Type code point (TBA, suggested value 5) | `constants.py::IOAM_TYPE_EXT_DEX = 5` |
| §4/§6 | Three operation modes: trace-only / performance-only / hybrid. Perf-only and hybrid MUST encapsulate all packets; trace-only encapsulates a sampled subset only | `nodes.py::EncapsulatingNode.mode` |
| §6.1 | L bit alternates after a fixed number of packets or a fixed timer; nodes export Flow ID + MPN + counter per batch | `nodes.py::MarkingConfig` (policy=packets/timer), `BatchCountRecord` |
| §6.1 | Hop-by-hop mode: every node exports counters; end-to-end mode: only encapsulating/decapsulating nodes export | `TransitNode.export_loss` |
| §6.2 | Single-marking delay: an L-bit change starts a new batch; nodes store the timestamp of the batch's first packet | `BatchFirstTsRecord` |
| §6.2 | Double-marking: multiple packets per batch selected with the D bit; export Flow ID + MPN + SN + timestamp | `TimestampRecord`, `double_mark_every` |
| §6 | Trace data requested only for a subset of packets (IOAM-Trace-Type bits set) | `TraceConfig.sample_rate`, `TraceDataRecord` |
| §7 | Flow ID allocation: centralized controller assignment / distributed NodeID(20 bits)+FlowMonID(12 bits) | `EncapsulatingNode._get_flow_state` |
| §9 | Transit nodes that do not support the option simply ignore it and forward | `TransitNode.supports_ext_dex` |
| RFC 9486 | IPv6 encapsulation: IOAM option in HbH/DOH header (Option-Type 0x31/0x11) | `sim/ipv6.py` |

## Directory Structure

```
run_demo.py            # Demo entry point: wire format + three measurement scenarios (with ground-truth assertions)
sim/
  constants.py         # Code points and bit masks (draft §5/§11)
  option.py            # Extended DEX Option encode/decode + field annotation (draft Figure 1)
  ipv6.py              # IPv6 extension header encapsulation/parsing (RFC 9486)
  export.py            # DEX export records (postcards), binary encode/decode
  nodes.py             # Encapsulating/transit/decapsulating node behavior (draft §4/§6/§7/§9)
  collector.py         # Collector: per-segment loss, per-hop delay, RFC 3550 jitter
  csv_export.py        # Collector data exported as CSV (utf-8-sig, opens directly in Excel)
  engine.py            # Simulation engine: traffic generation, link delay/loss, ground-truth recording
tests/test_option.py   # Unit tests (codec round-trips, unknown flags, IPv6 encapsulation, CSV export)
```

## Running

```bash
python run_demo.py                        # Demo (with assertions)
python -m unittest discover -s tests -v   # Unit tests
```

On Windows, if the console shows garbled Chinese output: `set PYTHONIOENCODING=utf-8` and rerun.

The demo topology is `CE1(encapsulating) -> T1 -> T2 -> CE2(decapsulating)`, with all
export records sent to the collector:

1. **Wire format**: field-by-field annotation of an option body with L=1 and Flow ID/
   SN/MPN present, full IPv6 packet (HbH-carried) encapsulation/decapsulation
   round-trip, and compatibility handling of an unknown flag (bit 2).
2. **Scenario 1 (loss)**: perf_only mode with packet-count batching (100 packets per
   batch); T1/T2 inject 0.2%/0.5% drops; measured per-batch per-segment loss compared
   against engine ground truth; end-to-end mode also demonstrated (only edge nodes
   export counters).
3. **Scenario 2 (delay)**: double marking (D=1 every 10 packets within a batch) with
   timer-based batching (1 s); per-segment single-hop delay mean/jitter compared
   against ground truth (RFC 3550 jitter formula).
4. **Scenario 3 (hybrid)**: alternate-marking loss + single-marking first-packet
   delay per batch + 1% sampled trace postcards (trace data for the same SN exported
   by all 4 nodes, correlated via Flow ID + SN).

## CSV Export

After each run, the collector's export records and computed results are written as CSV
files under `out/`, one directory per scenario (utf-8-sig encoding, opens directly in
Excel):

| File | Content |
|---|---|
| `records.csv` | All raw export records (postcards): batch counters / double-marking timestamps / batch first-packet timestamps / trace data |
| `loss.csv` | Per batch (Flow ID + MPN + color): per-node counters, per-segment loss between adjacent nodes, total loss |
| `delay_per_packet.csv` | Double marking, per packet: per-node timestamps + per-segment single-hop delay (us) |
| `delay_stats.csv` | Double marking, per segment: sample count, mean, RFC 3550 jitter, min/max |
| `single_mark_delay.csv` | Single marking, per batch: first-packet delay between adjacent nodes (us) |
| `trace_data.csv` | Trace postcards: ingress/egress interface, queue depth, transit delay and timestamp per node for the same SN |

The exporter can also be invoked directly from any script:
`sim.csv_export.export_all(collector, out_dir, exporter_order=[...], node_order=[...], node_names={...})`.

## Simplifications (Differences from Real Devices)

- The IOAM Option-Type code point uses the draft's requested TBA value 5; the MPN
  Extension-Flag uses bit 4 (TBA).
- The DEX export packet format is explicitly out of scope in RFC 9326; a custom
  compact binary record format is used here (`sim/export.py`), with fields consistent
  with draft §6.1/§6.2.
- The simulation clock is virtual time; link delays are sampled from a Gaussian
  distribution; drops occur at node ingress (not counted, not exported).
- IOAM-Trace-Type implements only a subset of RFC 9197 bits (0/1/3/5), plus undefined
  bit 10 used to demonstrate a node transit-delay field.
- Each hop reads the option object directly instead of re-parsing the byte stream;
  RFC 9326 export rate limiting and sampling algorithm details are not simulated.
