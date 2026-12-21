"""Pure shared admission for existing local recognition/enhancement roles."""

import ipaddress
import re
from urllib.parse import urlsplit


class FacePolicyError(ValueError):
    """Fixed policy failure, never a server address, name or embedding."""


_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7"))
_TRANSLATION_NETWORKS = tuple(ipaddress.ip_network(value) for value in (
    "64:ff9b::/96", "64:ff9b:1::/48"))


def _local_ip(host, *, allow_private: bool = True, allow_loopback: bool = True):
    if not isinstance(host, str) or not host or not host.isascii() or "%" in host:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast or address.is_link_local:
        return None
    if address.is_reserved and not address.is_loopback:
        return None
    if address.version == 6 and (address.sixtofour is not None or address.teredo is not None
                                or any(address in net for net in _TRANSLATION_NETWORKS)):
        return None
    if allow_loopback and address.is_loopback:
        return address
    if allow_private and any(address.version == net.version and address in net for net in _PRIVATE_NETWORKS):
        return address
    return None


def is_local_http_url(value) -> bool:
    """Return True iff ``value`` is a strict local/private HTTP literal-IP URL."""
    if (not isinstance(value, str) or not value or not value.isascii()
            or any(ch.isspace() or ch in "\\%" for ch in value)):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (ValueError, TypeError):
        return False
    return (parsed.scheme == "http"
            and _local_ip(parsed.hostname) is not None
            and parsed.path in {"", "/"}
            and not parsed.query and not parsed.fragment
            and parsed.username is None and parsed.password is None
            and (port is None or 1 <= port <= 65535))


def _server(value, field):
    if not is_local_http_url(value):
        raise FacePolicyError(f"{field}.server must be a local HTTP server")
    return value.rstrip("/")


def recognition_policy(value):
    if value is None:
        return None
    if (not isinstance(value, dict)
            or set(value) - {"server", "camera_ids", "max_faces", "native_face_cameras"}
            or not {"server", "camera_ids"} <= set(value)):
        raise FacePolicyError("face_recognition needs server and camera_ids")
    policy = value.get("native_face_cameras", "skip")
    if policy not in ("skip", "process"):
        raise FacePolicyError("face_recognition.native_face_cameras must be skip or process")
    server = _server(value["server"], "face_recognition")
    cameras = value["camera_ids"]
    if (not isinstance(cameras, list) or not 1 <= len(cameras) <= 8
            or any(not isinstance(c, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", c)
                   for c in cameras) or len(set(cameras)) != len(cameras)):
        raise FacePolicyError("face_recognition.camera_ids must list 1 to 8 camera IDs")
    limit = value.get("max_faces", 8)
    if type(limit) is not int or not 1 <= limit <= 16:
        raise FacePolicyError("face_recognition.max_faces must be 1..16")
    return {"server": server, "camera_ids": tuple(cameras), "max_faces": limit,
            "native_face_cameras": policy}


def enhancement_policy(value):
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"server"}:
        raise FacePolicyError("face_enhancement needs only server")
    return {"server": _server(value["server"], "face_enhancement")}
