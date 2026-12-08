# Simulation Results — IOAM Extended DEX + Alternate-Marking Device Behavior

**Topology:** `CE1 (encapsulating) → T1 (transit) → T2 (transit) → CE2 (decapsulating)`,
all export records sent directly to the collector (postcard/DEX mode). Ground truth is
recorded per-packet by the simulation engine and compared against every measured value.

## 1. Wire Format — Extended DEX Option-Type (draft Figure 1 + RFC 9486)

Example option body (20 bytes, L=1):

| Offset | Field | Value |
|---|---|---|
| 0x00–0x01 | Namespace-ID | `0x0001` |
| 0x02 | Flags | `0x00` |
| 0x03 | Extension-Flags | `0xc8` (Flow ID + SN + MPN set) |
| 0x04–0x06 | IOAM-Trace-Type | `0x000000` |
| 0x07 | D=0, L=1, Reserved | `0x40` |
| 0x08–0x0b | Flow ID | `12 34 56 78` |
| 0x0c–0x0f | Sequence Number | `00 00 00 05` |
| 0x10–0x13 | Measurement Period Number | `00 00 00 03` |

Raw bytes: `00 01 00 c8 00 00 00 40 12 34 56 78 00 00 00 05 00 00 00 03`

- Full IPv6 packet (101 bytes, IOAM option carried in the Hop-by-Hop header, IOAM
  Type = 5): encapsulation/decapsulation round-trip OK (payload and option identical).
- Compatibility: an unknown Extension-Flag (bit 2, allocated by RFC 9630) carrying bytes
  `aa bb cc dd` is correctly skipped on parse; SN/MPN remain unaffected.
- Sample batch-count export record: `01 00 00 00 02 12 34 56 78 00 00 00 03 01 00 00 00 62`.

## 2. Export (Postcard) Record Formats

| Type | Record | Size | Field layout (network byte order) |
|---|---|---|---|
| 1 | Batch Count | 18 B | type(1) · node_id(4) · flow_id(4) · MPN(4) · color L(1) · count(4) |
| 2 | Timestamp | 25 B | type(1) · node_id(4) · flow_id(4) · MPN(4) · SN(4) · ts_us(8, float64) |
| 3 | Batch First-Pkt TS | 22 B | type(1) · node_id(4) · flow_id(4) · MPN(4) · color(1) · ts_us(8, float64) |
| 4 | Trace Data | 33 B | type(1) · node_id(4) · flow_id(4) · SN(4) · ts_us(8) · ingress_if(2) · egress_if(2) · queue_depth(4) · transit_delay_us(4, float32) |

## 3. Scenario 1 — Packet Loss (perf_only mode, packet-count batching)

Block size 100 packets, rate 100 pkt/s, 1000 packets total; drop rates T1 = 0.2%,
T2 = 0.5%.

| MPN | Color L | CE1 count | T1 count | T2 count | CE2 count | Loss CE1→T1 | Loss T1→T2 | Loss T2→CE2 | Total | vs GT |
|---|---|---|---|---|---|---|---|---|---|---|
| 0–4 | 0/1 | 100 | 100 | 100 | 100 | 0 | 0 | 0 | 0 | OK |
| 5 | 1 | 100 | 99 | 97 | 97 | **1** | **2** | 0 | **3** | OK |
| 6 | 0 | 100 | 100 | 100 | 100 | 0 | 0 | 0 | 0 | OK |
| 7 | 1 | 100 | 99 | 99 | 99 | **1** | 0 | 0 | **1** | OK |
| 8 | 0 | 100 | 100 | 99 | 99 | 0 | **1** | 0 | **1** | OK |
| 9 | 1 | 100 | 100 | 100 | 100 | 0 | 0 | 0 | 0 | OK |

- Per-batch, per-segment measured loss == ground truth in every batch
  (**hop-by-hop mode**: every node exports counters).
- **End-to-end mode** (only CE1/CE2 export counters): total loss 5 packets ==
  ground truth 5.

## 4. Scenario 2 — Delay (double marking, timer-based batching)

Batch period 1 s (timer policy); D=1 on every 10th packet within each batch; link
delays: CE1→T1 500±50 µs, T1→T2 300±30 µs, T2→CE2 200±20 µs; drop rate 0.05%.

| Segment | Samples | Measured mean | GT mean | Measured jitter | GT jitter | Max error |
|---|---|---|---|---|---|---|
| 1→2 | 100 | 508.15 µs | 508.15 µs | 57.31 µs | 57.31 µs | 5.68e-14 |
| 2→3 | 100 | 293.84 µs | 293.84 µs | 41.02 µs | 41.02 µs | 5.68e-14 |
| 3→4 | 100 | 197.23 µs | 197.23 µs | 20.19 µs | 20.19 µs | 1.14e-13 |

- Jitter computed with the RFC 3550 formula; measured == ground truth for all segments.
- Example D-marked packet (Flow ID `0x000a0001`, MPN 0, SN 0) timestamps:
  CE1 = 0.00 µs, T1 = 472.49 µs, T2 = 783.86 µs, CE2 = 984.81 µs.

## 5. Scenario 3 — Hybrid (alternate-marking loss + single-marking delay + 1% sampled trace)

Single-marking first-packet delay per batch (all match ground truth):

| MPN | First-pkt delay CE1→T1 | First-pkt delay T1→T2 | First-pkt delay T2→CE2 |
|---|---|---|---|
| 0 | 438.80 µs | 311.33 µs | 173.42 µs |
| 1 | 513.50 µs | 371.73 µs | 186.05 µs |
| 2 | 504.21 µs | 249.99 µs | 220.69 µs |
| 3 | 478.36 µs | 264.61 µs | 204.32 µs |
| 4 | 423.58 µs | 301.84 µs | 226.00 µs |

Trace postcard for the same SN (=26) exported by all four nodes, correlated via
Flow ID + SN:

| Node | Ingress if | Egress if | Queue depth | Transit delay | Timestamp |
|---|---|---|---|---|---|
| CE1 (encapsulating) | 0 | 100 | 0 | 50.0 µs | 0.26 µs |
| T1 (transit) | 101 | 102 | 8 | 30.0 µs | 532.96 µs |
| T2 (transit) | 201 | 202 | 3 | 25.0 µs | 842.00 µs |
| CE2 (decapsulating) | 301 | 0 | 0 | 20.0 µs | 1029.79 µs |

**Overall: all assertions passed** (10 unit tests + demo ground-truth comparisons).
