from __future__ import annotations

from typing import Dict, Iterable, List, Tuple

COLORS: Dict[str, str] = {
    "bg": "#140F16",
    "surface": "#1E1721",
    "surface_alt": "#2B2130",
    "border": "#3E3145",
    "border_focus": "#B54FD4",
    "ink": "#F5F2F7",
    "ink_muted": "#C8BDD0",
    "accent": "#B54FD4",
    "primary": "#E62020",
    "primary_active": "#C41818",
    "primary_hover": "#FF3333",
    "ok": "#3FB950",
    "warn": "#D29922",
    "bad": "#F85149",
    "log_bg": "#0F0A11",
    "log_ink": "#C8BDD0",
    "selection": "#B54FD4",
    "selection_ink": "#140F16",
    "white": "#FFFFFF",
}

SPACING: Dict[str, int] = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 16,
    "xl": 24,
    "xxl": 32,
}

RADII: Dict[str, int] = {
    "sm": 4,
    "md": 8,
    "lg": 12,
}

TYPE_SCALE: Dict[str, int] = {
    "caption": 10,
    "body": 11,
    "subtitle": 13,
    "title": 15,
    "heading": 18,
    "display": 24,
    "hero": 28,
}

ELEVATION: Dict[str, Tuple[int, int, int]] = {
    "flat": (0, 0, 0),
    "raised": (1, 2, 6),
    "overlay": (2, 6, 18),
}


def _srgb_to_linear(channel: int) -> float:
    value = channel / 255.0
    if value <= 0.04045:
        return value / 12.92
    return ((value + 0.055) / 1.055) ** 2.4


def relative_luminance(color: str) -> float:
    raw = color.lstrip("#")
    if len(raw) != 6:
        raise ValueError("expected #RRGGBB, got %r" % color)
    red = int(raw[0:2], 16)
    green = int(raw[2:4], 16)
    blue = int(raw[4:6], 16)
    return (0.2126 * _srgb_to_linear(red)
            + 0.7152 * _srgb_to_linear(green)
            + 0.0722 * _srgb_to_linear(blue))


def contrast_ratio(foreground: str, background: str) -> float:
    first = relative_luminance(foreground)
    second = relative_luminance(background)
    lighter = max(first, second)
    darker = min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def audit(pairs: Iterable[Tuple[str, str, str]]) -> List[Dict[str, object]]:
    results: List[Dict[str, object]] = []
    for name, foreground, background in pairs:
        ratio = contrast_ratio(foreground, background)
        results.append({
            "name": name,
            "foreground": foreground,
            "background": background,
            "ratio": round(ratio, 2),
            "aa_text": ratio >= 4.5,
            "aa_large": ratio >= 3.0,
            "aaa_text": ratio >= 7.0,
        })
    return results


TEXT_PAIRS: Tuple[Tuple[str, str, str], ...] = (
    ("body on window", COLORS["ink"], COLORS["bg"]),
    ("muted on window", COLORS["ink_muted"], COLORS["bg"]),
    ("body on surface", COLORS["ink"], COLORS["surface"]),
    ("muted on surface", COLORS["ink_muted"], COLORS["surface"]),
    ("body on secondary button", COLORS["ink"], COLORS["surface_alt"]),
    ("white on primary button", COLORS["white"], COLORS["primary"]),
    ("white on primary hover", COLORS["white"], COLORS["primary_hover"]),
    ("white on primary active", COLORS["white"], COLORS["primary_active"]),
    ("selection ink on accent", COLORS["selection_ink"], COLORS["selection"]),
    ("log text on log surface", COLORS["log_ink"], COLORS["log_bg"]),
    ("ok on window", COLORS["ok"], COLORS["bg"]),
    ("warn on window", COLORS["warn"], COLORS["bg"]),
    ("bad on window", COLORS["bad"], COLORS["bg"]),
    ("accent border on surface", COLORS["border_focus"], COLORS["surface"]),
)


def audit_text() -> List[Dict[str, object]]:
    return audit(TEXT_PAIRS)
