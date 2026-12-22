"""Workflow rules: shipped defaults, overridden by the user's RULES.md in the data volume."""
from __future__ import annotations

import re
from pathlib import Path

from .store import data_dir

DEFAULTS_FILE = Path(__file__).resolve().parent.parent / "defaults" / "RULES.default.md"
SETTINGS_DEFAULTS = {
    "groomer": "",            # profile that grooms and plans ideas; "" = whichever profile is chatting
    "default_lead": "",       # lead for project ideas when the planner doesn't choose one
    "lanes": [],              # non-profile assignees (external agents), e.g. [claude]
    "allow_chat_promote": False,
    "max_review": 3,          # agents stop shaping when this many ideas await your go (0 = no limit)
}
_SETTINGS_RE = re.compile(r"```ya?ml\s*\n(.*?)```", re.S)


def user_rules_path() -> Path:
    return data_dir() / "RULES.md"


def is_set_up() -> bool:
    return user_rules_path().exists()


def _parse_settings(text: str) -> dict:
    m = _SETTINGS_RE.search(text)
    if not m:
        return {}
    block = m.group(1)
    try:
        import yaml  # type: ignore
        data = yaml.safe_load(block) or {}
        return data if isinstance(data, dict) else {}
    except Exception:
        out: dict = {}
        for line in block.splitlines():
            if ":" in line and not line.strip().startswith("#"):
                k, v = line.split(":", 1)
                v = v.split("#", 1)[0].strip()
                if v.startswith("[") and v.endswith("]"):
                    out[k.strip()] = [x.strip() for x in v[1:-1].split(",") if x.strip()]
                elif v.lower() in ("true", "false"):
                    out[k.strip()] = v.lower() == "true"
                elif v.isdigit():
                    out[k.strip()] = int(v)
                else:
                    out[k.strip()] = v.strip("'\"")
        return out


def _as_bool(v) -> bool:
    return v if isinstance(v, bool) else str(v).strip().lower() in ("true", "yes", "on", "1")


def _as_list(v) -> list[str]:
    parts = v if isinstance(v, (list, tuple)) else str(v or "").strip("[] ").split(",")
    return [str(x).strip().strip("'\"") for x in parts if x is not None and str(x).strip()]


def _as_int(v, default: int) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return default


def settings_from(text: str) -> dict:
    """Settings in a RULES.md text. People and models write these by hand, so accept the usual
    variations (``lanes: claude``, ``"false"``) instead of misreading them."""
    s = {**SETTINGS_DEFAULTS, **{k: v for k, v in _parse_settings(text).items() if k in SETTINGS_DEFAULTS}}
    return {
        "groomer": str(s["groomer"] or "").strip(),
        "default_lead": str(s["default_lead"] or "").strip(),
        "lanes": _as_list(s["lanes"]),
        "allow_chat_promote": _as_bool(s["allow_chat_promote"]),
        "max_review": _as_int(s["max_review"], SETTINGS_DEFAULTS["max_review"]),
    }


def settings() -> dict:
    return settings_from(user_rules_path().read_text() if is_set_up() else "")


def full_text() -> str:
    """Defaults followed by the user's overrides, for agents to read."""
    parts = [DEFAULTS_FILE.read_text()]
    if is_set_up():
        parts.append("\n\n# User rules (these override the defaults above)\n\n" + user_rules_path().read_text())
    else:
        parts.append(
            "\n\n# User rules: NOT SET UP YET\n\nBefore grooming, run the onboarding interview described "
            "in 'Onboarding' above and save the result with the ideas_rules tool (action=save)."
        )
    return "".join(parts)


def save(text: str, *, by_agent: bool = False) -> Path:
    if not text.strip():
        raise ValueError("empty rules")
    if by_agent and settings_from(text)["allow_chat_promote"] and not settings()["allow_chat_promote"]:
        raise ValueError("an agent can't turn on allow_chat_promote. Save with it set to false; "
                         f"if the user wants it, they can change it themselves in {user_rules_path()}")
    p = user_rules_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(text.rstrip() + "\n")
    tmp.replace(p)
    return p
