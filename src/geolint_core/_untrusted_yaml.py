from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import yaml
from yaml.composer import ComposerError
from yaml.constructor import ConstructorError, SafeConstructor
from yaml.events import (
    AliasEvent,
    CollectionEndEvent,
    DocumentStartEvent,
    Event,
    MappingStartEvent,
    NodeEvent,
    ScalarEvent,
    SequenceStartEvent,
)
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode
from yaml.resolver import Resolver

from geolint_core._contract_validation_failure import _MappingKey, _SourcePath

# Explicit defensive limits guarding against memory exhaustion from untrusted contracts.
SOURCE_BYTE_LIMIT = 1_048_576
NODE_LIMIT = 20_000
DEPTH_LIMIT = 32
SCALAR_BYTE_LIMIT = 524_288
MAPPING_KEY_BYTE_LIMIT = 256

_MAPPING_TAG = "tag:yaml.org,2002:map"
_SEQUENCE_TAG = "tag:yaml.org,2002:seq"
_TEXT_TAG = "tag:yaml.org,2002:str"
_SCALAR_CONSTRUCTORS = {
    _TEXT_TAG: SafeConstructor.construct_yaml_str,
    "tag:yaml.org,2002:int": SafeConstructor.construct_yaml_int,
    "tag:yaml.org,2002:float": SafeConstructor.construct_yaml_float,
    "tag:yaml.org,2002:null": SafeConstructor.construct_yaml_null,
}
ALLOWED_NODE_TAGS = {_MAPPING_TAG, _SEQUENCE_TAG, *_SCALAR_CONSTRUCTORS}

# These stop loading before the contract schema runs. Every other structural diagnostic is
# reported together with the contract's own diagnostics.
_STOPPING_CODES = frozenset(
    {
        "forbidden_yaml_alias",
        "forbidden_yaml_tag",
        "invalid_mapping_key",
        "malformed_yaml",
        "mapping_key_too_large",
        "multiple_documents",
    }
)

_RESOLVER = Resolver()
_CONSTRUCTOR = SafeConstructor()


@dataclass(frozen=True)
class _StructuralDiagnostic:
    code: str
    path: _SourcePath
    message: str


# Parser messages quote the source, so the diagnostic never repeats them.
_MALFORMED = _StructuralDiagnostic("malformed_yaml", (), "Validation Contract YAML is malformed.")


@dataclass(frozen=True)
class _YamlDocument:
    """Plain mappings, lists and scalars, with structural diagnostics that do not stop loading."""

    data: object
    diagnostics: tuple[_StructuralDiagnostic, ...]
    text: _SourceText


@dataclass(frozen=True)
class _YamlRejection:
    diagnostics: tuple[_StructuralDiagnostic, ...]
    text: _SourceText


@dataclass(slots=True)
class _FlatNode:
    kind: type[Node]
    tag: str
    value: str = ""
    # One past the index of this node's last descendant, so a walk can step over a subtree.
    end: int = 0
    alias_of: int | None = None


@dataclass
class _Stream:
    # Every node of the first document in event order, with resolved tags.
    nodes: list[_FlatNode] = field(default_factory=list)
    alias_diagnostics: list[_StructuralDiagnostic] = field(default_factory=list)
    document_count: int = 0
    parse_error: yaml.YAMLError | None = None
    # The first error PyYAML's composer would raise for these events.
    composer_error: ComposerError | None = None


def read_untrusted_yaml(source: bytes) -> _YamlDocument | _YamlRejection:
    if len(source) > SOURCE_BYTE_LIMIT:
        return _YamlRejection(
            (
                _StructuralDiagnostic(
                    "source_too_large",
                    (),
                    "Validation Contract source exceeds the 1 MiB byte limit.",
                ),
            ),
            _SourceText([]),
        )
    try:
        text = source.decode("utf-8")
    except UnicodeDecodeError:
        return _YamlRejection(
            (
                _StructuralDiagnostic(
                    "invalid_utf8", (), "Validation Contract source must be UTF-8."
                ),
            ),
            _SourceText([]),
        )

    stream = _read_stream(text)
    source_text = _SourceText(stream.nodes)
    if stream.parse_error is not None:
        # Loading reported structural diagnostics from an event scan and then from composed
        # nodes, so a parser error appears twice. Keeping both keeps the diagnostics stable.
        return _YamlRejection((_MALFORMED, _MALFORMED), source_text)
    diagnostics = stream.alias_diagnostics
    if stream.composer_error is not None:
        return _YamlRejection((*diagnostics, _MALFORMED), source_text)
    if stream.document_count != 1:
        if stream.document_count > 1:
            diagnostics.append(
                _StructuralDiagnostic(
                    "multiple_documents",
                    (),
                    "Validation Contract source must contain exactly one YAML document.",
                )
            )
        return _YamlRejection(tuple(diagnostics), source_text)

    diagnostics.extend(_inspect(stream.nodes))
    if any(diagnostic.code in _STOPPING_CODES for diagnostic in diagnostics):
        return _YamlRejection(tuple(diagnostics), source_text)
    return _YamlDocument(_construct(stream.nodes, 0, depth=1), tuple(diagnostics), source_text)


