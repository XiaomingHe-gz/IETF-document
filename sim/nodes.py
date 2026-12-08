"""网络设备行为模拟：封装节点 / 转发节点 / 解封装节点（draft §4、§6、§7、§9）。"""

import random
from dataclasses import dataclass, field

from .collector import Collector
from .export import BatchCountRecord, BatchFirstTsRecord, TimestampRecord, TraceDataRecord
from .ipv6 import build_ipv6_packet
from .option import ExtendedDexOption
from .packet import Packet


@dataclass
class MarkingConfig:
    policy: str = "packets"              # "packets"：按固定包数翻转 L；"timer"：按固定计时器（draft §6）
    block_size: int = 100                # policy=packets：每批包数
    block_period_us: float = 1_000_000.0  # policy=timer：每批时长
    double_mark_every: int | None = None  # 每批内每隔 N 个包置 D=1（draft §6.2 双重标记；None=关闭）
    single_mark_delay: bool = True        # 记录每批首包时间戳（draft §6.2 单标记时延）


@dataclass
class TraceConfig:
    sample_rate: float = 0.0     # 采样率（仅 trace_only / hybrid 模式生效，draft §6）
    trace_type: int = 0          # 采样报文的 IOAM-Trace-Type（RFC9197 位图）
    ingress_if: int = 0
    egress_if: int = 0
    queue_depth: int = 0
    transit_delay_us: float = 0.0  # 本节点转发处理时延（写入跟踪数据）


@dataclass
class _FlowState:
    flow_id: int
    sn: int = 0
    mpn: int = 0
    color: int = 0
    block_count: int = 0
    block_start_t: float = 0.0


@dataclass
class _BlockState:
    mpn: int
    color: int
    count: int = 0


def _make_trace_record(node_id, cfg: TraceConfig, flow_id, sn, t) -> TraceDataRecord:
    return TraceDataRecord(
        node_id=node_id, flow_id=flow_id, sn=sn, ts_us=t,
        ingress_if=cfg.ingress_if, egress_if=cfg.egress_if,
        queue_depth=cfg.queue_depth, transit_delay_us=cfg.transit_delay_us,
    )


class _Node:
    def __init__(self, node_id: int, collector: Collector):
        self.node_id = node_id
        self.collector = collector

    def _post(self, rec):
        self.collector.add(rec)

    def flush(self):
        """仿真结束时导出尚未上报的批次计数（最后一批可能不完整）。"""


class EncapsulatingNode(_Node):
    """IOAM 封装节点（源节点）：加选项、交替标记（L/D）、按批导出计数（draft §6）。"""

    def __init__(self, node_id, namespace_id, collector, mode="hybrid",
                 marking=None, trace=None, flow_ids=None, rng=None,
                 build_wire=False, src_addr="2001:db8:1::1", dst_addr="2001:db8:2::1"):
        super().__init__(node_id, collector)
        self.namespace_id = namespace_id
        self.mode = mode  # "trace_only" | "perf_only" | "hybrid"（draft §6 三种操作模式）
        self.marking = marking or MarkingConfig()
        self.trace = trace or TraceConfig()
        self.flow_ids = flow_ids or {}    # 控制器统一分配的 Flow ID（draft §7）
        self.rng = rng or random.Random(1)
        self.build_wire = build_wire
        self.src_addr = src_addr
        self.dst_addr = dst_addr
        self._flows: dict[tuple, _FlowState] = {}
        self._flowmon_counter = 0

    def _get_flow_state(self, flow) -> _FlowState:
        st = self._flows.get(flow)
        if st is None:
            fid = self.flow_ids.get(flow)
            if fid is None:
                # 分布式分配：NodeID(20bit) << 12 | FlowMonID(12bit)（draft §7 示例）
                fid = (self.node_id & 0xFFFFF) << 12 | (self._flowmon_counter & 0xFFF)
                self._flowmon_counter += 1
            st = _FlowState(flow_id=fid)
            self._flows[flow] = st
        return st

    def _block_boundary(self, st: _FlowState, t: float) -> bool:
        if self.marking.policy == "packets":
            return st.block_count >= self.marking.block_size
        return t - st.block_start_t >= self.marking.block_period_us

    def _base_option(self, st: _FlowState, trace_type: int, with_mpn: bool) -> ExtendedDexOption:
        return ExtendedDexOption(
            namespace_id=self.namespace_id,
            trace_type=trace_type,
            flow_id=st.flow_id,
            sn=st.sn,
            mpn=st.mpn if with_mpn else None,
        )

    def process(self, pkt: Packet, t: float):
        st = self._get_flow_state(pkt.flow)

        if self.mode == "trace_only":
            # 仅跟踪模式：只对采样子集封装（draft §6），L/D 必须为 0
            sampled = self.rng.random() < self.trace.sample_rate
            if not sampled:
                return
            opt = self._base_option(st, self.trace.trace_type, with_mpn=False)
            pkt.dex = opt
            st.sn += 1
            self._post(_make_trace_record(self.node_id, self.trace, st.flow_id, opt.sn, t))
            self._finish_packet(pkt)
            return

        # perf_only / hybrid：被测流的所有报文都必须封装（draft §6）
        if self._block_boundary(st, t):
            # 上一批结束：导出批次计数（draft §6.1），MPN+1，L 翻转
            self._post(BatchCountRecord(self.node_id, st.flow_id, st.mpn, st.color, st.block_count))
            st.mpn += 1
            st.color ^= 1
            st.block_count = 0
            st.block_start_t = t

        idx = st.block_count
        st.block_count += 1

        trace_type = 0
        if self.mode == "hybrid" and self.rng.random() < self.trace.sample_rate:
            trace_type = self.trace.trace_type  # hybrid：仅子集报文请求跟踪数据（draft §6）

        opt = self._base_option(st, trace_type, with_mpn=True)
        opt.l = bool(st.color)
        opt.d = bool(self.marking.double_mark_every and idx % self.marking.double_mark_every == 0)
        pkt.dex = opt
        sn = opt.sn
        st.sn += 1

        if self.marking.single_mark_delay and idx == 0:
            # 单标记时延：记录本批首包时间戳（draft §6.2）
            self._post(BatchFirstTsRecord(self.node_id, st.flow_id, st.mpn, st.color, t))
        if opt.d:
            # 双重标记：D=1 的报文记录时间戳（draft §6.2）
            self._post(TimestampRecord(self.node_id, st.flow_id, st.mpn, sn, t))
        if trace_type:
            self._post(_make_trace_record(self.node_id, self.trace, st.flow_id, sn, t))

        self._finish_packet(pkt)

    def _finish_packet(self, pkt: Packet):
        if self.build_wire:
            pkt.wire = build_ipv6_packet(self.src_addr, self.dst_addr, pkt.payload, pkt.dex)

    def flush(self):
        for st in self._flows.values():
            if self.mode != "trace_only" and st.block_count > 0:
                self._post(BatchCountRecord(self.node_id, st.flow_id, st.mpn, st.color,
                                            st.block_count))
                st.block_count = 0


