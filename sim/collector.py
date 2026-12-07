"""接收实体（collector）：关联各节点导出的记录，计算丢包与单跳时延（draft §6.1/§6.2）。"""

from .export import BatchCountRecord, BatchFirstTsRecord, TimestampRecord, TraceDataRecord


def consecutive_pairs(order: list[int]) -> list[tuple[int, int]]:
    return list(zip(order, order[1:]))


def delay_stats(samples: list[float]) -> dict:
    if not samples:
        return {"n": 0, "mean": None, "jitter": None, "min": None, "max": None}
    mean = sum(samples) / len(samples)
    jitter = 0.0
    prev = None
    for d in samples:
        if prev is not None:
            jitter += (abs(d - prev) - jitter) / 16.0  # RFC3550 抖动公式
        prev = d
    return {"n": len(samples), "mean": mean, "jitter": jitter,
            "min": min(samples), "max": max(samples)}


class Collector:
    def __init__(self):
        self.records: list = []

    def add(self, rec):
        self.records.append(rec)

    # ---- 丢包（draft §6.1）----

    def batch_counts(self) -> dict[tuple[int, int], dict[int, tuple[int, int]]]:
        """{(flow_id, mpn): {node_id: (color, count)}}"""
        out: dict = {}
        for r in self.records:
            if isinstance(r, BatchCountRecord):
                out.setdefault((r.flow_id, r.mpn), {})[r.node_id] = (r.color, r.count)
        return out

    def compute_loss(self, exporter_order: list[int]) -> dict:
        """相邻导出节点之间的分段丢包数 {(flow_id, mpn): {(a, b): loss}}"""
        batches = self.batch_counts()
        result: dict = {}
        for key, nodes in batches.items():
            segs = {}
            for a, b in consecutive_pairs(exporter_order):
                ca = nodes.get(a, (None, 0))[1]
                cb = nodes.get(b, (None, 0))[1]
                segs[(a, b)] = max(0, ca - cb)
            result[key] = segs
        return result

    # ---- 时延（draft §6.2）----

    def timestamps(self) -> dict[tuple[int, int, int], dict[int, float]]:
        """{(flow_id, mpn, sn): {node_id: ts_us}}（双重标记）"""
        out: dict = {}
        for r in self.records:
            if isinstance(r, TimestampRecord):
                out.setdefault((r.flow_id, r.mpn, r.sn), {})[r.node_id] = r.ts_us
        return out

    def batch_first_ts(self) -> dict[tuple[int, int], dict[int, float]]:
        """{(flow_id, mpn): {node_id: ts_us}}（单标记：每批首包）"""
        out: dict = {}
        for r in self.records:
            if isinstance(r, BatchFirstTsRecord):
                out.setdefault((r.flow_id, r.mpn), {})[r.node_id] = r.ts_us
        return out

    def segment_delay_stats(self, node_order: list[int]) -> dict:
        """双重标记：相邻节点间逐包单跳时延统计 {(a, b): delay_stats}"""
        ts = self.timestamps()
        segs: dict = {p: [] for p in consecutive_pairs(node_order)}
        for _, nodes in ts.items():
            for a, b in consecutive_pairs(node_order):
                if a in nodes and b in nodes:
                    segs[(a, b)].append(nodes[b] - nodes[a])
        return {p: delay_stats(v) for p, v in segs.items()}

    def single_mark_delays(self, node_order: list[int]) -> dict:
        """单标记：每批相邻节点间首包时延 {(flow_id, mpn): {(a, b): delay_us}}"""
        first = self.batch_first_ts()
        out: dict = {}
        for key, nodes in first.items():
            segs = {}
            for a, b in consecutive_pairs(node_order):
                if a in nodes and b in nodes:
                    segs[(a, b)] = nodes[b] - nodes[a]
            out[key] = segs
        return out

    def trace_records(self) -> list[TraceDataRecord]:
        return [r for r in self.records if isinstance(r, TraceDataRecord)]
