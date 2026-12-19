"""Split a drawn boundary into service areas by clustering the customers in it.

Pure (no DB), so it tests without fixtures. `partition` is the entry point:

  1. Every distinct customer location gets a Voronoi cell, clipped to the
     boundary. All cells come from ONE diagram, so neighbouring cells share
     their edges vertex-for-vertex: any grouping of cells covers the boundary
     exactly, with no gaps and no overlaps.
  2. balanced_kmeans picks which customers belong together: k-means, then a
     capacity-aware reassignment toward [min_size, max_size] per cluster.
  3. That grouping is repaired on the graph of touching cells. k-means makes
     clusters, not regions: a cluster's cells need not touch, and dissolving
     them gave areas in pieces. Fixing that AFTER dissolving moved the stray
     pieces' customers and broke the size limits in over half the runs on
     clumpy data (measured: 33 of 60). So contiguity and size are fixed
     together here, by moving single border cells between touching clusters
     — never a move that would split the cluster it leaves.
  4. Each cluster's cells dissolve into its area.

Clustering and the Voronoi diagram run in metres (a local azimuthal-equidistant
projection centred on the boundary): in degrees a step east is shorter than a
step north away from the equator, so k-means would stretch clusters
north-south. Clipping and dissolving run in lon/lat, against the boundary
exactly as drawn: a straight edge in one projection is a slight curve in the
other, and clipping in metres left areas up to a metre off the drawn line.

A stored service area is a single POLYGON with no holes (the column type, and
every web map parses only the outer ring). Step 3 guarantees one piece; if one
area still completely surrounds another, it absorbs it and `warnings` says so.
"""
from collections import Counter, deque
from dataclasses import dataclass, field
from math import ceil
from typing import Dict, List, Optional, Sequence, Set, Tuple

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import MultiPoint, Polygon
from sklearn.cluster import KMeans

from app.entrypoint.routes.common.errors import BadRequestError

# Customers closer than this (metres) are one location to the Voronoi diagram:
# two shops in the same building would otherwise need a cell each, and the
# diagram is undefined for coincident points.
SAME_LOCATION_M = 0.01

# Cells are compared in lon/lat. A border shorter than this (degrees) is a
# touch at a corner, not a shared edge; the hole test allows the same slack.
MIN_SHARED_BORDER_DEG = 1e-9
HOLE_TOLERANCE_DEG = 1e-9

# Safety caps on the repair loops; each balance move strictly reduces how far
# the sizes are outside the limits, so these are only reached on a bug.
MAX_BALANCE_MOVES_PER_CELL = 4
MAX_REPAIR_ROUNDS = 25


@dataclass
class ClusterSettings:
    k: Optional[int]
    min_size: Optional[int]
    max_size: Optional[int]
    seed: int = 0


@dataclass
class TiledArea:
    polygon: Polygon  # WGS84, lon/lat
    point_indexes: List[int]  # indexes into the input points inside this area


@dataclass
class TilingResult:
    areas: List[TiledArea]
    # codes, translated by the client: merged_enclosed, location_over_max
    warnings: List[str] = field(default_factory=list)


# --- k ----------------------------------------------------------------------

def resolve_k(n: int, settings: ClusterSettings) -> int:
    """The number of clusters, checked against the size limits.

    k may be left blank when max_size is set: then it is the fewest clusters
    that keep every cluster at or under max_size.
    """
    lo, hi = settings.min_size, settings.max_size
    if n == 0:
        raise BadRequestError("No customers with a location fall inside the drawn boundary")
    if settings.k is None:
        if hi is None:
            raise BadRequestError("Set the number of areas, or a maximum per area")
        k = ceil(n / hi)
    else:
        k = settings.k
    if k > n:
        raise BadRequestError(f"Cannot make {k} areas from {n} customers")
    if lo is not None and k * lo > n:
        raise BadRequestError(
            f"{k} areas of at least {lo} customers need {k * lo} customers; "
            f"the boundary holds {n}"
        )
    if hi is not None and k * hi < n:
        raise BadRequestError(
            f"{k} areas of at most {hi} customers hold only {k * hi}; "
            f"the boundary holds {n}"
        )
    return k


# --- projection ---------------------------------------------------------------