class TransitNode(_Node):
    """IOAM 转发节点：读取标记、按批计数、导出时延时间戳/跟踪数据（draft §6）。

    不支持扩展 DEX 选项的节点直接忽略并转发（draft §9）。
    """

    def __init__(self, node_id, collector, drop_prob=0.0, supports_ext_dex=True,
                 export_loss=True, single_mark_delay=True, trace=None):
        super().__init__(node_id, collector)
        self.drop_prob = drop_prob
        self.supports_ext_dex = supports_ext_dex
        self.export_loss = export_loss  # hop-by-hop 模式逐节点导出计数；end-to-end 模式不导出（draft §4）
        self.single_mark_delay = single_mark_delay
        self.trace = trace or TraceConfig()
        self._blocks: dict[int, _BlockState] = {}

    def process(self, pkt: Packet, t: float):
        opt = pkt.dex
        if opt is None or not self.supports_ext_dex:
            return
        if opt.flow_id is None or opt.mpn is None:
            return
        cur = self._blocks.get(opt.flow_id)
        if cur is None or cur.mpn != opt.mpn:
            # 看到新批次：上一批结束，导出其计数（draft §6.1）
            if cur is not None and self.export_loss:
                self._post(BatchCountRecord(self.node_id, opt.flow_id, cur.mpn, cur.color, cur.count))
            cur = _BlockState(opt.mpn, int(opt.l))
            self._blocks[opt.flow_id] = cur
            if self.single_mark_delay:
                self._post(BatchFirstTsRecord(self.node_id, opt.flow_id, opt.mpn, int(opt.l), t))
        cur.count += 1
        if opt.d:
            self._post(TimestampRecord(self.node_id, opt.flow_id, opt.mpn, opt.sn, t))
        if opt.trace_type:
            self._post(_make_trace_record(self.node_id, self.trace, opt.flow_id, opt.sn, t))

    def flush(self):
        for fid, blk in self._blocks.items():
            if self.export_loss and blk.count > 0:
                self._post(BatchCountRecord(self.node_id, fid, blk.mpn, blk.color, blk.count))
        self._blocks.clear()


class DecapsulatingNode(TransitNode):
    """IOAM 解封装节点：同转发节点一样导出数据，并移除选项（RFC9326 §3.1）。"""

    def process(self, pkt: Packet, t: float):
        super().process(pkt, t)
        if pkt.dex is not None:
            pkt.dex = None  # 解封装：剥离 IOAM 头