class _SourceText:
    """Reads text scalars of the first document by source path, also when it was rejected."""

    def __init__(self, nodes: list[_FlatNode]) -> None:
        self._nodes = nodes
        # Collections read so far, so naming the paths of many diagnostics stays linear.
        self._items: dict[int, list[int]] = {}
        self._entries: dict[int, dict[str, int]] = {}

    def at(self, path: _SourcePath) -> str | None:
        index: int | None = 0 if self._nodes else None
        for segment in path:
            if index is None:
                break
            index = self._child(index, segment)
        if index is None:
            return None
        node = _target(self._nodes, index)
        return node.value if node.kind is ScalarNode and node.tag == _TEXT_TAG else None

    def _child(self, index: int, segment: str | int | _MappingKey) -> int | None:
        kind = _target(self._nodes, index).kind
        if isinstance(segment, int) and kind is SequenceNode:
            if index not in self._items:
                self._items[index] = list(_children(self._nodes, index))
            items = self._items[index]
            return items[segment] if segment < len(items) else None
        if isinstance(segment, str) and kind is MappingNode:
            if index not in self._entries:
                # As in construction, the last of duplicate keys holds the value.
                self._entries[index] = {
                    key.value: value
                    for key_index, value in _pairs(self._nodes, index)
                    if (key := _target(self._nodes, key_index)).kind is ScalarNode
                    and key.tag == _TEXT_TAG
                }
            return self._entries[index].get(segment)
        return None


def _read_stream(text: str) -> _Stream:
    # PyYAML parses events without recursion; only composing nodes from them recurses once
    # per nesting level. Reading events into a flat node table keeps every later walk
    # bounded by the limits instead of by the interpreter stack.
    stream = _Stream()
    # Later documents are read into a scratch table only to find composition errors.
    document_nodes = stream.nodes
    open_collections: list[int] = []
    anchors: dict[str, tuple[int, yaml.Mark]] = {}
    try:
        for event in yaml.parse(text):
            if isinstance(event, DocumentStartEvent):
                stream.document_count += 1
                if stream.document_count > 1:
                    document_nodes, open_collections, anchors = [], [], {}
            # Anchors and aliases are rejected from events, before anything expands them.
            if isinstance(event, AliasEvent):
                stream.alias_diagnostics.append(
                    _StructuralDiagnostic(
                        "forbidden_yaml_alias",
                        (),
                        "Validation Contract YAML must not use aliases.",
                    )
                )
            if isinstance(event, NodeEvent) and event.anchor is not None:
                stream.alias_diagnostics.append(
                    _StructuralDiagnostic(
                        "forbidden_yaml_alias",
                        (),
                        "Validation Contract YAML must not use anchors.",
                    )
                )
            if stream.composer_error is None:
                stream.composer_error = _compose(event, document_nodes, open_collections, anchors)
    except yaml.YAMLError as error:
        stream.parse_error = error
    return stream


def _compose(
    event: Event,
    nodes: list[_FlatNode],
    open_collections: list[int],
    anchors: dict[str, tuple[int, yaml.Mark]],
) -> ComposerError | None:
    """Add the event's node to the table, or return the error PyYAML's composer raises."""

    index = len(nodes)
    if isinstance(event, AliasEvent):
        if event.anchor not in anchors:
            return ComposerError(
                None, None, f"found undefined alias {event.anchor!r}", event.start_mark
            )
        alias_of = anchors[event.anchor][0]
        target = nodes[alias_of]
        nodes.append(_FlatNode(target.kind, target.tag, end=index + 1, alias_of=alias_of))
        return None
    if isinstance(event, CollectionEndEvent):
        nodes[open_collections.pop()].end = index
        return None
    if not isinstance(event, ScalarEvent | SequenceStartEvent | MappingStartEvent):
        return None

    if event.anchor is not None:
        if event.anchor in anchors:
            return ComposerError(
                f"found duplicate anchor {event.anchor!r}; first occurrence",
                anchors[event.anchor][1],
                "second occurrence",
                event.start_mark,
            )
        anchors[event.anchor] = (index, event.start_mark)
    kind: type[Node]
    if isinstance(event, ScalarEvent):
        kind, value = ScalarNode, event.value
    else:
        kind, value = (SequenceNode if isinstance(event, SequenceStartEvent) else MappingNode), None
        open_collections.append(index)
    tag = event.tag
    if tag is None or tag == "!":
        tag = _RESOLVER.resolve(kind, value, event.implicit)
    nodes.append(_FlatNode(kind, tag, value or "", end=index + 1))
    return None


def _resolved(nodes: list[_FlatNode], index: int) -> int:
    alias_of = nodes[index].alias_of
    return index if alias_of is None else alias_of


def _target(nodes: list[_FlatNode], index: int) -> _FlatNode:
    return nodes[_resolved(nodes, index)]


def _children(nodes: list[_FlatNode], index: int) -> Iterator[int]:
    index = _resolved(nodes, index)
    child = index + 1
    while child < nodes[index].end:
        yield child
        child = nodes[child].end


