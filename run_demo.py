"""演示：网络设备对 draft-he-bpm-ioam-dex-extensions-incorporating-am-00 的实现模拟。

三个场景 + 线格式展示，实测结果与仿真真值逐项对比断言。
用法: python run_demo.py
"""

import random
import struct
from pathlib import Path

from sim import (
    BatchCountRecord, Collector, DecapsulatingNode, EncapsulatingNode, Engine,
    ExtendedDexOption, LinkConfig, MarkingConfig, TransitNode, TraceConfig,
    annotate, build_ipv6_packet, consecutive_pairs, delay_stats, export_all,
    pack_record, parse_ipv6_packet,
)
from sim.constants import (
    TRACE_BIT_EGRESS_IF, TRACE_BIT_INGRESS_IF, TRACE_BIT_NODE_ID,
    TRACE_BIT_QUEUE_DEPTH, TRACE_BIT_TRANSIT_DELAY,
)

FLOW = ("2001:db8:1::42", "2001:db8:2::42", 12345, 443, 6)
NODE_NAMES = {1: "CE1(封装)", 2: "T1(转发)", 3: "T2(转发)", 4: "CE2(解封装)"}
ORDER = [1, 2, 3, 4]
OUT_DIR = Path(__file__).parent / "out"


def banner(title):
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def fmt_table(headers, rows):
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) for i, h in enumerate(headers)]
    def line(cells):
        return " | ".join(str(c).ljust(w) for c, w in zip(cells, widths))
    sep = "-+-".join("-" * w for w in widths)
    return "\n".join([line(headers), sep] + [line(r) for r in rows])


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}")
    return cond


def verify_loss(measured, gt, exporter_order):
    """实测分段丢包 vs 真值（各节点实际处理的包数之差）。"""
    ok = True
    for (fid, mpn), segs in sorted(measured.items()):
        for a, b in consecutive_pairs(exporter_order):
            expected = gt.arrival_count(a, fid, mpn) - gt.arrival_count(b, fid, mpn)
            if segs[(a, b)] != expected:
                ok = False
    return ok


def demo_wire_format():
    banner("线格式：Extended DEX Option-Type 封装（draft 图 1 + RFC9486 IPv6 承载）")
    opt = ExtendedDexOption(namespace_id=0x0001, trace_type=0x000000, d=False, l=True,
                            flow_id=0x12345678, sn=5, mpn=3)
    body = opt.encode()
    print(f"选项体（{len(body)} 字节，L=1 表示该批颜色为 1）：")
    for line in annotate(body):
        print("  " + line)
    print("  原始字节 :", body.hex(" "))

    payload = struct.pack("!HHIIHHHH", 12345, 443, 1000, 0, 0x5000, 8192, 0, 0) + b"ioam-demo"
    pkt = build_ipv6_packet("2001:db8:1::1", "2001:db8:2::1", payload, opt, in_hbh=True)
    info, parsed_payload, dex = parse_ipv6_packet(pkt)
    print(f"IPv6 整包 {len(pkt)} 字节：HbH 头承载，IOAM Type={5}（draft §11.1 申请码点，TBA）")
    print(f"  解封装回读：payload 一致={parsed_payload == payload}，选项一致={dex == opt}，"
          f"src={info['src']}")

    # 未知标志位兼容性（draft §5：未知 Extension-Flag 置 1 必须忽略对应字段）
    opt2 = ExtendedDexOption(namespace_id=0x0001, trace_type=0, flow_id=1, sn=2, mpn=3,
                             unknown_fields={0x20: b"\xaa\xbb\xcc\xdd"})
    dec2 = ExtendedDexOption.decode(opt2.encode())
    print("  未知标志位(bit2, RFC9630 已分配)携带字节:", dec2.unknown_fields[0x20].hex(" "),
          "-> 解析跳过且不影响 SN/MPN:", (dec2.sn, dec2.mpn))
    rec = BatchCountRecord(node_id=2, flow_id=0x12345678, mpn=3, color=1, count=98)
    print("  批次计数导出记录示例:", pack_record(rec).hex(" "))


