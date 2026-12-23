"""Finite source reservations for whole films opting into Render11/RPT7.

Legacy quotas are restrictions of this mixed mode, not proven output maxima
of older emitters. Non-RPT7 films retain their existing admission. A complete
reservation precedes the first child preparation; actual role strings must
fit before global append. Source sharing never discounts an owned role.
"""

from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from hashlib import sha256

from film_glare_wire import Glare
import nw03_compiler as compiler

MIB = 1024 * 1024
MASTER_SOURCE_LIMIT = 16 * MIB
MASTER_ROLE_LIMIT = 4096
TRANSIENT_CHILD_LIMIT = 8 * MIB
LEGACY_RASTER_QUOTA = (MIB, 256)
PLAIN_V1_LIMIT = 896 * 1024
LEGACY_SDF_QUOTA = (256 * 1024, 32)
COMPOSITOR_QUOTA = (64 * 1024, 1)


def require(condition, message):
    if not condition:
        raise compiler.CompilerError("mixed RPT7 source catalog: " + message)


def is_hierarchy(document):
    return any(node.operator_id == "nw.render.raster_passes" and node.version == "11.0.0"
               for node in document.nodes.values())


@dataclass(frozen=True)
class Reservation:
    identity: int
    family: str
    source_sha256: str
    source_bytes: int
    roles: int
    occurrences: tuple


@dataclass(frozen=True)
class SourceCatalog:
    clips: tuple
    glare: Glare | None = None


@dataclass(frozen=True)
class SourceEntry:
    graph: str | bytes


def scan_sources(names, inspect_peer, extent, *, glare=None):
    """Plan before composition admission can call any raster reader.

    Saved nwgraphs are parsed as operator records only. Production manifests
    belong to the legacy SDF importer, so their fixed occurrence quota needs
    no scene/geometry import. The normal composition reader still performs
    all subsequent semantic admission against these same captured bytes.
    """
    from nw06_export import RENDER_OPERATORS

    inspected, clips, raster = {}, [], {}
    for ordinal, name in enumerate(names):
        if name not in inspected:
            suffix = ".nwgraph" if name.endswith(".nwgraph") else ".production.json"
            data = inspect_peer(name, suffix)
            # The legacy JSON reader owns manifest decoding. Its fixed quota
            # only needs the original bytes, including any supported JSON BOM.
            text = data
            child = None
            if suffix == ".nwgraph":
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError as exc:
                    raise ValueError(f"invalid linked film graph {name}: {exc}") from exc
                child, diagnostics = compiler.parse_graph_text(text, source_name=name, _defer_source_admission=True)
                if child is None or diagnostics:
                    reason = diagnostics[0]["message"] if diagnostics else "invalid document"
                    raise ValueError(f"invalid linked film graph {name}: {reason}")
            inspected[name] = text, child
        text, child = inspected[name]
        clips.append(SourceEntry(text))
        if child is not None and any(node.operator_id in RENDER_OPERATORS for node in child.nodes.values()):
            raster[ordinal] = child
    return make_plan(SourceCatalog(tuple(clips), glare), raster, extent)


