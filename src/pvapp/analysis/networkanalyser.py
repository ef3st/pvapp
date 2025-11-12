from typing import Optional, Iterable, List, Dict, Any, Sequence, Union, Literal
import math
import networkx as nx
import pandas as pd
from pandapower import pandapowerNet
import pandapower.topology as top
from tools.logger import get_logger
import streamlit as st
import numpy as np
import networkx as nx
import plotly.graph_objects as go
import plotly.express as px


BoolOrIndex = Union[bool, int, Sequence[int]]


class NetworkAnalyser:
    """
    Utility class to construct and analyse a pandapower network as a NetworkX graph.

    It supports two modes:
      1. Physical bus–bus graph via `pandapower.topology.create_nxgraph`
      2. Extended bipartite graph via `self.create_extended_graph`, which includes element-nodes.

    Parameters
    ----------
    grid : pandapowerNet
        The pandapower network to analyse.
    extended : bool, default False
        If True, build a custom “extended” graph (bus + elements as nodes).
        If False, build a physical bus–bus graph via pandapower.topology.create_nxgraph().

    # === Physical graph (create_nxgraph) parameters ===
    respect_switches : bool, default True
        True → open switches are respected (no edge); False → ignore switch states.
    include_lines, include_impedances, include_tcsc, include_vsc, include_line_dc,
    include_dclines, include_trafos, include_trafo3ws : bool | int | list[int], default True
        Flags determining which elements are converted to edges.
    nogobuses, notravbuses : int | list[int] | None, default None
        Bus indices or lists that are ignored when building the graph.
    multi : bool, default True
        Build a MultiGraph (allows multiple parallel edges) if True.
    calc_branch_impedances : bool, default False
        If True, compute branch impedances and add as weights.
    branch_impedance_unit : {"ohm", "pu"}, default "ohm"
        Unit for impedance calculation.
    include_out_of_service : bool, default False
        Whether to include out-of-service buses in the graph.

    # === Extended graph (create_extended_graph) parameters ===
    respect_switches_ext : bool, default True
        Same as `respect_switches` but for extended graph logic.
    keep_bus_bus_edges : bool, default True
        Keep direct bus↔bus edges for two-terminal elements.
    add_element_nodes_for_2w : bool, default False
        Add nodes for two-terminal elements (lines, trafos, etc.).
    add_element_nodes_for_3w : bool, default False
        Add nodes for three-winding transformers.
    element_node_prefix : str | None, default None
        Optional prefix for element-node names (e.g. "el_").
    """

    def __init__(
        self,
        grid: pandapowerNet,
        extended: bool = False,
        *,
        # --- create_nxgraph flags (physical) ---
        respect_switches: bool = True,
        include_lines: BoolOrIndex = True,
        include_impedances: BoolOrIndex = True,
        include_tcsc: BoolOrIndex = True,
        include_vsc: BoolOrIndex = True,
        include_line_dc: BoolOrIndex = True,
        include_dclines: BoolOrIndex = True,
        include_trafos: BoolOrIndex = True,
        include_trafo3ws: BoolOrIndex = True,
        nogobuses: Optional[Union[int, Sequence[int]]] = None,
        notravbuses: Optional[Union[int, Sequence[int]]] = None,
        multi: bool = True,
        calc_branch_impedances: bool = False,
        branch_impedance_unit: str = "ohm",
        include_out_of_service: bool = False,
        # --- create_extended_graph flags ---
        respect_switches_ext: bool = True,
        keep_bus_bus_edges: bool = True,
        add_element_nodes_for_2w: bool = False,
        add_element_nodes_for_3w: bool = False,
        element_node_prefix: Optional[str] = None,
    ) -> None:

        self.logger = get_logger("pvapp")

        # Validate type
        if not (grid is not None and isinstance(grid, pandapowerNet)):
            self.logger.error(
                f"[NetworkAnalyser] grid must be pandapowerNet instead of {type(grid).__name__}"
            )
            raise TypeError

        self.grid: pandapowerNet = grid

        # === Extended mode ===
        if extended:
            self.logger.info("[NetworkAnalyser] Building extended graph...")
            self.graph: Optional[nx.Graph] = self.create_extended_graph(
                self.grid,
                respect_switches=respect_switches_ext,
                keep_bus_bus_edges=keep_bus_bus_edges,
                add_element_nodes_for_2w=add_element_nodes_for_2w,
                add_element_nodes_for_3w=add_element_nodes_for_3w,
                element_node_prefix=element_node_prefix,
            )

        # === Physical (pandapower) mode ===
        else:
            self.logger.info(
                "[NetworkAnalyser] Building physical graph via pandapower..."
            )
            self.graph: Optional[nx.Graph] = top.create_nxgraph(
                self.grid,
                respect_switches=respect_switches,
                include_lines=include_lines,
                include_impedances=include_impedances,
                include_tcsc=include_tcsc,
                include_vsc=include_vsc,
                include_line_dc=include_line_dc,
                include_dclines=include_dclines,
                include_trafos=include_trafos,
                include_trafo3ws=include_trafo3ws,
                nogobuses=nogobuses,
                notravbuses=notravbuses,
                multi=multi,
                calc_branch_impedances=calc_branch_impedances,
                branch_impedance_unit=branch_impedance_unit,
                include_out_of_service=include_out_of_service,
            )

        self.logger.info(
            f"[NetworkAnalyser] Graph built: {self.graph.number_of_nodes()} nodes, "
            f"{self.graph.number_of_edges()} edges."
        )

    def create_extended_graph(
        self,
        net,
        *,
        respect_switches: bool = True,
        keep_bus_bus_edges: bool = True,
        add_element_nodes_for_2w: bool = False,
        add_element_nodes_for_3w: bool = False,
        element_node_prefix: Optional[str] = None,
    ) -> nx.Graph:
        """
        Build a bipartite-like NetworkX graph that includes:
          - Bus nodes
          - Element nodes (gen, sgen, load, storage, shunt, ward/xward, motor, ext_grid, etc.)
          - Two-terminal elements (line, trafo, impedance, dcline, ...), optionally as nodes
          - Three-winding transformers (trafo3w), optionally as nodes
          - Switches as separate nodes, linked to what they connect (bus↔bus, bus↔line/trafo/trafo3w)

        Parameters
        ----------
        net : pandapowerNet
            The pandapower network.
        respect_switches : bool, default True
            If True, ignores edges “opened” by switches when also creating bus↔bus edges from elements.
            (Same semantics as pandapower.topology.create_nxgraph(..., respect_switches=True))
        keep_bus_bus_edges : bool, default True
            If True, keep direct bus↔bus edges for 2-terminal elements (line/trafo/impedance/dcline).
            If False, represent these elements only as element nodes connected to their terminal buses.
        add_element_nodes_for_2w : bool, default True
            If True, add an element node for two-terminal elements (in addition to optional bus↔bus edge).
        add_element_nodes_for_3w : bool, default True
            If True, add a node for trafo3w and connect to hv/mv/lv buses.
        element_node_prefix : str or None
            Optional prefix for element node names, e.g. "el_". If None, uses "<etype>_<idx>".

        Returns
        -------
        G : nx.Graph
            Graph with buses and elements as nodes. Nodes have attribute `type`: "bus" or the element table name.
            Element nodes also carry the row attributes (subset) copied from pandapower tables where meaningful.
        """
        G = nx.Graph()

        # -----------------------------
        # Helper: safe node naming
        # -----------------------------
        def el_node_id(etype: str, idx: int) -> str:
            return (
                f"{element_node_prefix}{etype}_{idx}"
                if element_node_prefix
                else f"{etype}_{idx}"
            )

        # -----------------------------
        # 0) Add BUS nodes (always)
        # -----------------------------
        if "bus" in net and len(net.bus):
            for b_idx, row in net.bus.iterrows():
                G.add_node(int(b_idx), type="bus")
        else:
            # If there are no buses, return empty graph
            return G

        # -----------------------------
        # 1) One-terminal elements: link to 'bus'
        #    (gen, sgen, load, storage, shunt, ward, xward, motor, ext_grid, etc.)
        # -----------------------------
        one_terminal_candidates: Iterable[str] = [
            "gen",
            "sgen",
            "load",
            "storage",
            "shunt",
            "ward",
            "xward",
            "motor",
            "ext_grid",
            # Optional / less common tables; added if present & have 'bus'
            "asymmetric_load",
            "asymmetric_sgen",
            "const_shunt",  # if used in some projects
        ]
        for etype in one_terminal_candidates:
            if etype in net and len(net[etype]) and ("bus" in net[etype].columns):
                for idx, row in net[etype].iterrows():
                    b = int(row["bus"])
                    if b not in G:  # bus might be decommissioned or filtered
                        continue
                    n = el_node_id(etype, int(idx))
                    G.add_node(n, type=etype)
                    G.add_edge(n, b)

        # -----------------------------
        # 2) Two-terminal elements:
        #    line(from_bus,to_bus), impedance(from_bus,to_bus), dcline/from_to,
        #    trafo(hv_bus, lv_bus)
        # -----------------------------
        # (a) Generic handler for tables with 'from_bus' and 'to_bus'
        for etype in ("line", "impedance", "dcline"):
            if (
                etype in net
                and len(net[etype])
                and {"from_bus", "to_bus"}.issubset(net[etype].columns)
            ):
                tab = net[etype]
                for idx, row in tab.iterrows():
                    fb, tb = int(row["from_bus"]), int(row["to_bus"])
                    if fb not in G or tb not in G:
                        continue

                    # Optionally add direct bus-bus edge (respecting switches if needed)
                    if keep_bus_bus_edges:
                        # If you want strict respect_switches, you would need to check net.switch as well.
                        # Here we keep it simple: if respect_switches is True and there is an open switch on this element,
                        # we skip the bus-bus edge. Otherwise we add it.
                        if respect_switches and "switch" in net and len(net.switch):
                            # For lines, switches may open the connection: et='l' and element=idx
                            is_open = any(
                                (
                                    srow["et"] == "l"
                                    and int(srow["element"]) == int(idx)
                                    and bool(srow.get("closed", True)) is False
                                )
                                for _, srow in net.switch.iterrows()
                            )
                            if not is_open:
                                G.add_edge(fb, tb)
                        else:
                            G.add_edge(fb, tb)

                    # Optionally add the element node
                    if add_element_nodes_for_2w:
                        n = el_node_id(etype, int(idx))
                        G.add_node(n, type=etype)
                        G.add_edge(n, fb)
                        G.add_edge(n, tb)

        # (b) Two-winding transformers (hv_bus, lv_bus)
        etype = "trafo"
        if (
            etype in net
            and len(net[etype])
            and {"hv_bus", "lv_bus"}.issubset(net[etype].columns)
        ):
            for idx, row in net[etype].iterrows():
                hb, lb = int(row["hv_bus"]), int(row["lv_bus"])
                if hb not in G or lb not in G:
                    continue

                if keep_bus_bus_edges:
                    if respect_switches and "switch" in net and len(net.switch):
                        # For transformers: et='t'
                        is_open = any(
                            (
                                srow["et"] == "t"
                                and int(srow["element"]) == int(idx)
                                and bool(srow.get("closed", True)) is False
                            )
                            for _, srow in net.switch.iterrows()
                        )
                        if not is_open:
                            G.add_edge(hb, lb)
                    else:
                        G.add_edge(hb, lb)

                if add_element_nodes_for_2w:
                    n = el_node_id(etype, int(idx))
                    G.add_node(n, type=etype)
                    G.add_edge(n, hb)
                    G.add_edge(n, lb)

        # -----------------------------
        # 3) Three-winding transformers: trafo3w(hv_bus, mv_bus, lv_bus)
        # -----------------------------
        etype = "trafo3w"
        if (
            etype in net
            and len(net[etype])
            and {"hv_bus", "mv_bus", "lv_bus"}.issubset(net[etype].columns)
        ):
            for idx, row in net[etype].iterrows():
                hb, mb, lb = int(row["hv_bus"]), int(row["mv_bus"]), int(row["lv_bus"])
                for b in (hb, mb, lb):
                    if b not in G:
                        break
                else:
                    # optional: directly connect buses (a triangle) or not
                    if keep_bus_bus_edges:
                        # Respect switches? For trafo3w, pandapower encodes switches with et='t3'
                        if respect_switches and "switch" in net and len(net.switch):
                            # If any relevant switch is open, we avoid adding direct bus-bus edges.
                            is_any_open = any(
                                (
                                    srow["et"] == "t3"
                                    and int(srow["element"]) == int(idx)
                                    and bool(srow.get("closed", True)) is False
                                )
                                for _, srow in net.switch.iterrows()
                            )
                            if not is_any_open:
                                G.add_edge(hb, mb)
                                G.add_edge(mb, lb)
                                G.add_edge(hb, lb)
                        else:
                            G.add_edge(hb, mb)
                            G.add_edge(mb, lb)
                            G.add_edge(hb, lb)

                    if add_element_nodes_for_3w:
                        n = el_node_id(etype, int(idx))
                        G.add_node(n, type=etype)
                        G.add_edge(n, hb)
                        G.add_edge(n, mb)
                        G.add_edge(n, lb)

        # -----------------------------
        # 4) SWITCH as nodes (bus↔bus, bus↔line/trafo/trafo3w)
        #    net.switch has columns: bus, element, et in {'b','l','t','t3'}
        # -----------------------------
        if "switch" in net and len(net.switch):
            for sidx, srow in net.switch.iterrows():
                sw_closed = bool(srow.get("closed", True))
                et = srow.get("et", None)
                bus = int(srow["bus"])
                sw_node = el_node_id("switch", int(sidx))
                G.add_node(
                    sw_node,
                    type="switch",
                    closed=sw_closed,
                    et=str(et) if et is not None else None,
                )

                if et == "b":
                    # Bus-Bus switch: element is the other bus id
                    other_bus = int(srow["element"])
                    if bus in G and other_bus in G:
                        G.add_edge(sw_node, bus)
                        G.add_edge(sw_node, other_bus)
                        # Optionally add a direct bus-bus edge if closed
                        if sw_closed and keep_bus_bus_edges:
                            G.add_edge(bus, other_bus)

                elif et == "l":
                    # Switch on a line: connect to bus and (optionally) the line node if exists
                    line_id = int(srow["element"])
                    G.add_edge(sw_node, bus)
                    # If we created the line element node, link to it
                    line_node = el_node_id("line", line_id)
                    if line_node in G:
                        G.add_edge(sw_node, line_node)

                elif et == "t":
                    trafo_id = int(srow["element"])
                    G.add_edge(sw_node, bus)
                    trafo_node = el_node_id("trafo", trafo_id)
                    if trafo_node in G:
                        G.add_edge(sw_node, trafo_node)

                elif et == "t3":
                    t3_id = int(srow["element"])
                    G.add_edge(sw_node, bus)
                    t3_node = el_node_id("trafo3w", t3_id)
                    if t3_node in G:
                        G.add_edge(sw_node, t3_node)
                else:
                    # Unknown 'et' → at least connect to the bus
                    if bus in G:
                        G.add_edge(sw_node, bus)

        return G

    # ---------------------------------------------------------
    # Internal helper: return a simple graph view when needed
    # ---------------------------------------------------------
    def _simple_graph(self) -> nx.Graph:
        """
        Returns a simple (non-multi) undirected graph for metrics that
        are not implemented on MultiGraph. Keeps nodes/one edge per pair. Basically, it merges parallel edges.
        """
        G = self.graph
        return nx.Graph(G) if isinstance(G, (nx.MultiGraph, nx.MultiDiGraph)) else G

    # ---------------------------------------------------------
    # 1) Graph-level summary (one-row DataFrame)
    # ---------------------------------------------------------
    def graph_summary(self, include: Optional[Iterable[str]] = None) -> pd.DataFrame:
        """
        Returns a one-row DataFrame with global/topological metrics.
        Pass `include` as a list of keys to compute only those fields.
        If `include` is None, compute all available metrics.

        Available keys:
          - 'n_nodes','n_edges','is_directed','is_multigraph',
            'is_connected','n_components','density','avg_degree',
            'avg_clustering','transitivity','avg_shortest_path',
            'diameter','assortativity_degree','global_efficiency',
            'algebraic_connectivity','node_connectivity','edge_connectivity',
            'centrality_degree_avg','centrality_betweenness_avg',
            'centrality_closeness_avg','centrality_eigenvector_avg'
        """
        all_keys: List[str] = [
            "n_nodes",
            "n_edges",
            "is_directed",
            "is_multigraph",
            "is_connected",
            "n_components",
            "density",
            "avg_degree",
            "avg_clustering",
            "transitivity",
            "avg_shortest_path",
            "diameter",
            "assortativity_degree",
            "global_efficiency",
            "algebraic_connectivity",
            "node_connectivity",
            "edge_connectivity",
            "centrality_degree_avg",
            "centrality_betweenness_avg",
            "centrality_closeness_avg",
            "centrality_eigenvector_avg",
        ]
        wanted = set(all_keys if include is None else include)

        G = self.graph
        Gs = self._simple_graph()

        out: Dict[str, Any] = {}

        # Basic counts / flags
        if "n_nodes" in wanted:
            out["n_nodes"] = G.number_of_nodes()
        if "n_edges" in wanted:
            out["n_edges"] = G.number_of_edges()
        if "is_directed" in wanted:
            out["is_directed"] = G.is_directed()
        if "is_multigraph" in wanted:
            out["is_multigraph"] = isinstance(G, (nx.MultiGraph, nx.MultiDiGraph))

        # Density on simple graph
        if "density" in wanted:
            out["density"] = nx.density(Gs) if Gs.number_of_nodes() > 1 else math.nan

        # Average degree
        if "avg_degree" in wanted:
            deg_vals = [d for _, d in G.degree()]
            out["avg_degree"] = (
                (sum(deg_vals) / len(deg_vals)) if deg_vals else math.nan
            )

        # Connectivity / components
        is_conn = nx.is_connected(Gs) if Gs.number_of_nodes() > 0 else False
        if "is_connected" in wanted:
            out["is_connected"] = is_conn
        if "n_components" in wanted:
            out["n_components"] = (
                nx.number_connected_components(Gs) if Gs.number_of_nodes() else 0
            )

        # Clustering / transitivity
        if "avg_clustering" in wanted:
            out["avg_clustering"] = (
                nx.average_clustering(Gs) if Gs.number_of_nodes() > 0 else math.nan
            )
        if "transitivity" in wanted:
            out["transitivity"] = (
                nx.transitivity(Gs) if Gs.number_of_nodes() > 0 else math.nan
            )

        # Shortest-path metrics (only meaningful if connected and >=2 nodes)
        if "avg_shortest_path" in wanted:
            out["avg_shortest_path"] = (
                nx.average_shortest_path_length(Gs)
                if (is_conn and Gs.number_of_nodes() >= 2)
                else math.nan
            )
        if "diameter" in wanted:
            try:
                out["diameter"] = (
                    nx.diameter(Gs)
                    if (is_conn and Gs.number_of_nodes() >= 2)
                    else math.nan
                )
            except Exception:
                out["diameter"] = math.nan

        # Assortativity (degree)
        if "assortativity_degree" in wanted:
            try:
                out["assortativity_degree"] = nx.degree_assortativity_coefficient(Gs)
            except Exception:
                out["assortativity_degree"] = math.nan

        # Global efficiency
        if "global_efficiency" in wanted:
            try:
                out["global_efficiency"] = nx.global_efficiency(Gs)
            except Exception:
                out["global_efficiency"] = math.nan

        # Algebraic connectivity (Fiedler value) — needs connected simple graph
        if "algebraic_connectivity" in wanted:
            try:
                out["algebraic_connectivity"] = (
                    nx.algebraic_connectivity(Gs)
                    if (is_conn and Gs.number_of_nodes() >= 2)
                    else math.nan
                )
            except Exception:
                out["algebraic_connectivity"] = math.nan

        # Global node/edge connectivity
        if "node_connectivity" in wanted:
            try:
                out["node_connectivity"] = nx.node_connectivity(Gs)
            except Exception:
                out["node_connectivity"] = math.nan
        if "edge_connectivity" in wanted:
            try:
                out["edge_connectivity"] = nx.edge_connectivity(Gs)
            except Exception:
                out["edge_connectivity"] = math.nan

        # Averages of centralities
        need_cent_avg = any(
            k in wanted
            for k in [
                "centrality_degree_avg",
                "centrality_betweenness_avg",
                "centrality_closeness_avg",
                "centrality_eigenvector_avg",
            ]
        )
        if need_cent_avg and Gs.number_of_nodes() > 0:
            try:
                deg_c = nx.degree_centrality(Gs)
                bet_c = nx.betweenness_centrality(Gs)
                clo_c = nx.closeness_centrality(Gs)
                eig_c = {}
                if (
                    "centrality_eigenvector_avg" in wanted
                    and is_conn
                    and Gs.number_of_nodes() >= 2
                ):
                    eig_c = nx.eigenvector_centrality(Gs, max_iter=1000)
                if "centrality_degree_avg" in wanted:
                    out["centrality_degree_avg"] = (
                        (sum(deg_c.values()) / len(deg_c)) if deg_c else math.nan
                    )
                if "centrality_betweenness_avg" in wanted:
                    out["centrality_betweenness_avg"] = (
                        (sum(bet_c.values()) / len(bet_c)) if bet_c else math.nan
                    )
                if "centrality_closeness_avg" in wanted:
                    out["centrality_closeness_avg"] = (
                        (sum(clo_c.values()) / len(clo_c)) if clo_c else math.nan
                    )
                if "centrality_eigenvector_avg" in wanted:
                    out["centrality_eigenvector_avg"] = (
                        (sum(eig_c.values()) / len(eig_c)) if eig_c else math.nan
                    )
            except Exception:
                # if anything fails, fill with NaN
                for k in [
                    "centrality_degree_avg",
                    "centrality_betweenness_avg",
                    "centrality_closeness_avg",
                    "centrality_eigenvector_avg",
                ]:
                    if k in wanted:
                        out[k] = math.nan

        return pd.DataFrame([out])

    # ---------------------------------------------------------
    # 2) Node-level DataFrame (rows = nodes, columns = metrics)
    # ---------------------------------------------------------
    def nodes_frame(self, columns: Optional[Iterable[str]] = None) -> pd.DataFrame:
        """
        Returns a DataFrame with one row per node and selected metrics/attributes.
        Pass `columns` to select which fields to include (None = include all defaults + node attributes).

        Default computed columns:
          - 'degree','degree_centrality','betweenness','closeness',
            'eigenvector','clustering','k_core','pagerank'

        Additionally, all node attributes present in the graph are included by default.
        """
        G = self.graph
        Gs = self._simple_graph()
        defaults = [
            "degree",
            "degree_centrality",
            "betweenness",
            "closeness",
            "eigenvector",
            "clustering",
            "k_core",
            "pagerank",
        ]
        want = set(defaults if columns is None else columns)

        # Precompute metrics
        deg = dict(G.degree())
        deg_c = nx.degree_centrality(Gs)
        bet = nx.betweenness_centrality(Gs)
        clo = nx.closeness_centrality(Gs)
        clu = nx.clustering(Gs)
        try:
            eig = (
                nx.eigenvector_centrality(Gs, max_iter=1000)
                if nx.is_connected(Gs) and Gs.number_of_nodes() >= 2
                else {}
            )
        except Exception:
            eig = {}
        try:
            pr = nx.pagerank(Gs) if Gs.number_of_nodes() > 0 else {}
        except Exception:
            pr = {}
        try:
            core = nx.core_number(Gs) if Gs.number_of_nodes() > 0 else {}
        except Exception:
            core = {}

        rows = []
        for n, attrs in G.nodes(data=True):
            row: Dict[str, Any] = {"node": n}
            # Computed metrics
            if "degree" in want:
                row["degree"] = deg.get(n, math.nan)
            if "degree_centrality" in want:
                row["degree_centrality"] = deg_c.get(n, math.nan)
            if "betweenness" in want:
                row["betweenness"] = bet.get(n, math.nan)
            if "closeness" in want:
                row["closeness"] = clo.get(n, math.nan)
            if "eigenvector" in want:
                row["eigenvector"] = eig.get(n, math.nan)
            if "clustering" in want:
                row["clustering"] = clu.get(n, math.nan)
            if "k_core" in want:
                row["k_core"] = core.get(n, math.nan)
            if "pagerank" in want:
                row["pagerank"] = pr.get(n, math.nan)

            # Include all node attributes by default if columns is None,
            # or include only those explicitly requested that match existing attrs
            if columns is None:
                row.update(attrs)  # merge node attributes
            else:
                for k in columns:
                    if k not in defaults and k in attrs:
                        row[k] = attrs[k]

            rows.append(row)

        df = pd.DataFrame(rows).set_index("node")
        return df

    # ---------------------------------------------------------
    # 3) Edge-level DataFrame (rows = edges, columns = metrics)
    # ---------------------------------------------------------
    def edges_frame(self, columns: Optional[Iterable[str]] = None) -> pd.DataFrame:
        """
        Returns a DataFrame with one row per edge and selected metrics/attributes.
        Pass `columns` to select which fields to include (None = include all defaults + edge attributes).

        Default computed columns:
          - 'edge_betweenness','is_bridge'
        Always includes 'u','v' endpoint columns.
        """
        G = self.graph
        Gs = self._simple_graph()
        defaults = ["edge_betweenness", "is_bridge"]
        want = set(defaults if columns is None else columns)

        # Edge betweenness requires simple graph mapping (edge keys ignored)
        eb = {}
        try:
            eb = nx.edge_betweenness_centrality(Gs)
        except Exception:
            eb = {}

        # Bridges (only for undirected simple graphs)
        bridge_set = set()
        try:
            bridge_set = set(nx.bridges(Gs))
        except Exception:
            bridge_set = set()

        rows = []
        # iterate edges with attributes (support MultiGraph by collapsing to unique u-v)
        if isinstance(G, (nx.MultiGraph, nx.MultiDiGraph)):
            # For multigraph: aggregate attributes per (u, v) by first occurrence
            seen = set()
            for u, v, key, attrs in G.edges(keys=True, data=True):
                a, b = (u, v) if u <= v else (v, u)
                if (a, b) in seen:
                    continue
                seen.add((a, b))
                row: Dict[str, Any] = {"u": a, "v": b}
                if "edge_betweenness" in want:
                    row["edge_betweenness"] = eb.get((a, b), math.nan)
                if "is_bridge" in want:
                    row["is_bridge"] = (a, b) in bridge_set or (b, a) in bridge_set

                # include attributes
                if columns is None:
                    row.update(attrs)
                else:
                    for k in columns:
                        if k not in defaults and k in attrs:
                            row[k] = attrs[k]
                rows.append(row)
        else:
            for u, v, attrs in G.edges(data=True):
                a, b = (u, v) if u <= v else (v, u)
                row: Dict[str, Any] = {"u": a, "v": b}
                if "edge_betweenness" in want:
                    row["edge_betweenness"] = eb.get((a, b), math.nan)
                if "is_bridge" in want:
                    row["is_bridge"] = (a, b) in bridge_set or (b, a) in bridge_set

                if columns is None:
                    row.update(attrs)
                else:
                    for k in columns:
                        if k not in defaults and k in attrs:
                            row[k] = attrs[k]
                rows.append(row)

        df = pd.DataFrame(rows).set_index(["u", "v"])
        return df

    # * =========================================================
    # *                      PLOTS
    # * =========================================================
    def fig_degree_distribution(self, loglog_ccdf=True, title="Degree distribution"):
        G = self.graph
        deg = np.array([d for n, d in G.degree()])
        hist = np.bincount(deg)
        k_vals = np.arange(len(hist))
        pdf = hist / hist.sum()

        if loglog_ccdf:
            # CCDF: P(K>=k)
            ccdf = 1 - np.cumsum(pdf)
            fig = go.Figure()
            fig.add_scatter(x=k_vals[1:], y=ccdf[1:], mode="markers")
            fig.update_xaxes(type="log")
            fig.update_yaxes(type="log")
            fig.update_layout(
                title=dict(text=f"{title} (CCDF log-log)", x=0.5),
                xaxis_title="k",
                yaxis_title="P(K ≥ k)",
            )
            return fig
        else:
            fig = px.bar(x=k_vals, y=pdf, labels={"x": "k", "y": "P(K=k)"}, title=title)
            return fig

    def fig_degree_vs_betweenness(self, title="Degree vs Betweenness"):
        G = self.graph
        deg = dict(G.degree())
        btw = nx.betweenness_centrality(G, normalized=True)
        x = [deg[n] for n in G.nodes()]
        y = [btw[n] for n in G.nodes()]
        hover = [f"{n}<br>deg={deg[n]}<br>btw={btw[n]:.3f}" for n in G.nodes()]

        fig = go.Figure()
        fig.add_scatter(
            x=x,
            y=y,
            mode="markers+text",
            text=[str(n) for n in G.nodes()],
            textposition="top center",
            hovertext=hover,
            hoverinfo="text",
        )
        fig.update_layout(
            title=dict(text=title, x=0.5),
            xaxis_title="Degree k",
            yaxis_title="Betweenness centrality",
        )
        return fig

    def fig_adjacency_heatmap(self, title="Adjacency matrix"):
        G = self.graph
        nodes = list(G.nodes())
        A = nx.to_numpy_array(G, nodelist=nodes, dtype=float)
        fig = px.imshow(
            A,
            color_continuous_scale="Viridis",
            labels=dict(color="A[i,j]"),
            title=None,  # Eviti di mettere il titolo qui, lo imposti nel layout
        )
        fig.update_layout(
            title=dict(text=title, x=0.5, xanchor="center"),
            xaxis_title="node",
            yaxis_title="node",
        )
        fig.update_xaxes(
            tickmode="array",
            tickvals=list(range(len(nodes))),
            ticktext=[str(n) for n in nodes],
        )
        fig.update_yaxes(
            tickmode="array",
            tickvals=list(range(len(nodes))),
            ticktext=[str(n) for n in nodes],
        )
        return fig

    def fig_distance_heatmap(self, title="Shortest-path distance"):
        G = self.graph
        if not nx.is_connected(G):
            Gc = max(nx.connected_components(G), key=len)
            H = G.subgraph(Gc).copy()
        else:
            H = G

        nodes = list(H.nodes())
        dist = dict(nx.all_pairs_shortest_path_length(H))
        D = np.array([[dist[i][j] for j in nodes] for i in nodes], dtype=float)

        fig = px.imshow(
            D,
            color_continuous_scale="Plasma",
            labels=dict(color="dist(i,j)"),
            title=None,
        )
        fig.update_layout(
            title=dict(text=title, x=0.5, xanchor="center"),
            xaxis_title="node",
            yaxis_title="node",
        )
        fig.update_xaxes(
            tickmode="array",
            tickvals=list(range(len(nodes))),
            ticktext=[str(n) for n in nodes],
        )
        fig.update_yaxes(
            tickmode="array",
            tickvals=list(range(len(nodes))),
            ticktext=[str(n) for n in nodes],
        )
        return fig

    def normalize_sim_res(
        self, df: pd.DataFrame, sim_res: pd.DataFrame
    ) -> pd.DataFrame:
        import ast

        # prova a interpretare ogni nome colonna come tupla Python
        def parse_col(c):
            try:
                t = ast.literal_eval(c)
                if isinstance(t, tuple) and len(t) >= 2:
                    return t
            except Exception:
                pass
            # fallback: lascia stringa "semplice" (non dovrebbe servire qui)
            return (c,)

        cols = [parse_col(c) for c in df.columns]
        # uniforma a triple (tbl, col, idx) quando possibile
        cols = [(str(t[0]), str(t[1]), t[2]) if len(t) == 3 else t for t in cols]
        df.columns = pd.MultiIndex.from_tuples(cols)
        return df

    def build_digraph_from_row(
        self, row: pd.Series, weight_mode: Literal["impedance", "power"] = "impedance"
    ) -> nx.DiGraph:
        """
        TODO: pesare anche i trafo con impedenza reale in ohm, servono le basi in kV/MVA; si può aggiungere dopo.
        """

        Gd = nx.DiGraph()

        # --- BUS NODES ---
        for b in self.grid.bus.index:
            Gd.add_node(int(b), type="bus")

        # --- EDGES FROM LINES ---
        if len(self.grid.line):
            for idx, line in self.grid.line.iterrows():
                fb, tb = int(line.from_bus), int(line.to_bus)
                p_from = row.get(("res_line", "p_from_mw", idx), np.nan)
                p_to = row.get(("res_line", "p_to_mw", idx), np.nan)
                if np.isnan(p_from) or np.isnan(p_to):
                    continue

                if weight_mode == "impedance":
                    # stima semplice |Z| in ohm dalla nameplate
                    z_abs = float(line.length_km) * np.hypot(
                        line.r_ohm_per_km, line.x_ohm_per_km
                    )
                    w = max(z_abs, 1e-9)
                else:  # "power"
                    w = float(abs(p_from)) if p_from >= 0 else float(abs(p_to))

                if p_from >= 0:
                    Gd.add_edge(
                        fb,
                        tb,
                        weight=w,
                        type="line",
                        P=float(abs(p_from)),
                        idx=int(idx),
                    )
                else:
                    Gd.add_edge(
                        tb, fb, weight=w, type="line", P=float(abs(p_to)), idx=int(idx)
                    )

        # --- trasformatori (usa |P| come peso di default) ---
        if len(self.grid.trafo):
            for idx, trafo in self.grid.trafo.iterrows():
                hv, lv = int(trafo.hv_bus), int(trafo.lv_bus)
                p_hv = row.get(("res_trafo", "p_hv_mw", idx), np.nan)
                p_lv = row.get(("res_trafo", "p_lv_mw", idx), np.nan)
                if np.isnan(p_hv) or np.isnan(p_lv):
                    continue

                w = (
                    float(abs(p_hv)) if weight_mode == "power" else 1.0
                )  # 1.0 = placeholder se non calcoli |Z| in ohm
                if p_hv >= 0:
                    Gd.add_edge(
                        hv, lv, weight=w, type="trafo", P=float(abs(p_hv)), idx=int(idx)
                    )
                else:
                    Gd.add_edge(
                        lv, hv, weight=w, type="trafo", P=float(abs(p_lv)), idx=int(idx)
                    )

        return Gd

    def physical_cna_metrics(self, Gd: nx.DiGraph) -> dict:
        if Gd.number_of_nodes() == 0:
            return {}

        # degree direzionale
        avg_in = (
            float(np.mean([d for _, d in Gd.in_degree()]))
            if Gd.number_of_nodes()
            else 0.0
        )
        avg_out = (
            float(np.mean([d for _, d in Gd.out_degree()]))
            if Gd.number_of_nodes()
            else 0.0
        )

        # betweenness pesata (su grafo diretto)
        bw = nx.betweenness_centrality(Gd, weight="weight")
        avg_bw = float(np.mean(list(bw.values()))) if bw else 0.0

        # PageRank pesato
        pr = nx.pagerank(Gd, weight="weight")
        avg_pr = float(np.mean(list(pr.values()))) if pr else 0.0

        # efficienza "topologica" (non pesata) sul non orientato
        eff_u = nx.global_efficiency(Gd.to_undirected())

        return dict(
            n_nodes=Gd.number_of_nodes(),
            n_edges=Gd.number_of_edges(),
            avg_in_degree=avg_in,
            avg_out_degree=avg_out,
            avg_weighted_betweenness=avg_bw,
            avg_pagerank=avg_pr,
            global_efficiency_unweighted=eff_u,
        )

    def physical_cna_from_df(
        self, df: pd.DataFrame, weight_mode="impedance"
    ) -> pd.DataFrame:
        rows = []
        for t, row in df.iterrows():
            Gd = self.build_digraph_from_row(row, weight_mode=weight_mode)
            m = self.physical_cna_metrics(Gd)
            m["time"] = t
            rows.append(m)
        out = pd.DataFrame(rows).set_index("time")
        return out

    def fig_physical_metrics_over_time(
        self, df: pd.DataFrame, title="Functional CNA metrics"
    ):
        import plotly.express as px

        keep = [
            c
            for c in [
                "avg_weighted_betweenness",
                "avg_pagerank",
                "avg_in_degree",
                "avg_out_degree",
                "global_efficiency_unweighted",
                "n_edges",
            ]
            if c in df.columns
        ]
        mdf = (
            df[keep]
            .reset_index()
            .melt(id_vars="time", var_name="metric", value_name="value")
        )
        fig = px.line(
            mdf, x="time", y="value", color="metric", markers=True, title=title
        )
        fig.update_layout(title=dict(x=0.5, xanchor="center"), legend_title="Metric")
        return fig