def scenario1_loss():
    banner("场景 1：丢包测量 —— 仅性能测量模式（perf_only），按包数分块，逐跳/端到端")
    print("拓扑 CE1 -> T1 -> T2 -> CE2；块大小 100 包；速率 100 pkt/s；共 1000 包")
    print("丢包率：T1 = 0.2%，T2 = 0.5%（真值由引擎逐包记录）")

    col = Collector()
    encap = EncapsulatingNode(
        1, 0x0001, col, mode="perf_only",
        marking=MarkingConfig(policy="packets", block_size=100, single_mark_delay=False),
        flow_ids={FLOW: 0x000F1234}, rng=random.Random(7))
    t1 = TransitNode(2, col, drop_prob=0.002, single_mark_delay=False)
    t2 = TransitNode(3, col, drop_prob=0.005, single_mark_delay=False)
    ce2 = DecapsulatingNode(4, col, drop_prob=0.0, single_mark_delay=False)
    links = [LinkConfig(500, 50), LinkConfig(300, 30), LinkConfig(200, 20)]
    gt = Engine(random.Random(42)).run(encap, [t1, t2, ce2], links, FLOW, 1000, 100)

    measured = col.compute_loss(ORDER)
    counts = col.batch_counts()
    rows = []
    for (fid, mpn) in sorted(measured):
        node_counts = [counts.get((fid, mpn), {}).get(n, (None, 0))[1] for n in ORDER]
        seg_loss = [measured[(fid, mpn)][(a, b)] for a, b in consecutive_pairs(ORDER)]
        gt_loss = [gt.arrival_count(a, fid, mpn) - gt.arrival_count(b, fid, mpn)
                   for a, b in consecutive_pairs(ORDER)]
        rows.append([mpn, counts[(fid, mpn)][1][0], *node_counts, *seg_loss, sum(seg_loss),
                     "OK" if seg_loss == gt_loss else "MISMATCH"])
    print(fmt_table(
        ["批次MPN", "颜色L"] + [NODE_NAMES[n] + "计数" for n in ORDER]
        + [f"丢{a}->{b}" for a, b in consecutive_pairs(ORDER)] + ["总丢", "vs真值"], rows))
    ok = check(verify_loss(measured, gt, ORDER), "逐批逐段：实测丢包 == 真值（hop-by-hop 模式）")
    files = export_all(col, OUT_DIR / "scenario1_loss_hopbyhop",
                       exporter_order=ORDER, node_names=NODE_NAMES)
    print(f"  CSV 导出: {OUT_DIR / 'scenario1_loss_hopbyhop'}（{len(files)} 个文件）")

    # 端到端模式（draft §4）：仅封装/解封装节点导出计数
    col2 = Collector()
    encap2 = EncapsulatingNode(
        1, 0x0001, col2, mode="perf_only",
        marking=MarkingConfig(policy="packets", block_size=100, single_mark_delay=False),
        flow_ids={FLOW: 0x000F1234}, rng=random.Random(7))
    t1b = TransitNode(2, col2, drop_prob=0.002, export_loss=False, single_mark_delay=False)
    t2b = TransitNode(3, col2, drop_prob=0.005, export_loss=False, single_mark_delay=False)
    ce2b = DecapsulatingNode(4, col2, drop_prob=0.0, single_mark_delay=False)
    gt2 = Engine(random.Random(42)).run(encap2, [t1b, t2b, ce2b], links, FLOW, 1000, 100)
    measured2 = col2.compute_loss([1, 4])
    total_m = sum(segs[(1, 4)] for segs in measured2.values())
    mpns = sorted({k[2] for k in gt2.arrivals if k[0] == 1})
    total_gt = sum(gt2.arrival_count(1, 0x000F1234, mpn) - gt2.arrival_count(4, 0x000F1234, mpn)
                   for mpn in mpns)
    print(f"  端到端模式：仅 CE1/CE2 导出计数，总丢 {total_m} 包，真值 {total_gt} 包")
    ok &= check(total_m == total_gt, "端到端总丢包 == 真值（与逐跳总和一致）")
    files = export_all(col2, OUT_DIR / "scenario1_loss_e2e",
                       exporter_order=[1, 4], node_names=NODE_NAMES)
    print(f"  CSV 导出: {OUT_DIR / 'scenario1_loss_e2e'}（{len(files)} 个文件）")
    return ok