@dataclass
class CatalogPlan:
    extent: tuple
    rows: tuple
    owners: dict
    accepted: dict = field(default_factory=dict)
    constructions: dict = field(default_factory=dict)
    active: int | None = None

    @property
    def reserved_bytes(self):
        return sum(row.source_bytes for row in self.rows)

    @property
    def reserved_roles(self):
        return sum(row.roles for row in self.rows)

    @property
    def actual_bytes(self):
        return sum(row["source_bytes"] for row in self.accepted.values())

    @property
    def actual_roles(self):
        return sum(row["roles"] for row in self.accepted.values())

    def reservation(self, ordinal):
        return self.rows[self.owners[ordinal]]

    @contextmanager
    def preparing(self, ordinal):
        row = self.reservation(ordinal)
        require(self.active is None and row.identity not in self.accepted
                and row.identity not in self.constructions, "an owned bank may be prepared only once")
        self._require_preparation(row)
        self.active = row.identity
        prefix = self.actual_bytes
        try:
            with compiler.generated_source_budget(TRANSIENT_CHILD_LIMIT, row.family) as budget:
                yield
            self.constructions[row.identity] = dict(source_bytes=budget["bytes"], roles=budget["roles"],
                                                     retained_prefix_bytes=prefix)
        finally:
            self.active = None

    def _require_preparation(self, row):
        require(self.reserved_bytes <= MASTER_SOURCE_LIMIT and self.reserved_roles <= MASTER_ROLE_LIMIT,
                "the complete reservation must fit before preparation")

    def accept(self, ordinal, roles):
        """Admit every owned final role before its caller appends globally."""
        row = self.reservation(ordinal)
        require(row.identity in self.constructions and row.identity not in self.accepted,
                "a source bank needs one completed bounded preparation")
        count = len(roles)
        require(count <= row.roles, f"{row.family} has {count} roles above its {row.roles}-role quota")
        sizes = [compiler.generated_source_bytes(role.hlsl) for role in roles]
        total = sum(sizes)
        require(total <= TRANSIENT_CHILD_LIMIT, "active child exceeds the separate 8 MiB transient limit")
        require(total <= row.source_bytes,
                f"{row.family} has {total} source bytes above its {row.source_bytes}-byte reservation")
        require(self.actual_bytes+total <= MASTER_SOURCE_LIMIT and self.actual_roles+count <= MASTER_ROLE_LIMIT,
                "actual complete catalog exceeds the master cap")
        self.accepted[row.identity] = dict(roles=count, source_bytes=total, maximum_role_bytes=max(sizes, default=0))

    def reused(self, ordinal):
        require(self.reservation(ordinal).identity in self.accepted,
                "re-entry must reuse an already admitted owned bank")

    def finish(self, section_counts):
        require(len(self.accepted) == len(self.rows), "the complete reserved catalog was not received")
        require(all(count <= MASTER_ROLE_LIMIT for count in section_counts.values()),
                "actual linked section record count exceeds 4096")
        require(section_counts["SHDR"] == self.actual_roles, "role ownership differs from the complete catalog")
        return self.receipt(section_counts)

    def receipt(self, section_counts=None):
        return dict(version=1, extent=list(self.extent), master_source_limit=MASTER_SOURCE_LIMIT,
            master_role_limit=MASTER_ROLE_LIMIT, transient_child_source_limit=TRANSIENT_CHILD_LIMIT,
            reserved_source_bytes=self.reserved_bytes, reserved_roles=self.reserved_roles,
            actual_source_bytes=self.actual_bytes, actual_roles=self.actual_roles,
            retained_prefix_plus_active_source_bound=self.reserved_bytes+TRANSIENT_CHILD_LIMIT,
            # A source expression can exist while its GeneratedShader is being
            # constructed. Keep one inherited 8 MiB role allowance separate
            # from the retained-prefix/accepted-active accounting above.
            additional_inflight_role_allowance=TRANSIENT_CHILD_LIMIT,
            section_counts=section_counts,
            banks=[dict(identity=row.identity, family=row.family, source_sha256=row.source_sha256,
                        source_reservation=row.source_bytes, role_reservation=row.roles,
                        occurrences=list(row.occurrences), actual=self.accepted.get(row.identity),
                        construction=self.constructions.get(row.identity)) for row in self.rows])


class _RollingCatalogPlan(CatalogPlan):
    """Private typed route: global coarse preflight, then one live source bank."""
    __slots__=("_coarse", "_refined")

    def initialize(self):
        self._coarse=(self.reserved_bytes,self.reserved_roles)
        self._refined=set()

    def refine(self, ordinal, forecast):
        row=self.reservation(ordinal)
        require(self.active is None and row.family=="hierarchy_rpt7" and row.identity not in self._refined
                and row.identity not in self.constructions and 0<forecast["source_bytes"]<=row.source_bytes
                and 0<forecast["roles"]<=row.roles, "invalid typed active bank forecast")
        self.rows=tuple(replace(r,source_bytes=forecast["source_bytes"],roles=forecast["roles"])
                        if i==row.identity else r for i,r in enumerate(self.rows))
        self._refined.add(row.identity)

    def _require_preparation(self, row):
        require(self.reserved_roles <= MASTER_ROLE_LIMIT and row.source_bytes <= TRANSIENT_CHILD_LIMIT,
                "rolling CAT needs finite role and active child reservations")
        require(self.actual_bytes + row.source_bytes <= MASTER_SOURCE_LIMIT,
                "rolling CAT bounded next bank exceeds retained headroom")

    def accept(self, ordinal, roles):
        from nw06_catalog_link_receipt import source_sequence
        signature=source_sequence(roles)
        super().accept(ordinal, roles)
        self.accepted[self.reservation(ordinal).identity]["source_sequence_sha256"]=signature

    def receipt(self, section_counts=None):
        value = super().receipt(section_counts)
        value.update(version=3, preflight_bank_ceiling_sum=self.reserved_bytes,
            coarse_bank_ceiling_sum=self._coarse[0], coarse_role_ceiling_sum=self._coarse[1],
            reserved_source_bytes=None,
            retained_prefix_plus_active_source_bound=MASTER_SOURCE_LIMIT+TRANSIENT_CHILD_LIMIT)
        return value


