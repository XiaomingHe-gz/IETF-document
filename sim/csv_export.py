"""把收集器的导出记录与计算结果写为 CSV 文件，便于表格工具分析。

编码采用 utf-8-sig，Excel 直接打开中文表头不乱码。
"""

import csv
from pathlib import Path

from .collector import Collector, consecutive_pairs
from .export import BatchCountRecord, BatchFirstTsRecord, TimestampRecord, TraceDataRecord

RECORD_HEADER = ["record_type", "node_id", "flow_id", "mpn", "color", "sn", "count",
                 "ts_us", "ingress_if", "egress_if", "queue_depth", "transit_delay_us"]


def _open_writer(path: Path):
    f = open(path, "w", newline="", encoding="utf-8-sig")
    return f, csv.writer(f)


def _nm(node_names, n):
    return node_names.get(n, f"node_{n}") if node_names else f"node_{n}"


def records_to_csv(collector: Collector, path: Path):
    """全部原始导出记录（后卡），一行一条。"""
    f, w = _open_writer(path)
    w.writerow(RECORD_HEADER)
    for r in collector.records:
        row = dict.fromkeys(RECORD_HEADER, "")
        row["node_id"], row["flow_id"] = r.node_id, r.flow_id
        if isinstance(r, BatchCountRecord):
            row.update(record_type="batch_count", mpn=r.mpn, color=int(r.color), count=r.count)
        elif isinstance(r, TimestampRecord):
            row.update(record_type="timestamp", mpn=r.mpn, sn=r.sn, ts_us=f"{r.ts_us:.3f}")
        elif isinstance(r, BatchFirstTsRecord):
            row.update(record_type="batch_first_ts", mpn=r.mpn, color=int(r.color),
                       ts_us=f"{r.ts_us:.3f}")
        elif isinstance(r, TraceDataRecord):
            row.update(record_type="trace_data", sn=r.sn, ts_us=f"{r.ts_us:.3f}",
                       ingress_if=r.ingress_if, egress_if=r.egress_if,
                       queue_depth=r.queue_depth, transit_delay_us=f"{r.transit_delay_us:.3f}")
        w.writerow([row[h] for h in RECORD_HEADER])
    f.close()


def loss_to_csv(collector: Collector, exporter_order: list[int], path: Path,
                node_names: dict | None = None):
    """逐批丢包：各节点计数 + 相邻导出节点间的分段丢包 + 总丢包。"""
    counts = collector.batch_counts()
    measured = collector.compute_loss(exporter_order)
    pairs = consecutive_pairs(exporter_order)
    header = (["flow_id", "mpn", "color"]
              + [f"count_{_nm(node_names, n)}" for n in exporter_order]
              + [f"loss_{_nm(node_names, a)}_{_nm(node_names, b)}" for a, b in pairs]
              + ["total_loss"])
    f, w = _open_writer(path)
    w.writerow(header)
    for (fid, mpn), nodes in sorted(counts.items()):
        segs = measured[(fid, mpn)]
        color = nodes.get(exporter_order[0], (None, 0))[0]
        row = [fid, mpn, "" if color is None else int(color)]
        row += [nodes.get(n, (None, 0))[1] for n in exporter_order]
        row += [segs[p] for p in pairs]
        row += [sum(segs.values())]
        w.writerow(row)
    f.close()


def delay_to_csv(collector: Collector, node_order: list[int], path: Path,
                 node_names: dict | None = None):
    """双重标记逐包时延：各节点时间戳 + 相邻节点间单跳时延（us）。"""
    ts = collector.timestamps()
    pairs = consecutive_pairs(node_order)
    header = (["flow_id", "mpn", "sn"]
              + [f"ts_us_{_nm(node_names, n)}" for n in node_order]
              + [f"delay_us_{_nm(node_names, a)}_{_nm(node_names, b)}" for a, b in pairs])
    f, w = _open_writer(path)
    w.writerow(header)
    for (fid, mpn, sn), nodes in sorted(ts.items()):
        row = [fid, mpn, sn]
        row += [f"{nodes[n]:.3f}" if n in nodes else "" for n in node_order]
        row += [f"{nodes[b] - nodes[a]:.3f}" if a in nodes and b in nodes else ""
                for a, b in pairs]
        w.writerow(row)
    f.close()


def delay_stats_to_csv(collector: Collector, node_order: list[int], path: Path,
                       node_names: dict | None = None):
    """双重标记逐段统计：样本数、均值、RFC3550 抖动、最小/最大值。"""
    stats = collector.segment_delay_stats(node_order)
    header = ["segment", "samples", "mean_us", "jitter_us", "min_us", "max_us"]
    f, w = _open_writer(path)
    w.writerow(header)
    for a, b in consecutive_pairs(node_order):
        s = stats[(a, b)]
        w.writerow([f"{_nm(node_names, a)}->{_nm(node_names, b)}", s["n"],
                    "" if s["mean"] is None else f"{s['mean']:.3f}",
                    "" if s["jitter"] is None else f"{s['jitter']:.3f}",
                    "" if s["min"] is None else f"{s['min']:.3f}",
                    "" if s["max"] is None else f"{s['max']:.3f}"])
    f.close()


def single_mark_to_csv(collector: Collector, node_order: list[int], path: Path,
                       node_names: dict | None = None):
    """单标记逐批时延：每批首包在相邻节点间的时延（us）。"""
    delays = collector.single_mark_delays(node_order)
    pairs = consecutive_pairs(node_order)
    header = ["flow_id", "mpn"] + [f"delay_us_{_nm(node_names, a)}_{_nm(node_names, b)}"
                                   for a, b in pairs]
    f, w = _open_writer(path)
    w.writerow(header)
    for (fid, mpn), segs in sorted(delays.items()):
        row = [fid, mpn]
        row += [f"{segs[p]:.3f}" if p in segs else "" for p in pairs]
        w.writerow(row)
    f.close()


def trace_to_csv(collector: Collector, path: Path):
    """跟踪数据后卡：同一 SN 的报文在各节点导出的字段。"""
    header = ["node_id", "flow_id", "sn", "ts_us", "ingress_if", "egress_if",
              "queue_depth", "transit_delay_us"]
    f, w = _open_writer(path)
    w.writerow(header)
    for r in sorted(collector.trace_records(), key=lambda r: (r.sn, r.node_id)):
        w.writerow([r.node_id, r.flow_id, r.sn, f"{r.ts_us:.3f}", r.ingress_if,
                    r.egress_if, r.queue_depth, f"{r.transit_delay_us:.3f}"])
    f.close()


def export_all(collector: Collector, out_dir, exporter_order: list[int] | None = None,
               node_order: list[int] | None = None, node_names: dict | None = None) -> list[Path]:
    """把收集器数据全部导出到 out_dir，返回写入的文件列表。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    records_to_csv(collector, out / "records.csv")
    if exporter_order:
        loss_to_csv(collector, exporter_order, out / "loss.csv", node_names)
    if node_order:
        delay_to_csv(collector, node_order, out / "delay_per_packet.csv", node_names)
        delay_stats_to_csv(collector, node_order, out / "delay_stats.csv", node_names)
        single_mark_to_csv(collector, node_order, out / "single_mark_delay.csv", node_names)
    trace_to_csv(collector, out / "trace_data.csv")
    return sorted(out.glob("*.csv"))
