"""Team setup logic: validate a PM proposal, merge it into the roster, and answer ownership questions.

init_team is imported lazily inside functions: init_team will import this module.
"""

import hashlib
import json
import os
import re

MODELS = ("haiku", "sonnet", "opus")
ADVISOR_WARN = 3
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
OVERRIDES = ("model", "skills", "mcp")


def _init_team():
    from aiset import init_team

    return init_team


def is_empty_project(ws):
    """No scanned repos and nothing but notes (*.md / *.txt) outside dot-directories."""
    if _init_team().scan(ws):
        return False
    for _root, dirs, files in os.walk(ws):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if not f.lower().endswith((".md", ".txt")):
                return False
    return True


def proposal_digest(proposal):
    blob = json.dumps(proposal, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _is_advisor(m):
    return m.get("kind") == "advisor"


def _folder_ok(f):
    if not isinstance(f, str) or not f or f.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", f):
        return False
    return ".." not in f.replace("\\", "/").split("/")


def _norm(f):
    return f.replace("\\", "/").strip("/") or "."


def validate(proposal, draft, scanned):
    """Return (errors, warnings) for a proposal against the current roster and the scanned folders."""
    fixed_ids = _init_team().FIXED_IDS
    errors, warnings = [], []
    members = proposal.get("members") or []
    ids, names, owners = set(), set(), {}
    advisors = 0
    for m in members:
        mid = m.get("id", "")
        if not isinstance(mid, str) or not SLUG.match(mid):
            errors.append(f"id '{mid}' is not a valid slug (lowercase letters, digits, dashes)")
        if mid in ids:
            errors.append(f"duplicate id '{mid}'")
        ids.add(mid)
        name = m.get("name")
        if name:
            if name in names:
                errors.append(f"duplicate name '{name}'")
            names.add(name)
        if m.get("model") and m["model"] not in MODELS:
            errors.append(f"model '{m['model']}' of '{mid}' must be one of {', '.join(MODELS)}")
        if mid in fixed_ids:
            extra = sorted(k for k in m if k not in ("id", *OVERRIDES))
            if extra:
                errors.append(f"fixed member '{mid}' only accepts model, skills and mcp (found {', '.join(extra)})")
            continue
        if _is_advisor(m):
            advisors += 1
            if m.get("repos"):
                errors.append(f"advisor '{mid}' must not have repos")
            if not str(m.get("focus") or "").strip():
                errors.append(f"advisor '{mid}' needs a focus")
            continue
        repos = m.get("repos") or []
        if not repos:
            errors.append(f"owner '{mid}' needs at least one folder")
        for f in repos:
            if not _folder_ok(f):
                errors.append(f"folder '{f}' of '{mid}' must be relative and inside the workspace")
                continue
            key = _norm(f)
            if key in owners and owners[key] != mid:
                errors.append(f"folder '{key}' has two owners ('{owners[key]}' and '{mid}')")
            owners.setdefault(key, mid)

    for old in (draft or {}).get("members", []):
        oid = old.get("id")
        if oid in fixed_ids:
            continue
        if _is_advisor(old) or oid in ids:
            continue
        for f in old.get("repos") or []:
            new = owners.get(_norm(f))
            if new and new != oid:
                errors.append(f"'{oid}' must keep its id (folder '{_norm(f)}' is now owned by '{new}')")

    for f in scanned:
        if _norm(f) not in owners:
            errors.append(f"scanned folder '{f}' has no owner in the proposal")
    if advisors > ADVISOR_WARN:
        warnings.append(f"{advisors} advisors proposed; more than {ADVISOR_WARN} bloats the team")
    return errors, warnings


def merge(proposal, draft):
    """Build the new roster; return (roster, dropped_ids)."""
    it = _init_team()
    draft = draft or {}
    old = {m["id"]: m for m in draft.get("members", []) if "id" in m}
    new = {m["id"]: m for m in proposal.get("members", []) if "id" in m}
    members = []
    for fid in it.FIXED_IDS:
        base = old.get(fid) or new.get(fid)
        if base is None:
            continue
        m = dict(base)
        for k in OVERRIDES:
            if new.get(fid, {}).get(k):
                m[k] = new[fid][k]
        members.append(m)
    pos = 0
    for src in proposal.get("members", []):
        if src.get("id") in it.FIXED_IDS:
            continue
        m = dict(src)
        mid = m["id"]
        m.setdefault("knowledge", mid + ".md")
        m.setdefault("color", it.COLORS[pos % len(it.COLORS)])
        pos += 1
        if _is_advisor(m):
            m["zone"] = "advisor"
        else:
            m["kind"] = "owner"
            m.setdefault("zone", "infra" if "DevOps" in str(m.get("role", "")) else "eng")
            if not m.get("duty"):
                parts = [" ".join(m.get("repos") or [])]
                if m.get("stack"):
                    parts.append(m["stack"])
                m["duty"] = " · ".join(parts)
        members.append(m)
    roster = {k: v for k, v in draft.items() if k != "members"}
    for k in ("team", "pmCommand", "group"):
        if proposal.get(k):
            roster[k] = proposal[k]
    roster["members"] = members
    roster["setup"] = "done"
    roster["layout"] = proposal.get("layout") or draft.get("layout") or "multi-repo"
    dropped = [i for i, m in old.items() if i not in new and i not in it.FIXED_IDS]
    return roster, dropped


def _owned(roster):
    out = []
    for m in roster.get("members", []):
        if not _is_advisor(m):
            out.extend(_norm(f) for f in m.get("repos") or [])
    return out


def unowned(roster, scanned):
    owned = set(_owned(roster))
    return [f for f in scanned if _norm(f) not in owned]


def planned(roster, scanned):
    have = {_norm(f) for f in scanned}
    seen = []
    for f in _owned(roster):
        if f not in have and f not in seen:
            seen.append(f)
    return seen