def make_plan(film, raster, extent):
    """Inspect the complete catalog, without refining cages or emitting HLSL."""
    return _make_plan(film, raster, extent, _typed=None)


def _make_plan(film, raster, extent, *, _typed):
    if not any(is_hierarchy(child) for child in raster.values()):
        return None
    from nw06_raster_hierarchy_scene import plan_scene

    from nw06_export import RENDER_OPERATORS

    rows, owners, bank_ids = [], {}, {}
    compact = set()
    fixed_bytes = 0
    for ordinal, clip in enumerate(film.clips):
        # Match the actual linker: raster A/B/A shares A once; each legacy SDF
        # occurrence keeps its own data/roles even when source bytes coincide.
        key = (clip.graph, tuple(extent)) if ordinal in raster else (ordinal,)
        if key in bank_ids:
            identity = bank_ids[key]
            row = rows[identity]
            rows[identity] = Reservation(row.identity, row.family, row.source_sha256,
                                          row.source_bytes, row.roles, (*row.occurrences, ordinal))
            owners[ordinal] = identity
            continue
        identity = len(rows)
        bank_ids[key] = owners[ordinal] = identity
        if ordinal not in raster:
            family, (size, count) = "legacy_sdf", LEGACY_SDF_QUOTA
        elif is_hierarchy(raster[ordinal]):
            # For the private option, each selected bank has the stock maximum
            # before reading any peer semantically; refine only its active row
            # with the actual typed forecast already computed by the reader.
            forecast = (plan_scene(raster[ordinal], extent) if _typed is None
                        else {"source_bytes": TRANSIENT_CHILD_LIMIT, "roles": 256})
            family, size, count = "hierarchy_rpt7", forecast["source_bytes"], forecast["roles"]
        else:
            family, (size, count) = "legacy_raster", LEGACY_RASTER_QUOTA
            roots = [n for n in raster[ordinal].nodes.values() if n.operator_id in RENDER_OPERATORS]
            if (len(roots) == 1 and roots[0].operator_id == "nw.render.raster_passes"
                    and roots[0].version == "1.0.0"):
                compact.add(identity)
        if _typed is None:
            source = clip.graph.encode("utf-8") if isinstance(clip.graph, str) else clip.graph
            digest = sha256(source).hexdigest()
        else:
            digest = _typed[ordinal].digest
        rows.append(Reservation(identity, family, digest, size, count, (ordinal,)))
        require(sum(row.roles for row in rows) <= MASTER_ROLE_LIMIT,
                "complete prospective role reservation exceeds 4096")
        # A partial catalog can only prove impossibility. Each distinct
        # eligible owner must retain at least one byte, even after sharing.
        if identity not in compact:
            fixed_bytes += size
        if _typed is None:
            require(fixed_bytes + len(compact) <= MASTER_SOURCE_LIMIT,
                    "complete prospective source reservation exceeds 16 MiB")
    if getattr(film, "glare", None) is not None:
        from nw20_whole_film import glare_source_reservation

        identity = len(rows)
        owners["glare"] = identity
        rows.append(Reservation(identity, "global_glare", "", *glare_source_reservation(extent), ()))
    identity = len(rows)
    owners["compositor"] = identity
    rows.append(Reservation(identity, "master_compositor", "", *COMPOSITOR_QUOTA, ()))
    # Preserve all previously admitted budgets. Only the complete catalog
    # (including glare and compositor) can opt into stricter per-bank caps.
    total = sum(row.source_bytes for row in rows)
    if _typed is None and total > MASTER_SOURCE_LIMIT and compact:
        fixed = total - len(compact) * LEGACY_RASTER_QUOTA[0]
        # Preserve the compact plan when it fits. Otherwise divide only the
        # residual among eligible owners, leaving fractional bytes unused.
        share = min(PLAIN_V1_LIMIT, (MASTER_SOURCE_LIMIT - fixed) // len(compact))
        require(share > 0, "complete linked source reservation exceeds 16 MiB")
        for index in compact:
            rows[index] = replace(rows[index], source_bytes=share)
    plan = (CatalogPlan if _typed is None else _RollingCatalogPlan)(tuple(extent), tuple(rows), owners)
    require(plan.reserved_roles <= MASTER_ROLE_LIMIT, "complete linked role reservation exceeds 4096")
    if _typed is None:
        require(plan.reserved_bytes <= MASTER_SOURCE_LIMIT, "complete linked source reservation exceeds 16 MiB")
    else:
        require(all(0 < row.source_bytes <= TRANSIENT_CHILD_LIMIT for row in rows),
                "rolling CAT requires every owned bank bounded before emission")
        plan.initialize()
    return plan