def scenario2_delay():
    banner("场景 2：时延测量 —— 双重标记（D 位选包），计时器分块，抖动计算")
    print("块周期 1s（timer 策略）；每批内每 10 包置 D=1；链路时延 T1 段 500±50us、"
          "T2 段 300±30us、CE2 段 200±20us；丢包率 0.05%")
    col = Collector()
    encap = EncapsulatingNode(
        1, 0x0001, col, mode="perf_only",
        marking=MarkingConfig(policy="timer", block_period_us=1_000_000.0,
                              double_mark_every=10, single_mark_delay=False),
        flow_ids={FLOW: 0x000A0001}, rng=random.Random(3))
    t1 = TransitNode(2, col, drop_prob=0.0005, single_mark_delay=False)
    t2 = TransitNode(3, col, drop_prob=0.0005, single_mark_delay=False)
    ce2 = DecapsulatingNode(4, col, drop_prob=0.0, single_mark_delay=False)
    links = [LinkConfig(500, 50), LinkConfig(300, 30), LinkConfig(200, 20)]
    gt = Engine(random.Random(99)).run(encap, [t1, t2, ce2], links, FLOW, 1000, 100)

    stats = col.segment_delay_stats(ORDER)
    ts = col.timestamps()
    node_idx = {n: i for i, n in enumerate(ORDER)}
    # 真值：同一批 D 标记包在相邻节点时间戳之差 = 引擎逐跳施加的时延之和（SN == 包序号）
    gt_segs = {p: [] for p in consecutive_pairs(ORDER)}
    for key, nodes in ts.items():
        sn = key[2]
        for a, b in consecutive_pairs(ORDER):
            if a in nodes and b in nodes:
                gt_segs[(a, b)].append(
                    sum(gt.applied_delay[(sn, h)] for h in range(node_idx[a], node_idx[b])))

    # 实测样本序列（与 gt_segs 同序，逐包对比）
    measured_segs = {p: [] for p in consecutive_pairs(ORDER)}
    for key, nodes in ts.items():
        for a, b in consecutive_pairs(ORDER):
            if a in nodes and b in nodes:
                measured_segs[(a, b)].append(nodes[b] - nodes[a])

    rows, all_ok = [], True
    for a, b in consecutive_pairs(ORDER):
        s, g = stats[(a, b)], delay_stats(gt_segs[(a, b)])
        err = max((abs(x - y) for x, y in zip(measured_segs[(a, b)], gt_segs[(a, b)])),
                  default=0.0)
        all_ok &= err < 1e-6 and abs(s["mean"] - g["mean"]) < 1e-6
        rows.append([f"{a}->{b}", s["n"], f"{s['mean']:.2f}", f"{g['mean']:.2f}",
                     f"{s['jitter']:.2f}", f"{g['jitter']:.2f}", f"{err:.2e}"])
    print(fmt_table(["段", "样本数", "实测均值(us)", "真值均值(us)", "实测抖动(us)",
                     "真值抖动(us)", "最大误差"], rows))
    ok = check(all_ok, "双重标记：实测单跳时延/抖动 == 真值（RFC3550 抖动公式）")
    files = export_all(col, OUT_DIR / "scenario2_delay",
                       exporter_order=ORDER, node_order=ORDER, node_names=NODE_NAMES)
    print(f"  CSV 导出: {OUT_DIR / 'scenario2_delay'}（{len(files)} 个文件）")

    # 同一个 D 标记包在 4 个节点的时间戳（Flow ID + MPN + SN 关联，draft §6.2）
    sample = sorted(ts.items())[0]
    print(f"  示例：包 (FlowID=0x{sample[0][0]:08x}, MPN={sample[0][1]}, SN={sample[0][2]}) "
          f"各节点时间戳: " + ", ".join(f"{NODE_NAMES[n]}={v:.2f}us"
                                        for n, v in sorted(sample[1].items())))
    return ok