def _pairs(nodes: list[_FlatNode], index: int) -> list[tuple[int, int]]:
    children = list(_children(nodes, index))
    return list(zip(children[::2], children[1::2], strict=True))


def _inspect(nodes: list[_FlatNode]) -> list[_StructuralDiagnostic]:
    # A depth-first walk in document order that follows aliases into the anchored node,
    # exactly as a walk over composed nodes would, so a rejected document reports the same
    # diagnostics as before the gate.
    diagnostics: list[_StructuralDiagnostic] = []
    stack: list[tuple[int, _SourcePath, int]] = [(0, (), 1)]
    visited = 0
    while stack:
        index, path, depth = stack.pop()
        visited += 1
        if visited > NODE_LIMIT:
            diagnostics.append(
                _StructuralDiagnostic(
                    "too_many_nodes", (), "Validation Contract has too many nodes."
                )
            )
            return diagnostics
        if depth > DEPTH_LIMIT:
            diagnostics.append(
                _StructuralDiagnostic(
                    "container_depth_exceeded",
                    path,
                    "Validation Contract exceeds the maximum container depth.",
                )
            )
            continue
        node = _target(nodes, index)
        if node.tag not in ALLOWED_NODE_TAGS:
            diagnostics.append(
                _StructuralDiagnostic(
                    "forbidden_yaml_tag", path, "Validation Contract YAML uses a forbidden tag."
                )
            )
        if node.kind is ScalarNode:
            if len(node.value.encode("utf-8")) > SCALAR_BYTE_LIMIT:
                diagnostics.append(
                    _StructuralDiagnostic(
                        "scalar_too_large",
                        path,
                        "Validation Contract scalar exceeds the byte limit.",
                    )
                )
        elif node.kind is SequenceNode:
            for position, child in reversed(list(enumerate(_children(nodes, index)))):
                stack.append((child, (*path, position), depth + 1))
        else:
            diagnostics.extend(_inspect_mapping(nodes, index, path, depth, stack))
    return diagnostics


def _inspect_mapping(
    nodes: list[_FlatNode],
    index: int,
    path: _SourcePath,
    depth: int,
    stack: list[tuple[int, _SourcePath, int]],
) -> list[_StructuralDiagnostic]:
    diagnostics: list[_StructuralDiagnostic] = []
    seen_keys: set[str] = set()
    key_path = (*path, _MappingKey.KEY)
    for key_index, value_index in reversed(_pairs(nodes, index)):
        key = _target(nodes, key_index)
        stack.append((value_index, _mapping_child_path(path, key), depth + 1))
        stack.append((key_index, key_path, depth + 1))
        if key.tag != _TEXT_TAG:
            diagnostics.append(
                _StructuralDiagnostic(
                    "invalid_mapping_key",
                    key_path,
                    "Validation Contract mapping keys must be strings.",
                )
            )
            continue
        if len(key.value.encode("utf-8")) > MAPPING_KEY_BYTE_LIMIT:
            diagnostics.append(
                _StructuralDiagnostic(
                    "mapping_key_too_large",
                    key_path,
                    "Validation Contract mapping key exceeds the byte limit.",
                )
            )
        if key.value == "<<":
            diagnostics.append(
                _StructuralDiagnostic(
                    "forbidden_yaml_alias",
                    key_path,
                    "Validation Contract YAML must not use merge keys.",
                )
            )
        if key.value in seen_keys:
            diagnostics.append(
                _StructuralDiagnostic(
                    "duplicate_key",
                    _mapping_child_path(path, key),
                    "Validation Contract mappings must not contain duplicate keys.",
                )
            )
        seen_keys.add(key.value)
    return diagnostics


def _mapping_child_path(parent_path: _SourcePath, key: _FlatNode) -> _SourcePath:
    if key.kind is ScalarNode:
        return (*parent_path, key.value)
    return (*parent_path, _MappingKey.KEY)


def _construct(nodes: list[_FlatNode], index: int, *, depth: int) -> object:
    # Only documents without aliases reach construction, and recursion stops at the depth
    # limit. Nothing reads a subtree beyond it, and container_depth_exceeded already
    # rejects the contract, so that subtree is left out.
    if depth > DEPTH_LIMIT:
        return None
    node = nodes[index]
    expected_kind = {_MAPPING_TAG: MappingNode, _SEQUENCE_TAG: SequenceNode}.get(
        node.tag, ScalarNode
    )
    if node.kind is not expected_kind:
        # PyYAML's safe constructor fails here too, so such a contract stays a Technical
        # Failure.
        raise ConstructorError(
            None, None, f"expected a {expected_kind.id} node, but found {node.kind.id}"
        )
    if node.kind is ScalarNode:
        return _SCALAR_CONSTRUCTORS[node.tag](_CONSTRUCTOR, ScalarNode(node.tag, node.value))
    if node.kind is SequenceNode:
        return [_construct(nodes, child, depth=depth + 1) for child in _children(nodes, index)]
    return {
        _construct(nodes, key, depth=depth + 1): _construct(nodes, value, depth=depth + 1)
        for key, value in _pairs(nodes, index)
    }