def _local_transformers(boundary: Polygon) -> Tuple[Transformer, Transformer]:
    c = boundary.centroid
    local = CRS.from_proj4(f"+proj=aeqd +lat_0={c.y} +lon_0={c.x} +datum=WGS84 +units=m")
    fwd = Transformer.from_crs("EPSG:4326", local, always_xy=True)
    inv = Transformer.from_crs(local, "EPSG:4326", always_xy=True)
    return fwd, inv


def _apply(transformer: Transformer, geom):
    def fn(coords):
        x, y = transformer.transform(coords[:, 0], coords[:, 1])
        return np.column_stack([x, y])
    return shapely.transform(geom, fn)


def project_points(boundary: Polygon, lonlat: Sequence[Tuple[float, float]]) -> np.ndarray:
    fwd, _ = _local_transformers(boundary)
    arr = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    x, y = fwd.transform(arr[:, 0], arr[:, 1])
    return np.column_stack([x, y])


# --- clustering ----------------------------------------------------------------

def _capacity_assign(d: np.ndarray, lo: int, hi: int) -> np.ndarray:
    """Assign each point to a cluster within [lo, hi] per cluster.

    Greedy by regret: the points that lose the most by missing their nearest
    cluster choose first, each taking the nearest cluster with room. Clusters
    left under `lo` then pull the cheapest points from clusters that can spare
    one. Not optimal, but deterministic and O(n·k) per pass; the graph repair
    afterwards does the fine balancing.
    """
    n, k = d.shape
    order = np.argsort(d, axis=1, kind="stable")
    rows = np.arange(n)
    best = d[rows, order[:, 0]]
    second = d[rows, order[:, 1]] if k > 1 else best
    labels = np.full(n, -1, dtype=int)
    sizes = np.zeros(k, dtype=int)
    for i in np.argsort(-(second - best), kind="stable"):
        for j in order[i]:
            if sizes[j] < hi:
                labels[i] = j
                sizes[j] += 1
                break

    while (sizes < lo).any():
        target = int(np.argmin(sizes))
        cost = d[:, target] - d[rows, labels]
        cost[(sizes[labels] <= lo) | (labels == target)] = np.inf
        i = int(np.argmin(cost))
        if not np.isfinite(cost[i]):  # unreachable when k*lo <= n; guards a hang
            raise BadRequestError("Could not satisfy the minimum per area")
        sizes[labels[i]] -= 1
        labels[i] = target
        sizes[target] += 1
    return labels


