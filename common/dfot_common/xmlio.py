"""XML in and out, safely: no DTDs, no entities (blocks XXE and billion-laughs attacks), size capped."""
from __future__ import annotations

import xml.etree.ElementTree as ET

import defusedxml
from defusedxml import ElementTree as SafeET

MAX_XML = 1_000_000


class XmlError(ValueError):
    pass


def parse(data, max_bytes: int = MAX_XML) -> ET.Element:
    raw = data.encode("utf-8") if isinstance(data, str) else data
    if len(raw) > max_bytes:
        raise XmlError("the XML document is too large")
    try:
        return SafeET.fromstring(raw, forbid_dtd=True)
    except (ET.ParseError, defusedxml.DefusedXmlException) as e:
        raise XmlError("the XML document is invalid or unsafe") from e


def dump(el: ET.Element) -> str:
    return ET.tostring(el, encoding="unicode")


def text(el: ET.Element, tag: str, default: str = "") -> str:
    found = el.find(tag)
    return (found.text or "").strip() if found is not None and found.text else default
