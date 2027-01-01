"""Bounded XML text extraction and linear markup stripping helpers.

These helpers keep malformed or hostile sidecar metadata and subtitle text
linear in the input size.  They use only the standard library so local
metadata probes and search extraction do not add a runtime dependency.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from io import BytesIO
from xml.etree import ElementTree as ET

MAX_XML_DEPTH = 64
MAX_XML_NODES = 20_000
MAX_XML_TEXT_CHARS = 65_536


class XmlBudgetError(ValueError):
    """The XML document exceeds its node, depth, or text budget."""


@dataclass(frozen=True, slots=True)
class XmlTextNode:
    tag: str
    text: str
    depth: int
    children: tuple[tuple[str, str], ...] = ()
    flow_text: str = ""


@dataclass(slots=True)
class _Frame:
    element: ET.Element
    parts: list[str] = field(default_factory=list)
    children: list[tuple[str, str]] = field(default_factory=list)
    flow: list[str] = field(default_factory=list)


def local_name(tag: object) -> str:
    """Return a casefolded local XML name without namespace or prefix."""
    return str(tag).rsplit("}", 1)[-1].rsplit(":", 1)[-1].casefold()


def iter_xml_text_nodes(
    data: bytes,
    *,
    max_nodes: int = MAX_XML_NODES,
    max_depth: int = MAX_XML_DEPTH,
    max_text_chars: int = MAX_XML_TEXT_CHARS,
) -> Iterator[XmlTextNode]:
    """Yield each XML element with bounded descendant text, once per node.

    Nodes are yielded in closing (post-order) order, which matches the text
    available on close without repeatedly calling ``itertext()``.  The parser
    stops immediately when the depth or node budget is crossed and clears each
    completed element so deep or wide documents stay memory-bounded.
    """
    stack: list[_Frame] = []
    count = 0
    stream = BytesIO(data)
    for event, element in ET.iterparse(stream, events=("start", "end")):
        if event == "start":
            count += 1
            if count > max_nodes:
                raise XmlBudgetError("XML node budget exceeded")
            if len(stack) >= max_depth:
                raise XmlBudgetError("XML depth budget exceeded")
            stack.append(_Frame(element))
            continue
        frame = stack.pop()
        combined = "".join((frame.element.text or "", *frame.parts))
        if len(combined) > max_text_chars:
            combined = combined[:max_text_chars]
        tag = local_name(frame.element.tag)
        tail = frame.element.tail or ""
        depth = len(stack)
        flow_parts: list[str] = []
        if frame.element.text:
            flow_parts.append(frame.element.text)
        flow_parts.extend(frame.flow)
        flow_text = " ".join(flow_parts)[:max_text_chars]
        node = XmlTextNode(
            tag=tag,
            text=combined,
            depth=depth,
            children=tuple(frame.children),
            flow_text=flow_text,
        )
        if stack:
            stack[-1].parts.append(combined)
            if tail:
                stack[-1].parts.append(tail)
            stack[-1].children.append((tag, combined))
            stack[-1].flow.append(flow_text)
            if tail:
                stack[-1].flow.append(tail)
        frame.element.clear()
        yield node


def strip_angle_tags(text: str) -> str:
    """Replace complete ``<...>`` tags with spaces in one linear pass."""
    parts: list[str] = []
    position = 0
    length = len(text)
    while position < length:
        start = text.find("<", position)
        if start < 0:
            parts.append(text[position:])
            break
        end = text.find(">", start + 1)
        if end < 0:
            parts.append(text[position:])
            break
        if end == start + 1:
            parts.append(text[position : end + 1])
        else:
            parts.append(text[position:start])
            parts.append(" ")
        position = end + 1
    return "".join(parts)


def strip_brace_tags(text: str) -> str:
    """Replace complete ``{...}`` override blocks with spaces in one pass."""
    parts: list[str] = []
    position = 0
    length = len(text)
    while position < length:
        start = text.find("{", position)
        if start < 0:
            parts.append(text[position:])
            break
        end = text.find("}", start + 1)
        if end < 0:
            parts.append(text[position:])
            break
        if end == start + 1:
            parts.append(text[position : end + 1])
        else:
            parts.append(text[position:start])
            parts.append(" ")
        position = end + 1
    return "".join(parts)