def balanced_kmeans(xy: np.ndarray, k: int, min_size: Optional[int], max_size: Optional[int],
                    seed: int = 0, max_iter: int = 50) -> np.ndarray:
    """Cluster labels (0..k-1) for points in metres, sizes within the limits."""
    n = len(xy)
    if k == 1:
        return np.zeros(n, dtype=int)
    km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(xy)
    labels = km.labels_.astype(int)
    if min_size is None and max_size is None:
        return labels
    lo, hi = min_size or 0, max_size or n
    centers = km.cluster_centers_
    new = labels
    for _ in range(max_iter):
        d = ((xy[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new = _capacity_assign(d, lo, hi)
        centers = np.array([
            xy[new == j].mean(axis=0) if (new == j).any() else centers[j]
            for j in range(k)
        ])
        if np.array_equal(new, labels):
            break
        labels = new
    return new


# --- cells ------------------------------------------------------------------------

def _parts(geom) -> List[Polygon]:
    if geom.is_empty:
        return []
    if geom.geom_type == "Polygon":
        return [geom]
    return [g for g in getattr(geom, "geoms", []) if g.geom_type == "Polygon" and not g.is_empty]


def _polygonal(geom):
    """Drop the zero-area lines and points an intersection can leave behind."""
    parts = _parts(geom)
    if not parts:
        return Polygon()
    return parts[0] if len(parts) == 1 else shapely.union_all(parts)


def _shared_border(a, b) -> float:
    return a.boundary.intersection(b.boundary).length


@dataclass
class _Cells:
    """The graph the repair works on. A node is one piece of a clipped Voronoi
    cell: a concave boundary can cut a cell in two, and the piece without the
    customer in it is a node of its own with weight 0, free to join whichever
    cluster keeps things connected."""
    polygons: List[Polygon]  # lon/lat
    xy: np.ndarray  # a representative point per node, metres
    weight: np.ndarray  # customers in the node
    owner_site: List[int]  # the site whose cell the node is a piece of
    site_node: List[int]  # the node holding each site's customers
    point_site: np.ndarray  # the site of each input point
    adj: List[Set[int]]


def _build_cells(boundary: Polygon, lonlat: Sequence[Tuple[float, float]], xy: np.ndarray) -> _Cells:
    fwd, inv = _local_transformers(boundary)

    site_of: Dict[Tuple[int, int], int] = {}
    site_xy: List[Tuple[float, float]] = []
    site_lonlat: List[Tuple[float, float]] = []
    point_site = np.empty(len(xy), dtype=int)
    for i, (x, y) in enumerate(xy):
        key = (round(x / SAME_LOCATION_M), round(y / SAME_LOCATION_M))
        if key not in site_of:
            site_of[key] = len(site_xy)
            site_xy.append((x, y))
            site_lonlat.append(tuple(lonlat[i]))
        point_site[i] = site_of[key]
    site_weight = np.bincount(point_site, minlength=len(site_xy))

    if len(site_xy) == 1:
        site_cells = [boundary]
    else:
        b_m = _apply(fwd, boundary)
        minx, miny, maxx, maxy = b_m.bounds
        # extended past the boundary so the cells still cover it once
        # reprojected; shared vertices reproject identically, so neighbours
        # still meet edge to edge
        margin = max(maxx - minx, maxy - miny) * 0.1 + 100
        diagram = shapely.voronoi_polygons(
            MultiPoint(site_xy), extend_to=b_m.buffer(margin), ordered=True)
        site_cells = [
            _polygonal(shapely.intersection(_apply(inv, cell), boundary))
            for cell in diagram.geoms
        ]

    polygons: List[Polygon] = []
    node_xy: List[Tuple[float, float]] = []
    weight: List[int] = []
    owner_site: List[int] = []
    site_node: List[int] = []
    for s, cell in enumerate(site_cells):
        pieces = _parts(cell)
        site_pt = shapely.Point(site_lonlat[s])
        # the piece holding the customer first; the site may sit exactly on
        # the boundary, so fall back to the nearest piece
        pieces.sort(key=lambda p: (not p.covers(site_pt), p.distance(site_pt)))
        for j, piece in enumerate(pieces):
            if j == 0:
                site_node.append(len(polygons))
                node_xy.append(site_xy[s])
                weight.append(int(site_weight[s]))
            else:
                rp = piece.representative_point()
                node_xy.append(tuple(project_points(boundary, [(rp.x, rp.y)])[0]))
                weight.append(0)
            polygons.append(piece)
            owner_site.append(s)
        if not pieces:  # a degenerate sliver; the customer still needs a node
            site_node.append(len(polygons))
            polygons.append(Polygon())
            node_xy.append(site_xy[s])
            weight.append(int(site_weight[s]))
            owner_site.append(s)

    adj: List[Set[int]] = [set() for _ in polygons]
    tree = shapely.STRtree(polygons)
    for i, poly in enumerate(polygons):
        if poly.is_empty:
            continue
        for j in tree.query(poly, predicate="intersects"):
            j = int(j)
            if j <= i or polygons[j].is_empty:
                continue
            if _shared_border(poly, polygons[j]) > MIN_SHARED_BORDER_DEG:
                adj[i].add(j)
                adj[j].add(i)

    return _Cells(polygons=polygons, xy=np.asarray(node_xy, dtype=float),
                  weight=np.asarray(weight, dtype=int), owner_site=owner_site,
                  site_node=site_node, point_site=point_site, adj=adj)


# --- graph repair -------------------------------------------------------------

def _components(nodes: Set[int], adj: List[Set[int]]) -> List[Set[int]]:
    seen: Set[int] = set()
    out = []
    for start in nodes:
        if start in seen:
            continue
        comp = {start}
        queue = deque([start])
        while queue:
            for nb in adj[queue.popleft()]:
                if nb in nodes and nb not in comp:
                    comp.add(nb)
                    queue.append(nb)
        seen |= comp
        out.append(comp)
    return out


def _still_connected_without(nodes: Set[int], s: int, adj: List[Set[int]]) -> bool:
    rest = nodes - {s}
    if not rest:
        return False  # never empty a cluster
    start = next(iter(rest))
    seen = {start}
    queue = deque([start])
    while queue:
        for nb in adj[queue.popleft()]:
            if nb in rest and nb not in seen:
                seen.add(nb)
                queue.append(nb)
    return len(seen) == len(rest)


class _Partition:
    def __init__(self, cells: _Cells, labels: np.ndarray, k: int):
        self.cells = cells
        self.labels = labels
        self.members: List[Set[int]] = [set(np.flatnonzero(labels == c)) for c in range(k)]
        self.sizes = np.array([cells.weight[list(m)].sum() if m else 0 for m in self.members])

    def move(self, node: int, to: int):
        frm = int(self.labels[node])
        self.members[frm].discard(node)
        self.members[to].add(node)
        self.labels[node] = to
        w = int(self.cells.weight[node])
        self.sizes[frm] -= w
        self.sizes[to] += w

    def centers(self) -> np.ndarray:
        out = []
        for m in self.members:
            idx = [i for i in m if self.cells.weight[i] > 0] or list(m)
            w = np.maximum(self.cells.weight[idx], 1)
            out.append((self.cells.xy[idx] * w[:, None]).sum(axis=0) / w.sum())
        return np.asarray(out)

    def neighbours(self, node: int) -> Set[int]:
        return {int(self.labels[nb]) for nb in self.cells.adj[node]}


def _make_contiguous(p: _Partition) -> bool:
    """Each cluster keeps its heaviest connected piece; every other piece joins
    the cluster it touches most."""
    changed = False
    for c in range(len(p.members)):
        comps = _components(p.members[c], p.cells.adj)
        if len(comps) <= 1:
            continue
        comps.sort(key=lambda comp: (p.cells.weight[list(comp)].sum(), len(comp)), reverse=True)
        for comp in comps[1:]:
            touches = Counter(
                int(p.labels[nb]) for i in comp for nb in p.cells.adj[i] if nb not in comp
            )
            touches.pop(c, None)
            if not touches:
                continue  # touches nothing else at all; it can only stay
            target = touches.most_common(1)[0][0]
            for i in comp:
                p.move(i, target)
            changed = True
    return changed


def _cluster_distances(p: _Partition, sources: Set[int]) -> Dict[int, int]:
    """Hops from each cluster to the nearest of `sources`, over touching clusters."""
    touching: List[Set[int]] = [set() for _ in p.members]
    for c, m in enumerate(p.members):
        for i in m:
            touching[c] |= {int(p.labels[nb]) for nb in p.cells.adj[i]}
        touching[c].discard(c)
    dist = {c: 0 for c in sources}
    queue = deque(sources)
    while queue:
        c = queue.popleft()
        for d in touching[c]:
            if d not in dist:
                dist[d] = dist[c] + 1
                queue.append(d)
    return dist


def _try_moves(p: _Partition, options, leaving_of) -> bool:
    """Make the cheapest move that keeps the cluster it leaves in one piece."""
    for _, node, to in sorted(options):
        frm = leaving_of(node)
        if p.labels[node] == frm and _still_connected_without(p.members[frm], node, p.cells.adj):
            p.move(node, to)
            return True
    return False


def _balance(p: _Partition, lo: int, hi: int) -> None:
    """Move single border cells until every cluster is inside [lo, hi].

    A cluster over `hi` gives a border cell to a touching cluster with room; a
    cluster under `lo` takes one from a touching cluster that can spare it. A
    move never splits the cluster it leaves. When every neighbour is full (or
    at the minimum), the cell goes to the neighbour one hop closer to a cluster
    that has room (or to spare), so the excess travels along a chain of areas.
    """
    INF = 10 ** 9
    budget = MAX_BALANCE_MOVES_PER_CELL * len(p.labels) + 10
    while budget > 0:
        budget -= 1
        over = [c for c in range(len(p.members)) if p.sizes[c] > hi]
        under = [c for c in range(len(p.members)) if p.sizes[c] < lo]
        if not over and not under:
            return
        centers = p.centers()

        def cost(node, to, frm):
            xy = p.cells.xy[node]
            return ((xy - centers[to]) ** 2).sum() - ((xy - centers[frm]) ** 2).sum()

        moved = False
        if over:
            room = _cluster_distances(p, {c for c in range(len(p.members)) if p.sizes[c] < hi})
            for c in sorted(over, key=lambda c: -p.sizes[c]):
                strict, relaxed = [], []
                for i in p.members[c]:
                    w = p.cells.weight[i]
                    if w == 0:
                        continue
                    for d in p.neighbours(i) - {c}:
                        if p.sizes[d] + w <= hi:
                            strict.append((cost(i, d, c), i, d))
                        elif room.get(d, INF) < room.get(c, INF):
                            relaxed.append((cost(i, d, c), i, d))
                leaving = lambda node, c=c: c
                if _try_moves(p, strict, leaving) or _try_moves(p, relaxed, leaving):
                    moved = True
                    break
        if not moved and under:
            spare = _cluster_distances(p, {c for c in range(len(p.members)) if p.sizes[c] > lo})
            for c in sorted(under, key=lambda c: p.sizes[c]):
                strict, relaxed = [], []
                for i in p.members[c]:
                    for nb in p.cells.adj[i]:
                        d = int(p.labels[nb])
                        w = p.cells.weight[nb]
                        if d == c or w == 0:
                            continue
                        if p.sizes[d] - w >= lo:
                            strict.append((cost(nb, c, d), nb, c))
                        elif spare.get(d, INF) < spare.get(c, INF):
                            relaxed.append((cost(nb, c, d), nb, c))
                leaving = lambda node: int(p.labels[node])
                if _try_moves(p, set(strict), leaving) or _try_moves(p, set(relaxed), leaving):
                    moved = True
                    break
        if not moved:
            return


# --- entry point ------------------------------------------------------------------

def partition(boundary: Polygon, lonlat: Sequence[Tuple[float, float]], k: int,
              min_size: Optional[int] = None, max_size: Optional[int] = None,
              seed: int = 0) -> TilingResult:
    """Areas that exactly cover `boundary`, one per cluster of `lonlat`.

    `lonlat` are customer locations inside the boundary. Each returned area is
    a single hole-free polygon listing the input point indexes it holds; sizes
    land inside [min_size, max_size] unless the layout makes that impossible
    (then `warnings` says so — the caller reports the actual counts).
    """
    xy = project_points(boundary, lonlat)
    labels = balanced_kmeans(xy, k, min_size, max_size, seed=seed)
    cells = _build_cells(boundary, lonlat, xy)
    warnings: List[str] = []

    # a site's customers stay together: label it by their majority
    votes: List[Counter] = [Counter() for _ in cells.site_node]
    for i, s in enumerate(cells.point_site):
        votes[s][int(labels[i])] += 1
    node_labels = np.empty(len(cells.polygons), dtype=int)
    for node, s in enumerate(cells.owner_site):
        node_labels[node] = votes[s].most_common(1)[0][0]

    p = _Partition(cells, node_labels, k)
    lo, hi = min_size or 0, max_size or len(lonlat)
    for _ in range(MAX_REPAIR_ROUNDS):
        contiguous_changed = _make_contiguous(p)
        _balance(p, lo, hi)
        if not contiguous_changed:
            break

    if cells.weight.max(initial=0) > hi:
        warnings.append("location_over_max")

    areas: Dict[int, object] = {
        c: _polygonal(shapely.union_all([cells.polygons[i] for i in m]))
        for c, m in enumerate(p.members) if m
    }
    members = {c: set(m) for c, m in enumerate(p.members) if m}

    # an area that surrounds another (a polygon with a hole) absorbs it
    for c in list(areas):
        geom = areas.get(c)
        if geom is None or geom.geom_type != "Polygon" or not geom.interiors:
            continue
        for ring in geom.interiors:
            hole = Polygon(ring).buffer(HOLE_TOLERANCE_DEG)
            for o in list(areas):
                if o != c and hole.covers(areas[o]):
                    areas[c] = shapely.union(areas[c], areas.pop(o))
                    members[c] |= members.pop(o)
                    warnings.append("merged_enclosed")

    out: List[TiledArea] = []
    node_area: Dict[int, int] = {}
    for c in sorted(areas):
        geom = areas[c]
        if geom.geom_type != "Polygon" or geom.interiors:
            raise BadRequestError(
                "Could not shape the clusters into single areas; try other settings or shuffle"
            )
        for node in members[c]:
            node_area[node] = len(out)
        out.append(TiledArea(polygon=geom, point_indexes=[]))
    for i, s in enumerate(cells.point_site):
        out[node_area[cells.site_node[s]]].point_indexes.append(i)

    return TilingResult(areas=out, warnings=warnings)