def scenario3_hybrid():
    banner("场景 3：混合模式（hybrid）—— 交替标记丢包 + 单标记时延 + 1% 采样跟踪")
    trace_bits = (TRACE_BIT_NODE_ID | TRACE_BIT_INGRESS_IF | TRACE_BIT_EGRESS_IF
                  | TRACE_BIT_QUEUE_DEPTH | TRACE_BIT_TRANSIT_DELAY)
    col = Collector()
    encap = EncapsulatingNode(
        1, 0x0001, col, mode="hybrid",
        marking=MarkingConfig(policy="packets", block_size=100, single_mark_delay=True),
        trace=TraceConfig(sample_rate=0.01, trace_type=trace_bits,
                          ingress_if=0, egress_if=100, queue_depth=0, transit_delay_us=50.0),
        flow_ids={FLOW: 0x000C0001}, rng=random.Random(5))
    t1 = TransitNode(2, col, drop_prob=0.001, single_mark_delay=True,
                     trace=TraceConfig(ingress_if=101, egress_if=102, queue_depth=8,
                                       transit_delay_us=30.0))
    t2 = TransitNode(3, col, drop_prob=0.002, single_mark_delay=True,
                     trace=TraceConfig(ingress_if=201, egress_if=202, queue_depth=3,
                                       transit_delay_us=25.0))
    ce2 = DecapsulatingNode(4, col, drop_prob=0.0, single_mark_delay=True,
                            trace=TraceConfig(ingress_if=301, egress_if=0, queue_depth=0,
                                              transit_delay_us=20.0))
    links = [LinkConfig(500, 50), LinkConfig(300, 30), LinkConfig(200, 20)]
    gt = Engine(random.Random(11)).run(encap, [t1, t2, ce2], links, FLOW, 500, 100)

    # 丢包
    measured = col.compute_loss(ORDER)
    ok = check(verify_loss(measured, gt, ORDER), "混合模式：实测丢包 == 真值（逐批逐段）")

    # 单标记时延（draft §6.2：L 位翻转即新批，节点记录该批首包时间戳）
    delays = col.single_mark_delays(ORDER)
    rows, delay_ok = [], True
    for (fid, mpn) in sorted(delays):
        segs = delays[(fid, mpn)]
        row, ok_row = [mpn], True
        for a, b in consecutive_pairs(ORDER):
            p = (a, b)
            fa, fb = gt.first_arrival(a, fid, mpn), gt.first_arrival(b, fid, mpn)
            if p in segs and fa is not None and fb is not None:
                row.append(f"{segs[p]:.2f}")
                ok_row &= abs(segs[p] - (fb - fa)) < 1e-6
            else:
                row.append("N/A")
        rows.append(row + ["OK" if ok_row else "MISMATCH"])
        delay_ok &= ok_row
    print(fmt_table(["批次MPN", "首包时延CE1->T1(us)", "首包时延T1->T2(us)",
                     "首包时延T2->CE2(us)", "vs真值"], rows))
    ok &= check(delay_ok, "单标记：每批首包时延 == 真值")

    # 跟踪后卡（DEX）：同一 SN 的报文在各节点各自导出的数据（Flow ID + SN 关联）
    traces = col.trace_records()
    by_sn: dict[int, list] = {}
    for r in traces:
        by_sn.setdefault(r.sn, []).append(r)
    best_sn = max(by_sn, key=lambda sn: len(by_sn[sn]))
    rows = [[NODE_NAMES[r.node_id], r.ingress_if, r.egress_if, r.queue_depth,
             f"{r.transit_delay_us:.1f}", f"{r.ts_us:.2f}"]
            for r in sorted(by_sn[best_sn], key=lambda r: r.node_id)]
    print(f"  跟踪后卡示例（SN={best_sn}，采样率 1%，各节点直接导出到收集器）：")
    print(fmt_table(["节点", "入接口", "出接口", "队列深度", "节点转发时延(us)", "时间戳(us)"], rows))
    ok &= check(len(by_sn[best_sn]) == 4, "同一 SN 的跟踪数据可由 4 个节点完整关联")
    files = export_all(col, OUT_DIR / "scenario3_hybrid",
                       exporter_order=ORDER, node_order=ORDER, node_names=NODE_NAMES)
    print(f"  CSV 导出: {OUT_DIR / 'scenario3_hybrid'}（{len(files)} 个文件）")
    return ok


def main():
    print("draft-he-bpm-ioam-dex-extensions-incorporating-am-00 设备行为模拟")
    print("拓扑: CE1(封装节点) -> T1 -> T2 -> CE2(解封装节点)，所有导出记录送往收集器")
    print(f"收集器数据将导出为 CSV（{OUT_DIR}，utf-8-sig 编码，Excel 可直接打开）")
    ok = True
    demo_wire_format()
    ok &= scenario1_loss()
    ok &= scenario2_delay()
    ok &= scenario3_hybrid()
    banner("结果: " + ("全部断言通过" if ok else "存在失败项"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
