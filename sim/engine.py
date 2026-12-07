"""仿真引擎：生成流量、逐跳推进仿真时钟、采样链路时延、施加丢包，并记录真值。"""

import random
from dataclasses import dataclass, field

from .nodes import EncapsulatingNode
from .packet import Packet


@dataclass
class LinkConfig:
    mean_us: float = 500.0
    jitter_us: float = 50.0  # 高斯抖动标准差


@dataclass
class GroundTruth:
    # (node_id, flow_id, mpn) -> 处理过的包数 / 首包到达时间 / 被丢弃的包数
    arrivals: dict = field(default_factory=dict)
    first_arrivals: dict = field(default_factory=dict)
    drops: dict = field(default_factory=dict)
    # (包序号, 跳序号) -> 该跳实际施加的链路时延（µs）
    applied_delay: dict = field(default_factory=dict)

    def arrival_count(self, node_id, flow_id, mpn) -> int:
        return self.arrivals.get((node_id, flow_id, mpn), 0)

    def first_arrival(self, node_id, flow_id, mpn) -> float | None:
        return self.first_arrivals.get((node_id, flow_id, mpn))

    def drop_count(self, node_id, flow_id, mpn) -> int:
        return self.drops.get((node_id, flow_id, mpn), 0)


class Engine:
    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random(42)

    def run(self, encap: EncapsulatingNode, path: list, links: list[LinkConfig],
            flow: tuple, n_packets: int, rate_pps: float, payload_len: int = 64) -> GroundTruth:
        gt = GroundTruth()
        nodes = [encap] + path
        assert len(links) == len(path), "links 需与 path 一一对应"

        for i in range(n_packets):
            t = i / rate_pps
            pkt = Packet(flow=flow, index=i, payload=bytes([i & 0xFF]) * payload_len)
            encap.process(pkt, t)

            key = None
            if pkt.dex is not None and pkt.dex.flow_id is not None and pkt.dex.mpn is not None:
                key = (pkt.dex.flow_id, pkt.dex.mpn)
            if key:
                gt.arrivals[(encap.node_id, *key)] = gt.arrival_count(encap.node_id, *key) + 1
                gt.first_arrivals.setdefault((encap.node_id, *key), t)

            for hop_idx, (node, link) in enumerate(zip(path, links)):
                d = max(0.0, self.rng.gauss(link.mean_us, link.jitter_us))
                t += d
                gt.applied_delay[(i, hop_idx)] = d
                if getattr(node, "drop_prob", 0.0) > 0 and self.rng.random() < node.drop_prob:
                    # 入向丢包：该节点未处理此包
                    if key:
                        gt.drops[(node.node_id, *key)] = gt.drop_count(node.node_id, *key) + 1
                    break
                node.process(pkt, t)
                if key:
                    gt.arrivals[(node.node_id, *key)] = gt.arrival_count(node.node_id, *key) + 1
                    gt.first_arrivals.setdefault((node.node_id, *key), t)

        for n in nodes:
            n.flush()
        return gt
