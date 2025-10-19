from typing import Optional, Iterable, List, Dict, Any
import math
import networkx as nx
import pandas as pd
from pandapower import pandapowerNet
import pandapower.topology as top
from tools.logger import get_logger


class NetworkAnalyser:
    """
    Utility class to load and analyze network properties

    Attributes:
        data (Optional[pd.DataFrame]): Loaded network simulation results (indexed by timestamp).
        network (Optional[str]): Placeholder for network metadata (not yet implemented).

    Methods:
        graph_exploration: returns a pandas.DataFrame with "nodes", "edges"
    """

    # * =========================================================
    # *                      LIFECYCLE
    # * =========================================================
    def __init__(self, grid: pandapowerNet, respect_switch: bool = True) -> None:
        """
        Load network simulation results from `network_simulation.csv` exported by `NetworkSimulationResults`.

        Args:
            subfolder (Path): Folder containing the `network_simulation.csv` file.
        """
        self.logger = get_logger("pvapp")

        if not (grid is not None and isinstance(grid, pandapowerNet)):
            self.logger.error(
                f"[NetworkAnalyser] self.grid must be pandapowerNet instead of {type(grid).__name__}"
            )
            raise TypeError
        self.grid: nx.Graph = grid
        self.graph: Optional[nx.Graph] = top.create_nxgraph(
            self.grid, respect_switches=respect_switch
        )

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
