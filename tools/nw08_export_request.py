"""Dormant NW-58 Studio request policy; it opens and executes nothing.

The caller supplies the graph kind from its admitted graph and only *active*
request settings. A legacy Studio preferences mapping is not a request.
Neither this policy nor any returned value authenticates toolchain state,
admits paths, claims a lease, or proves that a graph can export. The future
controller must revalidate tools and seal its graph and applicable inputs
before passing the plan to a stock exporter inside the owned transaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ExportAction(Enum):
    PACKAGE = "package"
    EXE = "exe"


class GraphKind(Enum):
    SCENE = "scene"
    COMPOSITION = "composition"


class ExportRoute(Enum):
    # Names describe intended stock adapters, not callable entry points.
    SCENE_PACKAGE = "scene_compile_package"
    SCENE_EXE = "scene_specialized_export"
    COMPOSITION_PACKAGE = "composition_export_package"
    COMPOSITION_EXE = "composition_link_exe"


class ScoreRoute(Enum):
    SCENE_NO_SCORE = "scene_no_score"
    SCENE_EXTERNAL = "scene_external"
    COMPOSITION_OWNED = "composition_owned"


class DeveloperPreflight(Enum):
    """Presentation status from an external checker, never executable authority."""

    NOT_CHECKED = "not_checked"
    READY = "ready"
    PORTABLE_STUDIO = "portable_studio"
    MISSING = "missing"
    NOT_ACTIVATED = "not_activated"
    WRONG_VERSION = "wrong_version"
    WRONG_ARCHITECTURE = "wrong_architecture"
    UNVERIFIED_IDENTITY = "unverified_identity"


class RequestProblem(Enum):
    INVALID_ACTION = "invalid_action"
    INVALID_GRAPH_KIND = "invalid_graph_kind"
    INVALID_SETTINGS = "invalid_settings"
    UNSUPPORTED_SETTING = "unsupported_setting"
    INAPPLICABLE_SETTING = "inapplicable_setting"
    INVALID_SETTING = "invalid_setting"
    TEMPLATE_REQUIRED = "template_required"
    EXE_PREFLIGHT_REQUIRED = "exe_preflight_required"
    EXE_TOOLCHAIN_UNAVAILABLE = "exe_toolchain_unavailable"


class ExportRequestError(ValueError):
    def __init__(
        self, problem: RequestProblem, message: str, *, field: str | None = None,
        preflight: DeveloperPreflight | None = None,
    ):
        super().__init__(message)
        self.problem = problem
        self.field = field
        self.preflight = preflight


@dataclass(frozen=True)
class ExportIntent:
    """A settings snapshot only. File references are unopened request strings."""

    action: ExportAction
    graph_kind: GraphKind
    route: ExportRoute
    suffix: str
    optimization: str
    render_profile: str | None
    score_route: ScoreRoute
    player_template: str | None
    audio_song_path: str | None
    # None means no explicit override. Stock adapter defaults and actual budget
    # enforcement belong to route execution, not this request policy.
    byte_ceiling: int | None
    memory_budget: int | None


# Match nodewerkc's compile-package/export optimization choices and its
# composition-only --render-profile. The effective film default is set by
# nw05_export.export_film_composition. Do not import the toolchain/UI here.
_OPTIMIZATIONS = ("O0", "O1", "O2", "O3")
_RENDER_PROFILES = ("1080p", "1440p", "2160p")
_ROUTES = {
    (GraphKind.SCENE, ExportAction.PACKAGE): ExportRoute.SCENE_PACKAGE,
    (GraphKind.SCENE, ExportAction.EXE): ExportRoute.SCENE_EXE,
    (GraphKind.COMPOSITION, ExportAction.PACKAGE): ExportRoute.COMPOSITION_PACKAGE,
    (GraphKind.COMPOSITION, ExportAction.EXE): ExportRoute.COMPOSITION_EXE,
}
_FIELDS = (
    "optimization", "render_profile", "player_template", "audio_song_path",
    "byte_ceiling", "memory_budget",
)
_EXE_REMEDIES = {
    DeveloperPreflight.PORTABLE_STUDIO:
        "Open the project in checkout-backed Studio from the activated pinned x64 developer environment.",
    DeveloperPreflight.MISSING:
        "Use the supported developer checkout with all pinned x64 tools and SDK present, then rerun preflight.",
    DeveloperPreflight.NOT_ACTIVATED:
        "Start checkout-backed Studio from the activated pinned x64 developer environment.",
    DeveloperPreflight.WRONG_VERSION:
        "Select the repository-pinned versions in the developer environment and rerun preflight.",
    DeveloperPreflight.WRONG_ARCHITECTURE:
        "Select the pinned x64 developer tools and SDK, then rerun preflight.",
    DeveloperPreflight.UNVERIFIED_IDENTITY:
        "Use the verified checkout-backed tools and rerun preflight; a matching tool name is insufficient.",
}


def _choice(settings, field, choices, default):
    value = settings.get(field, default)
    if type(value) is not str or value not in choices:
        raise ExportRequestError(
            RequestProblem.INVALID_SETTING,
            f"Choose a supported {field}: {', '.join(choices)}.", field=field,
        )
    return value


def _reference(settings, field):
    if field not in settings:
        return None
    value = settings[field]
    if type(value) is not str or not value.strip() or "\0" in value:
        raise ExportRequestError(
            RequestProblem.INVALID_SETTING, f"Select a nonempty {field}.", field=field,
        )
    return value


def _budget(settings, field):
    value = settings.get(field)
    if value is not None and (type(value) is not int or not 1 <= value <= 2**63 - 1):
        raise ExportRequestError(
            RequestProblem.INVALID_SETTING,
            f"{field} must be a positive signed 64-bit byte count.", field=field,
        )
    return value


def _require_developer_preflight(status: DeveloperPreflight | None) -> None:
    if status is DeveloperPreflight.READY:
        return
    if type(status) is not DeveloperPreflight or status is DeveloperPreflight.NOT_CHECKED:
        raise ExportRequestError(
            RequestProblem.EXE_PREFLIGHT_REQUIRED,
            "Check the pinned x64 developer toolchain in checkout-backed Studio before EXE export.",
        )
    raise ExportRequestError(
        RequestProblem.EXE_TOOLCHAIN_UNAVAILABLE,
        f"EXE export is unavailable. {_EXE_REMEDIES[status]}",
        preflight=status,
    )


def plan_export(
    action: ExportAction, graph_kind: GraphKind, settings: dict[str, object] | None = None,
    *, developer_preflight: DeveloperPreflight | None = None,
) -> ExportIntent:
    """Validate an explicit action without inspecting the filesystem or environment.

    Composition always retains its linked score. Scene Package uses the
    production package compiler, not the template-based exporter or private
    host preview. Since compile-package has no external-song option, a
    requested song for this route is rejected, never silently dropped.
    Scene EXE uses the stock specialized route and requires a template hint.
    Neither scene route adds a score unless Scene EXE requests an external one.
    Composition EXE supplies its own player, so no scene template is allowed.
    """
    if type(action) is not ExportAction:
        raise ExportRequestError(RequestProblem.INVALID_ACTION, "Choose Package or EXE explicitly.")
    if type(graph_kind) is not GraphKind:
        raise ExportRequestError(RequestProblem.INVALID_GRAPH_KIND, "Identify the graph as scene or composition.")
    if settings is not None and type(settings) is not dict:
        raise ExportRequestError(RequestProblem.INVALID_SETTINGS, "Supply active export settings as a dictionary.")
    values = {} if settings is None else settings.copy()
    if any(type(key) is not str or key not in _FIELDS for key in values):
        raise ExportRequestError(
            RequestProblem.UNSUPPORTED_SETTING,
            "Supply only supported active export settings, not legacy preferences or compiler controls.",
        )

    composition = graph_kind is GraphKind.COMPOSITION
    executable = action is ExportAction.EXE
    if executable:
        _require_developer_preflight(developer_preflight)
    exclusions = (
        {
            "player_template": "A composition uses its own player, not a scene player template.",
            "audio_song_path": "A composition keeps its linked score; a song override or silence is not supported.",
            "memory_budget": "A composition does not accept a stand-alone memory budget override.",
        } if composition else {"render_profile": "A scene uses authored dimensions, not a composition render profile."}
    )
    if not composition:
        if executable:
            # export_graph suppresses this setting for a reachable nw.shader.film.
            # This route-only policy cannot promise enforcement for a scene.
            exclusions["byte_ceiling"] = "Scene EXE cannot guarantee enforcement of an explicit byte ceiling."
        else:
            exclusions.update({
                "player_template": "Scene Package does not use a player template.",
                "audio_song_path": "Scene Package cannot apply an external song; use the supported Scene EXE route instead.",
            })
    for name in _FIELDS:
        if name in values and name in exclusions:
            raise ExportRequestError(RequestProblem.INAPPLICABLE_SETTING, exclusions[name], field=name)

    optimization = _choice(values, "optimization", _OPTIMIZATIONS, "O2")
    render_profile = _choice(values, "render_profile", _RENDER_PROFILES, "1080p") if composition else None
    player_template = _reference(values, "player_template")
    song = _reference(values, "audio_song_path")
    if executable and not composition and player_template is None:
        raise ExportRequestError(
            RequestProblem.TEMPLATE_REQUIRED, "Select a configured scene player template for EXE.",
            field="player_template",
        )
    score_route = ScoreRoute.COMPOSITION_OWNED if composition else (
        ScoreRoute.SCENE_EXTERNAL if song is not None else ScoreRoute.SCENE_NO_SCORE
    )
    return ExportIntent(
        action=action, graph_kind=graph_kind, route=_ROUTES[(graph_kind, action)],
        suffix=".exe" if executable else ".nwp", optimization=optimization,
        render_profile=render_profile, score_route=score_route, player_template=player_template,
        audio_song_path=song, byte_ceiling=_budget(values, "byte_ceiling"),
        memory_budget=_budget(values, "memory_budget"),
    )
