"""aiset team: the PM sets the team up once (code-area owners and read-only advisors), then it is locked.

  aiset team [show]                     setup state, layout, members (kind, area or focus), unowned and planned folders
  aiset team propose [--file PATH]      check .claude/team/setup/proposal.json; print the table and a confirm code
  aiset team apply --confirm CODE       write the proposed team (only while setup is pending)
  aiset team add-owner --id --name --role --folder --stack [--checks C ...] [--model M] --why TEXT [--dry-run | --confirm CODE]
                                        after setup: a new owner for a folder nobody owns
  aiset team assign --folder F --to ID [--dry-run | --confirm CODE]
                                        after setup: give a folder nobody owns to an existing owner
  aiset team redo                       set the team back to pending (the user runs this, never the PM)
  Every command takes --json and --workspace <folder|team>.

Without --confirm (or with --dry-run), add-owner and assign print the change and its code; the same command with
--confirm <code> writes it. Their folder is a single-level folder that aiset-init's scan finds and nobody owns.
apply, add-owner, assign and redo need --workspace, AISET_WORKSPACE or a team folder around the current one.
Agent files are read when a session starts, so every change applies from the next session.

init_team is imported lazily inside functions: init_team imports this module.
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys

if __name__ == "__main__" and not __package__:  # run as a file: python src/aiset/team.py
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    __package__ = "aiset"

MODELS = ("haiku", "sonnet", "opus")
ADVISOR_WARN = 3
SLUG = re.compile(r"^[a-z][a-z0-9-]{1,30}$")
OVERRIDES = ("model", "skills", "mcp")


def _init_team():
    from aiset import init_team

    return init_team


OS_JUNK = (".ds_store", "thumbs.db", "desktop.ini")


def is_empty_project(ws):
    """No scanned repos and nothing but notes (*.md / *.txt) outside dot-directories (dot-files and the files
    Finder or Explorer leave behind don't count)."""
    if _init_team().scan(ws):
        return False
    for _root, dirs, files in os.walk(ws):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if f.startswith(".") or f.lower() in OS_JUNK:
                continue
            if not f.lower().endswith((".md", ".txt")):
                return False
    return True


def proposal_digest(proposal):
    blob = json.dumps(proposal, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


def _is_advisor(m):
    return m.get("kind") == "advisor"


def _norm(f):
    f = f.replace("\\", "/")
    while f.startswith("./"):
        f = f[2:]
    return f.strip("/") or "."


# Every proposal or CLI value that reaches an agent file (YAML frontmatter) or a path goes through the checks
# below (validate / folder) and the allow-list (clean); merge, add-owner and assign only see cleaned values.
# The patterns are used with fullmatch: with match, `$` would accept a trailing newline.
FOLDER = re.compile(r"^[A-Za-z0-9._-]+$")  # one level: scan() only finds top-level folders
TEAM_NAME = re.compile(r"^\w[\w .-]{0,63}$")
KIT_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:@/-]{0,99}$")
UNSAFE = re.compile(r'["\\\x00-\x1f\x7f]')  # breaks a YAML double-quoted line (quote, escape, newline)
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
TOP_KEYS = ("team", "layout", "members")
MEMBER_KEYS = ("id", "name", "kind", "role", "repos", "stack", "checks", "model", "skills", "mcp", "focus")
TEXT_FIELDS = ("name", "role", "focus", "stack")  # they end up in the agent file's YAML description
KINDS = ("owner", "advisor")


def folder(f):
    """f as a code-area folder name (``./api/`` -> ``api``), or None when it isn't a single-level name inside the
    workspace made of letters, digits, dots, dashes and underscores."""
    if not isinstance(f, str) or not f or f.startswith(("/", "\\")):
        return None
    n = _norm(f)
    if not FOLDER.fullmatch(n) or (n != "." and not n.strip(".")):
        return None
    return n


def _folder_error(f, who=""):
    return (f"folder '{f}'{who} must be one folder name at the top of the workspace "
            "(letters, digits, '.', '-', '_'; no '/' or '..')")


def _text_errors(m, mid):
    errors = []
    for k in TEXT_FIELDS:
        if k in m and not (isinstance(m[k], str) and not UNSAFE.search(m[k])):
            errors.append(f"{k} of '{mid}' must be one line of text without double quotes or backslashes")
    return errors


def _kit_errors(m, mid):
    errors = []
    for k in ("skills", "mcp"):
        v = m.get(k)
        if not v:
            continue
        if not isinstance(v, dict):
            errors.append(f"{k} of '{mid}' must be an object: name -> why")
            continue
        for name, why in v.items():
            if not KIT_NAME.fullmatch(name) or not isinstance(why, str) or CONTROL.search(why):
                errors.append(f"{k} '{name}' of '{mid}' needs a plain name and a one-line why")
    return errors


def _top_errors(proposal, draft):
    errors = [f"unknown top-level key '{k}' (a proposal has only {', '.join(TOP_KEYS)})"
              for k in proposal if k not in TOP_KEYS]
    team = proposal.get("team")
    if team is not None and team != (draft or {}).get("team") and not (isinstance(team, str) and TEAM_NAME.fullmatch(team)):
        errors.append(f"team {json.dumps(team, ensure_ascii=False)} must be one short line of letters, digits, "
                      "spaces, '.', '-' or '_'")
    if proposal.get("layout") not in (None, "multi-repo", "monorepo"):
        errors.append(f"layout '{proposal['layout']}' must be multi-repo or monorepo")
    return errors


def validate(proposal, draft, scanned):
    """Return (errors, warnings) for a proposal against the current roster and the scanned folders."""
    fixed_ids = _init_team().FIXED_IDS
    errors, warnings = _top_errors(proposal, draft), []
    members = proposal.get("members") or []
    if not isinstance(members, list):
        return errors + ["members must be a list"], warnings
    fixed_names = {m.get("name") for m in (draft or {}).get("members", []) if m.get("id") in fixed_ids}
    ids, names, owners = set(), set(), {}
    advisors = 0
    for m in members:
        if not isinstance(m, dict):
            errors.append(f"member '{m}' must be an object with an id")
            continue
        mid = m.get("id", "")
        if not isinstance(mid, str) or not SLUG.fullmatch(mid):
            errors.append(f"id '{mid}' is not a valid slug (lowercase letters, digits, dashes)")
            if not isinstance(mid, str):
                continue
        errors += _text_errors(m, mid) + _kit_errors(m, mid)
        if mid in ids:
            errors.append(f"duplicate id '{mid}'")
        ids.add(mid)
        name = m.get("name")
        if name:
            if name in names:
                errors.append(f"duplicate name '{name}'")
            if mid not in fixed_ids and name in fixed_names:
                errors.append(f"name '{name}' of '{mid}' is taken by a core member")
            names.add(name)
        if m.get("model") and m["model"] not in MODELS:
            errors.append(f"model '{m['model']}' of '{mid}' must be one of {', '.join(MODELS)}")
        if mid in fixed_ids:
            extra = sorted(k for k in m if k not in ("id", *OVERRIDES))
            if extra:
                errors.append(f"fixed member '{mid}' only accepts model, skills and mcp (found {', '.join(extra)})")
            continue
        if m.get("kind") is not None and m["kind"] not in KINDS:
            errors.append(f"kind '{m['kind']}' of '{mid}' must be owner or advisor")
        for k in ("name", "role"):
            if not m.get(k):
                errors.append(f"'{mid}' needs a {k}")
        checks = m.get("checks", [])
        if not isinstance(checks, list) or any(not isinstance(c, str) or CONTROL.search(c) for c in checks):
            errors.append(f"checks of '{mid}' must be a list of one-line commands")
        repos = m.get("repos") or []
        if not isinstance(repos, list):
            errors.append(f"repos of '{mid}' must be a list of folder names")
            repos = []
        if _is_advisor(m):
            advisors += 1
            if repos:
                errors.append(f"advisor '{mid}' must not have repos")
            if not str(m.get("focus") or "").strip():
                errors.append(f"advisor '{mid}' needs a focus")
            continue
        if not repos:
            errors.append(f"owner '{mid}' needs at least one folder")
        for f in repos:
            key = folder(f)
            if key is None:
                errors.append(_folder_error(f, f" of '{mid}'"))
                continue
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


def clean(proposal):
    """The proposal rebuilt from the allow-listed keys only, with folders normalised (``./api/`` -> ``api``).
    Knowledge, zone, duty and colour never come from a proposal (finish and merge set them). Run validate first:
    values that don't pass are dropped here, not repaired."""
    out = {k: proposal[k] for k in ("team", "layout") if proposal.get(k)}
    members = []
    for src in proposal.get("members") or []:
        if not isinstance(src, dict) or not isinstance(src.get("id"), str):
            continue
        m = {k: src[k] for k in MEMBER_KEYS if k in src}
        if isinstance(m.get("repos"), list):
            m["repos"] = [f for f in (folder(x) for x in m["repos"]) if f]
        else:
            m.pop("repos", None)
        members.append(m)
    out["members"] = members
    return out


KEEP = ("color",)  # draft-only fields a re-proposed member keeps


def finish(m):
    """Fill the fields a roster member needs (knowledge, zone, kind, duty) from what a proposal gives; in place."""
    m["knowledge"] = m["id"] + ".md"  # the id is a slug: the brief stays inside knowledge/
    if _is_advisor(m):
        m["zone"] = "advisor"
        m["duty"] = m.get("focus", "")
        return m
    m["kind"] = "owner"
    m["zone"] = "infra" if "DevOps" in str(m.get("role", "")) else "eng"
    parts = [" ".join(m.get("repos") or [])]
    if m.get("stack"):
        parts.append(m["stack"])
    m["duty"] = " · ".join(parts)
    return m


def merge(proposal, draft, ws=None):
    """Build the new roster from the cleaned proposal; return (roster, dropped_ids). ws: the workspace, for the
    layout when neither the proposal nor the draft has one."""
    it = _init_team()
    proposal = clean(proposal)
    draft = draft or {}
    old = {m["id"]: m for m in draft.get("members", []) if "id" in m}
    new = {m["id"]: m for m in proposal["members"]}
    members = []
    for fid in it.FIXED_IDS:
        base = old.get(fid) or new.get(fid)
        if base is None:
            continue
        m = dict(base)
        for k in OVERRIDES:
            if k in new.get(fid, {}):  # an explicit empty value clears it
                if new[fid][k]:
                    m[k] = new[fid][k]
                else:
                    m.pop(k, None)
        members.append(m)
    pos = 0
    for src in proposal["members"]:
        if src["id"] in it.FIXED_IDS:
            continue
        m = dict(src)
        for k in KEEP:  # a re-proposed draft member keeps its colour
            if k in old.get(m["id"], {}):
                m[k] = old[m["id"]][k]
        if "color" not in m:
            m["color"] = it.COLORS[pos % len(it.COLORS)]
            pos += 1
        members.append(finish(m))
    roster = {k: v for k, v in draft.items() if k != "members"}
    if proposal.get("team"):
        roster["team"] = proposal["team"]
    roster["members"] = members
    roster["setup"] = "done"
    roster["layout"] = (proposal.get("layout") or draft.get("layout")
                        or ("monorepo" if ws and it.is_monorepo(ws) else "multi-repo"))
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


# -- the aiset team command -----------------------------------------------------------------------------------

class TeamError(Exception):
    """A failure printed as one line (exit 1)."""


def _team_dir(ws):
    return os.path.join(ws, ".claude", "team")


def _load(path, what, hint=""):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except OSError:
        raise TeamError(f"could not read the {what} at {path}{hint}") from None
    except ValueError as e:
        raise TeamError(f"the {what} at {path} is not valid JSON: {e}") from None
    if not isinstance(data, dict):
        raise TeamError(f"the {what} at {path} must be a JSON object")
    return data


def _save_roster(ws, roster):
    from .atomic import write_text_atomic
    path = os.path.join(_team_dir(ws), "roster.json")
    write_text_atomic(path, json.dumps(roster, indent=2, ensure_ascii=False) + "\n", newline="\n")


def _repos(ws, roster):
    """The scanned units write_agents needs (a monorepo keeps its root unit while someone owns it)."""
    it = _init_team()
    repos = it.scan(ws)
    return it.carry_root_unit(ws, repos, roster) if it.is_monorepo(ws) else repos


def _write_team(ws, roster):
    """The agent files, the briefs, then roster.json last (a failure on the way leaves the old roster, e.g. a
    pending setup, in place). Returns a note on agent files kept as the user edited them."""
    it = _init_team()
    _, kept = it.write_agents(ws, roster, _repos(ws, roster), False)
    it.write_briefs(ws, roster)
    _save_roster(ws, roster)
    return f"kept your edits (not rewritten): {', '.join(kept)}" if kept else ""


def _where(ws, roster):
    return f"team '{roster.get('team', '')}' in {ws}"


def _restart(roster):
    return f"applies from the next session: /exit, then {roster.get('pmCommand') or 'claude --agent pm'}"


def _require(roster, state, cmd):
    if roster.get("setup") == state:
        return
    now = roster.get("setup") or "not tracked (a roster made before aiset team)"
    if state == "pending":
        raise TeamError(f"{cmd} only runs while the team setup is pending (setup: {now}). After setup, use "
                        "add-owner or assign; only the user may start over with `aiset team redo`")
    raise TeamError(f"{cmd} only runs after the team setup (setup: {now}); while it is pending, change the proposal")


def _kind(m):
    if _is_advisor(m):
        return "advisor"
    return "core" if m.get("id") in _init_team().FIXED_IDS else "owner"


def _row(m, change=""):
    keys = lambda k: sorted(m[k]) if isinstance(m.get(k), dict) else []
    area = ", ".join(m.get("repos") or []) or (m.get("focus") or "" if _is_advisor(m) else "")
    return {"change": change, "id": m.get("id"), "name": m.get("name", ""), "kind": _kind(m), "area": area,
            "model": m.get("model") or "", "skills": keys("skills"), "mcp": keys("mcp")}


def _render(rows):
    lines = [f"{'change':8} {'agent':28} {'kind':8} {'area / focus':40} {'model':7} skills / mcp"]
    for r in rows:
        who = f"{r['id']} ({r['name']})" if r["name"] else str(r["id"])
        kit = ", ".join(r["skills"] + [f"mcp {s}" for s in r["mcp"]]) or "-"
        lines.append(f"{r['change']:8} {who[:28]:28} {r['kind']:8} {(r['area'] or '-')[:40]:40} {r['model'] or '-':7} {kit}")
    return "\n".join(lines)


def _same(k, v):
    if k == "kind":
        return "advisor" if v == "advisor" else "owner"
    if k == "repos":
        return [_norm(f) for f in v or [] if isinstance(f, str)]
    return v or None


def _changes(members, draft):
    """id -> added / changed / "" for each member of the merged roster, compared with the draft roster (so a
    field the draft had and the proposal left out counts as a change)."""
    old = {m.get("id"): m for m in draft.get("members", []) if isinstance(m, dict)}
    out = {}
    for m in members:
        o = old.get(m["id"])
        if o is None:
            out[m["id"]] = "added"
        else:
            diff = any(_same(k, m.get(k)) != _same(k, o.get(k)) for k in MEMBER_KEYS if k != "id")
            out[m["id"]] = "changed" if diff else ""
    return out


def _unknown_skills(ws, proposal):
    """Warnings for skills the machine doesn't have; MCP servers aren't checked (`claude mcp list` is slow)."""
    names = sorted({s for m in proposal.get("members", []) if isinstance(m.get("skills"), dict) for s in m["skills"]})
    if not names:
        return []
    from . import kit
    try:
        have = {s["name"] for s in kit.inventory(ws, mcp=False)["skills"]}
    except kit.KitError as e:
        return [f"skills not checked ({e})"]
    return [f"skill '{n}' is not installed on this machine (fine for a built-in skill; otherwise install its plugin first)"
            for n in names if n not in have]


def _check(ws, roster, path):
    """Validate the proposal file against the roster; the table, warnings and confirm code when it is valid."""
    proposal = _load(path, "proposal")
    scanned = [r["name"] for r in _init_team().scan(ws)]
    errors, warnings = validate(proposal, roster, scanned)
    if errors:
        return {"proposal": proposal, "errors": errors, "warnings": warnings}
    new, dropped = merge(proposal, roster, ws)
    changes = _changes(new["members"], roster)
    rows = [_row(m, changes.get(m["id"], "")) for m in new["members"]]
    rows += [_row(m, "removed") for m in roster.get("members", []) if m.get("id") in dropped]
    warnings += _unknown_skills(ws, clean(proposal))
    if roster.get("setup") != "pending":
        warnings.append("the team setup is not pending: apply will refuse this proposal")
    return {"proposal": proposal, "errors": [], "warnings": warnings, "layout": new["layout"], "members": rows,
            "code": proposal_digest(proposal), "roster": new, "dropped": dropped}


def _proposal_path(ws, arg):
    return os.path.abspath(arg) if arg else os.path.join(_team_dir(ws), "setup", "proposal.json")


def cmd_show(ws, roster, args):
    it = _init_team()
    scanned = [r["name"] for r in it.scan(ws)]
    data = {"team": roster.get("team", ""), "setup": roster.get("setup") or "legacy",
            "layout": roster.get("layout") or ("monorepo" if it.is_monorepo(ws) else "multi-repo"),
            "members": [_row(m) for m in roster.get("members", [])],
            "unowned": unowned(roster, scanned), "planned": planned(roster, scanned)}
    text = [f"team {data['team']} · setup {data['setup']} · {data['layout']}", _render(data["members"])]
    if data["unowned"]:
        text.append("no owner: " + ", ".join(data["unowned"]) + "  (aiset team add-owner / assign)")
    if data["planned"]:
        text.append("planned (not created yet): " + ", ".join(data["planned"]))
    return 0, data, "\n".join(text)


def cmd_propose(ws, roster, args):
    chk = _check(ws, roster, _proposal_path(ws, args.file))
    warn = [f"warning: {w}" for w in chk["warnings"]]
    if chk["errors"]:
        data = {"errors": chk["errors"], "warnings": chk["warnings"]}
        return 1, data, "\n".join([f"error: {e}" for e in chk["errors"]] + warn)
    data = {k: chk[k] for k in ("errors", "warnings", "layout", "members", "dropped")}
    data["confirm"] = chk["code"]
    text = [f"layout: {chk['layout']}", _render(chk["members"]), *warn, f"confirm code: {chk['code']}"]
    return 0, data, "\n".join(text)


def _drop_agent(ws, mid):
    it = _init_team()
    path = os.path.join(ws, ".claude", "agents", mid + ".md")
    text = it._read(path)
    if not text:
        return ""
    if any(mk in text for mk in (it.MARKER, *it.OLD_MARKERS)):
        os.remove(path)
        return f"removed .claude/agents/{mid}.md ('{mid}' left the team; its brief stays)"
    return f"kept .claude/agents/{mid}.md: '{mid}' left the team, but the file has your edits; delete it yourself"


def _git_init(ws):
    """git init at a monorepo's root, with .claude/ kept out of it as aiset-init does."""
    try:
        p = subprocess.run(["git", "init", "-q"], cwd=ws, check=False, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    except OSError as e:
        return f"git init failed ({e}): run it in {ws} yourself"
    if p.returncode:
        return f"git init failed ({(p.stderr or p.stdout).strip()[:200]}): run it in {ws} yourself"
    exclude = os.path.join(ws, ".git", "info", "exclude")
    os.makedirs(os.path.dirname(exclude), exist_ok=True)
    if "/.claude/" not in _init_team()._read(exclude).split():
        with open(exclude, "a", encoding="utf-8") as f:
            f.write("\n# aiset team (init_team.py)\n/.claude/\n")
    return "git init: the monorepo root is a git repository now (.claude/ is in .git/info/exclude)"


def cmd_apply(ws, roster, args):
    from . import registry
    from .atomic import write_text_atomic
    _require(roster, "pending", "apply")
    chk = _check(ws, roster, _proposal_path(ws, args.file))
    if chk["errors"]:
        raise TeamError("the proposal has errors; fix it and run `aiset team propose` again:\n  " + "\n  ".join(chk["errors"]))
    if args.confirm != chk["code"]:
        raise TeamError("the confirm code doesn't match the proposal (it changed after the table was shown, or the code "
                        "is wrong): run `aiset team propose` and confirm the new table with the user")
    new = chk["roster"]
    notes = [_drop_agent(ws, mid) for mid in chk["dropped"]]
    if new["layout"] == "monorepo" and not os.path.isdir(os.path.join(ws, ".git")):
        notes.append(_git_init(ws))
    notes.append(_write_team(ws, new))  # roster.json (setup: done) is written last
    registry.register(new["team"], ws)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    applied = os.path.join(_team_dir(ws), "setup", f"applied-{stamp}.json")
    os.makedirs(os.path.dirname(applied), exist_ok=True)
    write_text_atomic(applied, json.dumps(chk["proposal"], indent=2, ensure_ascii=False) + "\n", newline="\n")
    notes = [n for n in notes if n]
    data = {"team": new.get("team", ""), "workspace": ws, "setup": "done", "members": chk["members"],
            "dropped": chk["dropped"], "notes": notes, "applied": applied, "restart": _restart(new)}
    text = [_where(ws, new), _render(chk["members"]), *notes, f"Team set up; the proposal is saved as {applied}.",
            _restart(new)]
    return 0, data, "\n".join(text)


def _confirm(ws, roster, args, code, data, text, write):
    """Without --confirm (or with --dry-run): show the change and its code. With the right code: write it."""
    data.update(team=roster.get("team", ""), workspace=ws, confirm=code)
    text = f"{_where(ws, roster)}\n{text}"
    if args.dry_run or not args.confirm:
        return 0, data, f"{text}\nconfirm code: {code}  (show this to the user; after a yes, run the same command with --confirm {code})"
    if args.confirm != code:
        raise TeamError("the confirm code doesn't match this change: run the command without --confirm to see it again")
    code, out, lines = write()
    return code, {**data, **out}, f"{_where(ws, roster)}\n{lines}"


def _unowned_folder(ws, roster, arg, cmd):
    """arg as a folder name that aiset-init's scan found and nobody owns yet; TeamError otherwise."""
    f = folder(arg)
    if f is None:
        raise TeamError(_folder_error(arg))
    if f in _owned(roster):
        raise TeamError(f"folder '{f}' already has an owner: {cmd} only gives out folders nobody owns")
    scanned = [r["name"] for r in _init_team().scan(ws)]
    if f not in unowned(roster, scanned):
        raise TeamError(f"'{f}' is not a code folder aiset found in {ws} (a git repository, or in a monorepo a folder "
                        f"with a build file, at the top of the workspace): create it first, then run {cmd} again")
    return f


def cmd_add_owner(ws, roster, args):
    it = _init_team()
    _require(roster, "done", "add-owner")
    f = _unowned_folder(ws, roster, args.folder, "add-owner")
    m = {"id": args.id, "name": args.name, "role": args.role, "kind": "owner", "repos": [f],
         "stack": args.stack, "checks": list(args.checks)}
    m["model"] = args.model or it.default_model(m)  # like every other new engineer: the role's default
    errors, _ = validate({"members": [m]}, roster, [])
    members = roster.get("members", [])
    if args.id in it.FIXED_IDS or any(x.get("id") == args.id for x in members):
        errors.append(f"id '{args.id}' is taken")
    if any(x.get("name") == args.name for x in members):
        errors.append(f"name '{args.name}' is taken")
    if errors:
        raise TeamError("\n  ".join(errors))
    new = finish(clean({"members": [m]})["members"][0])
    new["color"] = it.COLORS[len(members) % len(it.COLORS)]
    row = _row(new, "added")

    def write():
        roster["members"] = [*members, new]
        note = _write_team(ws, roster)
        lines = (f"'{args.id}' owns {f} now.", note, _restart(roster))
        return 0, {"member": row, "restart": _restart(roster)}, "\n".join(x for x in lines if x)

    return _confirm(ws, roster, args, proposal_digest({"add-owner": m, "why": args.why}), {"member": row, "why": args.why},
                    f"{_render([row])}\nwhy: {args.why}", write)


def cmd_assign(ws, roster, args):
    _require(roster, "done", "assign")
    m = next((x for x in roster.get("members", []) if x.get("id") == args.to), None)
    if m is None or _kind(m) != "owner":
        owners = ", ".join(x["id"] for x in roster.get("members", []) if _kind(x) == "owner") or "none"
        raise TeamError(f"'{args.to}' is not a code-area owner (owners: {owners})")
    f = _unowned_folder(ws, roster, args.folder, "assign")

    def write():
        m["repos"] = [*(m.get("repos") or []), f]
        note = _write_team(ws, roster)
        lines = (f"'{m['id']}' owns {f} now.", note, _restart(roster))
        return 0, {"folder": f, "owner": m["id"], "restart": _restart(roster)}, "\n".join(x for x in lines if x)

    has = ", ".join(m.get("repos") or []) or "nothing yet"
    return _confirm(ws, roster, args, proposal_digest({"assign": f, "to": m["id"]}), {"folder": f, "owner": m["id"]},
                    f"{f} -> {m['id']} ({m.get('name', '')}), who owns {has}", write)


def cmd_redo(ws, roster, args):
    it = _init_team()
    from .atomic import write_text_atomic
    from .sync_names import set_setup
    roster["setup"] = "pending"
    _save_roster(ws, roster)
    path = os.path.join(ws, ".claude", "agents", "pm.md")
    text = it._read(path)
    note = ""
    if text and any(mk in text for mk in (it.MARKER, *it.OLD_MARKERS)):
        new = set_setup(text, roster, it.fwd(os.path.abspath(_team_dir(ws))))
        if new != text:
            write_text_atomic(path, new, newline="\n")
    elif text:
        note = "pm.md has your edits and was not rewritten: run aiset-init --force to give the PM its setup steps"
    lines = [_where(ws, roster),
             "The team setup is pending again: the members stay as a draft and the PM runs the setup in its next session.",
             "Only the user runs `aiset team redo`; the PM never does.", note, _restart(roster)]
    data = {"team": roster.get("team", ""), "workspace": ws, "setup": "pending", "restart": _restart(roster)}
    return 0, data, "\n".join(x for x in lines if x)


COMMANDS = {"show": cmd_show, "propose": cmd_propose, "apply": cmd_apply, "add-owner": cmd_add_owner,
            "assign": cmd_assign, "redo": cmd_redo}
MUTATING = ("apply", "add-owner", "assign", "redo")  # these need --workspace, AISET_WORKSPACE or an enclosing team


def _parser():
    ap = argparse.ArgumentParser(prog="aiset team", description="Set the team up once, then keep it locked.")
    ap.add_argument("--workspace", help="a folder made by aiset-init, or its team name")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("show", help="setup state, members, unowned and planned folders (the default)")
    p = sub.add_parser("propose", help="check the proposal; print the table and its confirm code (writes nothing)")
    p.add_argument("--file", help="the proposal (default: .claude/team/setup/proposal.json)")
    p = sub.add_parser("apply", help="write the proposed team (only while setup is pending)")
    p.add_argument("--confirm", required=True, help="the code `propose` printed for the table the user approved")
    p.add_argument("--file", help="the proposal (default: .claude/team/setup/proposal.json)")
    p = sub.add_parser("add-owner", help="after setup: a new owner for a folder nobody owns")
    for k in ("id", "name", "role", "folder", "stack", "why"):
        p.add_argument("--" + k, required=True)
    p.add_argument("--checks", nargs="+", default=[], help="the folder's check commands")
    p.add_argument("--model", choices=MODELS)
    p.add_argument("--confirm", help="the code printed without --confirm")
    p.add_argument("--dry-run", action="store_true", help="only show the change and its code (as without --confirm)")
    p = sub.add_parser("assign", help="after setup: give a folder nobody owns to an owner")
    p.add_argument("--folder", required=True)
    p.add_argument("--to", required=True, help="the owner's id")
    p.add_argument("--confirm", help="the code printed without --confirm")
    p.add_argument("--dry-run", action="store_true", help="only show the change and its code (as without --confirm)")
    sub.add_parser("redo", help="set the setup back to pending (the user runs this, never the PM)")
    # global options may also come after the subcommand
    for p in sub.choices.values():
        p.add_argument("--workspace", dest="workspace_sub", help=argparse.SUPPRESS)
        p.add_argument("--json", dest="json_sub", action="store_true", help=argparse.SUPPRESS)
    return ap


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
    args = _parser().parse_args(argv)
    args.workspace = getattr(args, "workspace_sub", None) or args.workspace
    args.json = args.json or getattr(args, "json_sub", False)

    from . import registry
    cmd = args.cmd or "show"
    if args.workspace:
        os.environ["AISET_WORKSPACE"] = registry.resolve(args.workspace)
    elif not (os.environ.get("AISET_WORKSPACE") or registry.enclosing(os.getcwd())):
        if cmd in MUTATING:  # never change a team picked by guesswork
            print(f"aiset team: {cmd} changes a team, and none was found here: pass --workspace <folder or team name> "
                  "(or run it inside the workspace)", file=sys.stderr)
            return 1
        known = registry.workspaces()
        if known:
            os.environ["AISET_WORKSPACE"] = known[0]["path"]
    from . import workspace
    ws = workspace._find()  # not workspace.WORKSPACE: that one is fixed when the module is first imported
    try:
        if not ws:
            raise TeamError("no team here: run aiset-init on the workspace, or pass --workspace")
        roster = _load(os.path.join(_team_dir(ws), "roster.json"), "roster",
                       ": run aiset-init on the workspace, or pass --workspace")
        code, data, text = COMMANDS[cmd](ws, roster, args)
    except TeamError as e:
        print(f"aiset team: {e}", file=sys.stderr)
        return 1
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else text)
    return code


if __name__ == "__main__":
    sys.exit(main())
