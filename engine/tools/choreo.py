#!/usr/bin/env python3
"""High-level choreography, mobs, sets, and basic animated models for scene plans.

Expands ergonomic plan blocks into standard Scene Engine setup commands, watch lists,
actions, events, props, and cameras before Minecraft sees the plan:

- player gear: hand, offhand, armor, hotbar
- mobs: declarative spawning with PersistenceRequired, tags, watch, AI, warden cooldown
- actions sugar: player `path` (waypoints), relative `by`, `sequence` (`steps` + `wait`),
  and `target` actions (`walk`, `face`, `pose`, `path`, `charge`, `aim`, `sequence`) for mobs & people
- set: `floor`, `platform`, `wall`, `box`, `block`, `pedestal`
- models (and visuals): `assembly`, `hinge`, `bridge`, `puppet`
- cameras: `preset` on frame cameras, `subject: "player" | "<mob_id>"` on move cameras
"""
from __future__ import annotations

import copy
import math
from typing import Any


CAMERA_PRESETS: dict[str, dict[str, Any]] = {
    "hero_hook": {"size": "medium", "angle": [-15, 15], "height": [8, 12]},
    "two_shot": {"size": "full", "angle": [28, 42], "height": 12},
    "over_shoulder": {"size": "medium", "angle": 145, "height": 10},
    "orbit_reveal": {"size": "wide", "angle": [-35, 55], "height": [12, 22]},
    "top_down": {"size": "wide", "angle": 0, "height": 75},
}

_SUGAR_PLAN_KEYS = frozenset({"mobs", "set", "models", "no_push"})
_SUGAR_ACTION_KINDS = frozenset({"path", "sequence"})
_PLAYER_GEAR_KEYS = frozenset({"hand", "offhand", "armor", "hotbar"})


def _item_id(name: str) -> str:
    s = str(name).strip()
    return s if ":" in s else f"minecraft:{s}"


def _yaw_between(fx: float, fz: float, tx: float, tz: float) -> float:
    return round(math.degrees(math.atan2(-(tx - fx), tz - fz)), 1)


def _expand_player_gear(player: dict[str, Any], setup: list[str]) -> None:
    if player.get("hand"):
        setup.append(f"item replace entity @p weapon.mainhand with {_item_id(player['hand'])}")
    if player.get("offhand"):
        setup.append(f"item replace entity @p weapon.offhand with {_item_id(player['offhand'])}")
    armor = player.get("armor")
    if isinstance(armor, dict):
        for slot in ("head", "chest", "legs", "feet"):
            if armor.get(slot):
                setup.append(f"item replace entity @p armor.{slot} with {_item_id(armor[slot])}")
    elif isinstance(armor, list):
        for slot, item in zip(("head", "chest", "legs", "feet"), armor):
            if item:
                setup.append(f"item replace entity @p armor.{slot} with {_item_id(item)}")
    hotbar = player.get("hotbar")
    if isinstance(hotbar, list):
        for idx, item in enumerate(hotbar[:9]):
            if item:
                setup.append(f"item replace entity @p hotbar.{idx} with {_item_id(item)}")
    elif isinstance(hotbar, dict):
        for idx, item in hotbar.items():
            if item:
                setup.append(f"item replace entity @p hotbar.{int(idx)} with {_item_id(item)}")


def _mob_snbt(m: dict[str, Any], mob_type: str, player_pos: list[float]) -> str:
    at = [float(v) for v in m.get("at", [0, 0, 0])]
    tags = []
    if m.get("id"):
        tags.append(str(m["id"]))
    for tg in m.get("tags", []):
        if str(tg) not in tags:
            tags.append(str(tg))
    if m.get("tag") and str(m["tag"]) not in tags:
        tags.append(str(m["tag"]))

    yaw = m.get("yaw")
    if yaw is None and m.get("face") is not None:
        face = m["face"]
        target_pt = player_pos if face == "player" else [float(v) for v in face]
        yaw = _yaw_between(at[0], at[2], target_pt[0], target_pt[2])

    fields: list[str] = ["PersistenceRequired:1b"]
    if tags:
        fields.append("Tags:[" + ",".join(f'"{t}"' for t in tags) + "]")
    if yaw is not None:
        pitch = float(m.get("pitch", 0.0))
        fields.append(f"Rotation:[{float(yaw):.1f}f,{pitch:.1f}f]")
    if m.get("no_ai") or m.get("ai") is False:
        fields.append("NoAI:1b")
    if m.get("silent"):
        fields.append("Silent:1b")
    if m.get("invulnerable"):
        fields.append("Invulnerable:1b")
    if m.get("name"):
        fields.append(f'CustomName:{{text:"{str(m["name"]).replace(chr(34), "")}"}}')
        fields.append("CustomNameVisible:1b")
    if m.get("hand") or m.get("offhand"):
        main_h = f'{{id:"{_item_id(m["hand"])}",count:1}}' if m.get("hand") else "{}"
        off_h = f'{{id:"{_item_id(m["offhand"])}",count:1}}' if m.get("offhand") else "{}"
        fields.append(f"HandItems:[{main_h},{off_h}]")
    if isinstance(m.get("armor"), dict):
        arm = m["armor"]
        slots = [
            f'{{id:"{_item_id(arm[k])}",count:1}}' if arm.get(k) else "{}"
            for k in ("feet", "legs", "chest", "head")
        ]
        fields.append("ArmorItems:[" + ",".join(slots) + "]")

    base_type = mob_type.replace("minecraft:", "")
    if base_type == "warden" and not m.get("dig", False):
        fields.append('Brain:{memories:{"minecraft:dig_cooldown":{value:{},ttl:24000L}}}')
    if m.get("nbt"):
        extra = str(m["nbt"]).strip()
        if extra.startswith("{") and extra.endswith("}"):
            extra = extra[1:-1].strip()
        if extra:
            fields.append(extra)
    return "{" + ",".join(fields) + "}"


def _expand_mobs(plan: dict[str, Any], setup: list[str], watch: list[str]) -> dict[str, list[float]]:
    player_pos = [float(v) for v in (plan.get("player") or {}).get("pos", [0, 0, 0])]
    mob_positions: dict[str, list[float]] = {}
    need_no_push = bool(plan.get("no_push"))
    no_push_tags: list[str] = []

    for idx, m in enumerate(plan.get("mobs") or []):
        mtype = str(m["type"]).replace("minecraft:", "")
        at = [float(v) for v in m.get("at", [0, 0, 0])]
        mid = str(m.get("id") or f"mob_{idx + 1}")
        m_copy = dict(m, id=mid)
        snbt = _mob_snbt(m_copy, mtype, player_pos)
        setup.append(f"summon minecraft:{mtype} ~{at[0]:.3f} ~{at[1]:.3f} ~{at[2]:.3f} {snbt}")
        if mtype not in [w.replace("minecraft:", "") for w in watch]:
            watch.append(mtype)
        mob_positions[mid] = at
        if m.get("no_push") or plan.get("no_push"):
            need_no_push = True
            no_push_tags.append(mid)

    if need_no_push:
        setup.extend([
            "team add se_player",
            "team add se_mobs",
            "team modify se_player collisionRule never",
            "team modify se_mobs collisionRule never",
            "team join se_player @a",
        ])
        if plan.get("no_push"):
            setup.append("team join se_mobs @e[type=!player]")
        else:
            for tg in no_push_tags:
                setup.append(f"team join se_mobs @e[tag={tg}]")

    for pe in plan.get("people") or []:
        if pe.get("id"):
            mob_positions[str(pe["id"])] = [float(v) for v in pe.get("at", [0, 0, 0])]

    return mob_positions


def _expand_set(plan: dict[str, Any], setup: list[str], props: list[dict[str, Any]]) -> None:
    for idx, item in enumerate(plan.get("set") or []):
        if "floor" in item:
            a = item.get("from", [-6, -6])
            b = item.get("to", [6, 6])
            y = int(item.get("y", -1))
            if len(a) == 2 and len(b) == 2:
                x1, z1 = int(a[0]), int(a[1])
                x2, z2 = int(b[0]), int(b[1])
                y1, y2 = y, y
            else:
                x1, y1, z1 = int(a[0]), int(a[1]), int(a[2])
                x2, y2, z2 = int(b[0]), int(b[1]), int(b[2])
            setup.append(f"fill ~{x1} ~{y1} ~{z1} ~{x2} ~{y2} ~{z2} {item['floor']}")
        elif "platform" in item:
            at = [int(round(v)) for v in item.get("at", [0, 0, 0])]
            r = int(item.get("radius", 2))
            setup.append(
                f"fill ~{at[0] - r} ~{at[1] - 1} ~{at[2] - r} "
                f"~{at[0] + r} ~{at[1] - 1} ~{at[2] + r} {item['platform']}"
            )
        elif "wall" in item or "box" in item:
            blk = item.get("wall") or item.get("box")
            a = [int(round(v)) for v in item["from"]]
            b = [int(round(v)) for v in item["to"]]
            mode = " hollow" if item.get("hollow") else (" outline" if item.get("outline") else "")
            setup.append(f"fill ~{a[0]} ~{a[1]} ~{a[2]} ~{b[0]} ~{b[1]} ~{b[2]} {blk}{mode}")
        elif "block" in item:
            at = [int(round(v)) for v in item.get("at", [0, 0, 0])]
            setup.append(f"setblock ~{at[0]} ~{at[1]} ~{at[2]} {item['block']}")
        elif "pedestal" in item:
            at = [int(round(v)) for v in item.get("at", [0, 0, 0])]
            h = max(1, int(item.get("height", 2)))
            setup.append(
                f"fill ~{at[0]} ~{at[1]} ~{at[2]} ~{at[0]} ~{at[1] + h - 1} ~{at[2]} {item['pedestal']}"
            )
            if item.get("item") or item.get("display_block"):
                p: dict[str, Any] = {
                    "id": item.get("id") or f"pedestal_{idx + 1}",
                    "at": [at[0], at[1] + h + 0.35, at[2]],
                    "size": float(item.get("size", 1.2)),
                    "idle": item.get("idle", "bob spin"),
                    "in": {"t": int(item.get("t", 0)), "anim": "pop"},
                }
                if item.get("item"):
                    p["item"] = item["item"]
                else:
                    p["block"] = item["display_block"]
                if item.get("glint"):
                    p["glint"] = True
                if item.get("glow"):
                    p["glow"] = True
                props.append(p)


def _resolve_target_selector(target: str, known_ids: set[str]) -> str:
    t = str(target).strip()
    if t.startswith("tag:") or "#" in t or t in ("creeper", "zombie", "skeleton", "warden", "player"):
        return t
    if t in known_ids:
        return f"tag:{t}"
    return t


def _mob_event_from_action(
    a: dict[str, Any],
    known_ids: set[str],
    player_pos: list[float],
    mob_positions: dict[str, list[float]],
    seq_counter: list[int],
) -> tuple[list[dict[str, Any]], str | None]:
    """Translate a `target` action into Scene Engine `!` events. Returns (events, completion_event_id)."""
    target = _resolve_target_selector(a["target"], known_ids)
    kind = a["do"]
    timing: dict[str, Any] = {}
    if "t" in a:
        timing["t"] = a["t"]
    if "after" in a:
        timing["after"] = a["after"]
    if "delay" in a:
        timing["delay"] = a["delay"]

    def _pt(val: Any) -> list[float]:
        if val == "player":
            return player_pos
        if isinstance(val, str) and val in mob_positions:
            return mob_positions[val]
        return [float(v) for v in val]

    if kind == "walk":
        to = _pt(a["to"])
        speed = float(a.get("speed", 0.12))
        ev = {**timing, "cmd": f"!walkmob {target} {to[0]:.3f} {to[2]:.3f} {speed:.3f}"}
        if a.get("id"):
            ev["id"] = a["id"]
        return [ev], f"{target}.arrived"
    if kind == "face":
        pt = _pt(a["at"])
        ev = {**timing, "cmd": f"!face {target} {pt[0]:.3f} {pt[2]:.3f}"}
        eid = a.get("id") or f"mob_ev_{seq_counter[0]}"
        seq_counter[0] += 1
        ev["id"] = eid
        return [ev], eid
    if kind == "pose":
        ev = {**timing, "cmd": f"!pose {target} {str(a['pose']).upper()}"}
        eid = a.get("id") or f"mob_ev_{seq_counter[0]}"
        seq_counter[0] += 1
        ev["id"] = eid
        return [ev], eid
    if kind in ("path", "loop"):
        pts = [_pt(p) for p in a["points"]]
        ticks = int(a.get("ticks", max(20, len(pts) * 20)))
        cmd_name = "loop" if (kind == "loop" or a.get("loop")) else "path"
        coords = " ".join(f"{p[0]:.3f} {p[1]:.3f} {p[2]:.3f}" for p in pts)
        ev = {**timing, "cmd": f"!{cmd_name} {target} {ticks} {coords}"}
        if a.get("id"):
            ev["id"] = a["id"]
        return [ev], f"{target}.path_end"
    if kind == "charge":
        on = "1" if a.get("on", True) else "0"
        ev = {**timing, "cmd": f"!charge {target} {on}"}
        eid = a.get("id") or f"mob_ev_{seq_counter[0]}"
        seq_counter[0] += 1
        ev["id"] = eid
        return [ev], eid
    if kind == "aim":
        cmd = f"!aim {target}" if a.get("on", True) else f"!unaim {target}"
        ev = {**timing, "cmd": cmd}
        eid = a.get("id") or f"mob_ev_{seq_counter[0]}"
        seq_counter[0] += 1
        ev["id"] = eid
        return [ev], eid
    raise SystemExit(f"unknown target action '{kind}' for target '{a['target']}'")


def _expand_actions(
    plan: dict[str, Any],
    events: list[dict[str, Any]],
    known_ids: set[str],
    mob_positions: dict[str, list[float]],
) -> list[dict[str, Any]]:
    player_pos = [float(v) for v in (plan.get("player") or {}).get("pos", [0, 0, 0])]
    cur_pos = list(player_pos)
    out_actions: list[dict[str, Any]] = []
    seq_counter = [1]

    def _emit_action(a: dict[str, Any]) -> None:
        nonlocal cur_pos
        a = dict(a)
        if a.get("target"):
            if a.get("do") == "sequence":
                _emit_sequence(a, default_target=a["target"])
                return
            evs, _ = _mob_event_from_action(a, known_ids, player_pos, mob_positions, seq_counter)
            events.extend(evs)
            return

        kind = a.get("do")
        if kind == "sequence":
            _emit_sequence(a, default_target=None)
            return

        if kind == "path":
            pts = a.get("points") or []
            if not pts:
                raise SystemExit("action 'path' requires non-empty 'points'")
            base_id = a.get("id") or f"path_{seq_counter[0]}"
            seq_counter[0] += 1
            for idx, pt in enumerate(pts):
                step = {k: v for k, v in a.items() if k not in ("points", "do", "id", "t", "after", "delay")}
                step["do"] = "sprint" if a.get("sprint") else "walk"
                step["to"] = pt
                is_last = idx == len(pts) - 1
                step_id = base_id if is_last else f"{base_id}_{idx}"
                step["id"] = step_id
                if idx == 0:
                    for tk in ("t", "after", "delay"):
                        if tk in a:
                            step[tk] = a[tk]
                else:
                    step["after"] = f"{base_id}_{idx - 1}.arrived"
                cur_pos = [float(v) for v in pt]
                out_actions.append(step)
            return

        if kind in ("walk", "sprint") and "by" in a and "to" not in a:
            delta = [float(v) for v in a.pop("by")]
            a["to"] = [round(cur_pos[i] + delta[i], 3) for i in range(3)]
        if kind in ("walk", "sprint") and "to" in a:
            cur_pos = [float(v) for v in a["to"]]
        out_actions.append(a)

    def _emit_sequence(seq: dict[str, Any], default_target: str | None) -> None:
        seq_id = seq.get("id") or f"seq_{seq_counter[0]}"
        seq_counter[0] += 1
        prev_trigger: str | None = None
        carry_delay = int(seq.get("delay", 0))
        steps = seq.get("steps") or []
        action_steps = [s for s in steps if "do" in s]
        seen_actions = 0

        for idx, raw_step in enumerate(steps):
            if "do" not in raw_step:
                carry_delay += int(raw_step.get("wait", 0))
                continue
            seen_actions += 1
            is_last = seen_actions == len(action_steps)
            st = dict(raw_step)
            wait = int(st.pop("wait", 0))
            total_delay = carry_delay + wait
            carry_delay = 0

            if default_target and not st.get("target"):
                st["target"] = default_target

            if prev_trigger is None:
                if "t" in seq:
                    st["t"] = int(seq["t"]) + total_delay
                elif "after" in seq:
                    st["after"] = seq["after"]
                    if total_delay:
                        st["delay"] = total_delay
                else:
                    st["t"] = total_delay
            else:
                st["after"] = prev_trigger
                if total_delay:
                    st["delay"] = total_delay

            step_id = st.get("id") or (seq_id if is_last and st.get("do") in ("walk", "sprint", "mine") and not st.get("target") else f"{seq_id}_{idx}")
            st["id"] = step_id

            if st.get("target"):
                evs, done_trigger = _mob_event_from_action(st, known_ids, player_pos, mob_positions, seq_counter)
                events.extend(evs)
                prev_trigger = done_trigger
                if is_last and seq.get("id"):
                    events.append({"after": done_trigger, "cmd": "!mark", "id": seq["id"]})
            else:
                _emit_action(st)
                dk = st.get("do")
                if dk in ("walk", "sprint", "path"):
                    prev_trigger = f"{step_id}.arrived"
                elif dk == "mine":
                    prev_trigger = f"{step_id}.mined"
                else:
                    prev_trigger = step_id
                    if is_last and seq.get("id") and step_id != seq["id"]:
                        events.append({"after": prev_trigger, "cmd": "!mark", "id": seq["id"]})

    for a in plan.get("actions") or []:
        _emit_action(a)
    return out_actions


# ------------------------------------------------------------------ basic model presets (visuals)

def assembly(v: dict[str, Any]) -> dict[str, Any]:
    """Simple multi-part block/item model that moves/rotates rigidly without manual quaternion math."""
    import kit

    rid = str(v["id"])
    at = [float(x) for x in v.get("at", [0, 0, 0])]
    t0 = int(v.get("t", 0))
    until = int(v.get("until", t0 + 120))
    pieces = []
    for idx, part in enumerate(v.get("parts") or []):
        blk = part.get("block") or part.get("item") or "stone"
        off = [float(x) for x in part.get("at", [0, 0, 0])]
        sc = [float(x) for x in part.get("scale", [1, 1, 1])]
        size = float(part.get("size", 1.0))
        sc = [s * size for s in sc]
        rot = [float(x) for x in part.get("rot", [0, 0, 0])]
        mq = kit.q_engine(rot[0], rot[1], rot[2])
        c0 = (at[0] + off[0], at[1] + off[1] + sc[1] * 0.5, at[2] + off[2])
        pieces.append(kit.Piece(blk, (idx, 0, 0), c0, tuple(sc), mq))

    if not pieces:
        return {"props": []}

    parts_map = {"all": {p.cell for p in pieces}}
    moves = []
    if v.get("move"):
        mv = dict(v["move"])
        moves.append({
            "type": "move",
            "part": "all",
            "t": int(mv.get("t", t0)),
            "ticks": int(mv.get("ticks", 20)),
            "ease": mv.get("ease", "inout"),
            "by": [float(x) for x in mv.get("by", [0, 0, 0])],
        })
    if v.get("rot"):
        rv = dict(v["rot"])
        angle = float(rv.get("angle", 90))
        axis = [float(x) for x in rv.get("axis", [0, 1, 0])]
        piv = [float(x) for x in rv.get("pivot", [0, 0, 0])]
        moves.append({
            "type": "turn",
            "part": "all",
            "t": int(rv.get("t", t0)),
            "ticks": int(rv.get("ticks", 20)),
            "ease": rv.get("ease", "inout"),
            "axis": axis,
            "angle": angle,
            "pivot": piv,
        })
    for mv in v.get("moves") or []:
        m = dict(mv)
        m.setdefault("part", "all")
        moves.append(m)

    t1 = max([until] + [int(m.get("t", t0)) + int(m.get("ticks", 10)) for m in moves])
    keys, _ = kit.solve(pieces, parts_map, moves, at, t0, t1)
    extra_fn = (lambda _i, _pc: {"out": dict(v["out"])}) if v.get("out") else (lambda _i, _pc: {})
    props = kit.piece_props(rid, pieces, keys, t0, extra_fn)
    if v.get("in"):
        for p in props:
            p["in"] = dict(v["in"])
    return {"props": props}


def hinge(v: dict[str, Any]) -> dict[str, Any]:
    """A door, gate, trapdoor, or lid that swings smoothly around its edge."""
    import kit

    rid = str(v["id"])
    at = [float(x) for x in v.get("at", [0, 0, 0])]
    size = [float(x) for x in v.get("size", [1, 2, 0.2])]
    blk = v.get("block", "oak_planks")
    t0 = int(v.get("t", 0))
    open_t = int(v.get("open_t", t0 + 10))
    ticks = int(v.get("ticks", 14))
    angle = float(v.get("angle", 90))
    side = str(v.get("hinge", "left")).lower()

    w, h, d = size
    # Piece centered at local [0, h/2, 0] relative to at
    pc = kit.Piece(blk, (0, 0, 0), (at[0], at[1] + h * 0.5, at[2]), (w, h, d), kit.I)
    if side == "left":
        axis, piv = [0, 1, 0], [-w * 0.5, 0, 0]
    elif side == "right":
        axis, piv = [0, 1, 0], [w * 0.5, 0, 0]
    elif side == "bottom":
        axis, piv = [1, 0, 0], [0, 0, d * 0.5]
    elif side == "top":
        axis, piv = [1, 0, 0], [0, h, d * 0.5]
    else:
        axis, piv = [0, 1, 0], [0, 0, 0]

    moves = [{"type": "turn", "part": "all", "t": open_t, "ticks": ticks, "ease": v.get("ease", "inout"), "axis": axis, "angle": angle, "pivot": piv}]
    if v.get("close_t") is not None:
        moves.append({"type": "turn", "part": "all", "t": int(v["close_t"]), "ticks": ticks, "ease": v.get("ease", "inout"), "axis": axis, "angle": -angle, "pivot": piv})
    t1 = max(open_t + ticks + 5, int(v.get("until", open_t + ticks + 30)))
    keys, _ = kit.solve([pc], {"all": {(0, 0, 0)}}, moves, at, t0, t1)
    props = kit.piece_props(rid, [pc], keys, t0)
    if v.get("in"):
        for p in props:
            p["in"] = dict(v["in"])
    return {"props": props}


def bridge(v: dict[str, Any]) -> dict[str, Any]:
    """Blocks popping/growing in along a line from `from` to `to` and turning into real blocks."""
    a = [int(round(x)) for x in v["from"]]
    b = [int(round(x)) for x in v["to"]]
    blk = v.get("block", "oak_planks")
    t0 = int(v.get("t", 0))
    every = max(1, int(v.get("every", 3)))
    anim = v.get("anim", "pop")
    sound = v.get("sound", "block.wood.place")

    dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    steps = max(abs(dx), abs(dy), abs(dz), 1)
    pts: list[tuple[int, int, int]] = []
    for i in range(steps + 1):
        u = i / steps
        pt = (int(round(a[0] + dx * u)), int(round(a[1] + dy * u)), int(round(a[2] + dz * u)))
        if not pts or pts[-1] != pt:
            pts.append(pt)

    props = []
    for idx, (x, y, z) in enumerate(pts):
        props.append({
            "id": f"{v['id']}_{idx}",
            "block": blk,
            "at": [x, y, z],
            "in": {"t": t0 + idx * every, "anim": anim},
            "becomes": blk,
            "sound": sound if idx % 2 == 0 else None,
        })
    for p in props:
        if p["sound"] is None:
            p.pop("sound")
    end_t = t0 + max(0, len(pts) - 1) * every + 8
    return {"props": props, "events": [{"t": end_t, "cmd": "!mark", "id": f"{v['id']}.done"}]}


def puppet(v: dict[str, Any]) -> dict[str, Any]:
    """Simple articulated 6-part Minecraft character figure (head, body, arms, legs) with easy motion presets."""
    rid = str(v["id"])
    at = [float(x) for x in v.get("at", [0, 0, 0])]
    t0 = int(v.get("t", 0))
    size = float(v.get("size", 1.0))
    yaw = float(v.get("yaw", 0.0))
    motion = str(v.get("motion", "idle")).lower()   # idle | wave | nod | walk
    dur = int(v.get("ticks", 40))

    head_blk = v.get("head", "carved_pumpkin")
    body_blk = v.get("body", "blue_concrete")
    arm_blk = v.get("arms", v.get("limbs", "light_blue_concrete"))
    leg_blk = v.get("legs", v.get("limbs", "gray_concrete"))

    s = size
    rad = math.radians(yaw)
    ca, sa = math.cos(rad), math.sin(rad)

    def _rot_xz(ox: float, oz: float) -> tuple[float, float]:
        return ox * ca - oz * sa, ox * sa + oz * ca

    def _part(name: str, blk: str, ox: float, oy: float, oz: float, sc: list[float], piv: list[float], keys: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        rx, rz = _rot_xz(ox * s, oz * s)
        p: dict[str, Any] = {
            "id": f"{rid}_{name}",
            "block": blk,
            "at": [round(at[0] + rx, 3), round(at[1] + oy * s, 3), round(at[2] + rz, 3)],
            "scale": [round(x * s, 3) for x in sc],
            "yaw": yaw,
            "pivot": [round(x * s, 3) for x in piv],
            "in": {"t": t0, "anim": v.get("anim", "pop")},
        }
        if keys:
            p["keys"] = keys
        if v.get("out"):
            p["out"] = dict(v["out"])
        return p

    head_keys = None
    rarm_keys = None
    larm_keys = None
    rleg_keys = None
    lleg_keys = None

    if motion == "wave":
        rarm_keys = [
            {"t": 0, "rot": [0, 0, 0]},
            {"t": 6, "rot": [-150, 0, 15]},
            {"t": 12, "rot": [-150, 0, -20]},
            {"t": 18, "rot": [-150, 0, 15]},
            {"t": 24, "rot": [-150, 0, -20]},
            {"t": 30, "rot": [0, 0, 0]},
        ]
    elif motion == "nod":
        head_keys = [
            {"t": 0, "rot": [0, 0, 0]},
            {"t": 6, "rot": [22, 0, 0]},
            {"t": 12, "rot": [-5, 0, 0]},
            {"t": 18, "rot": [22, 0, 0]},
            {"t": 24, "rot": [0, 0, 0]},
        ]
    elif motion == "walk":
        steps = max(4, dur // 6)
        larm_keys, rarm_keys, lleg_keys, rleg_keys = [], [], [], []
        for k in range(steps + 1):
            tk = int(round(k * dur / steps))
            ang = 32 * math.sin(k * math.pi)
            larm_keys.append({"t": tk, "rot": [round(ang, 1), 0, 0]})
            rarm_keys.append({"t": tk, "rot": [round(-ang, 1), 0, 0]})
            lleg_keys.append({"t": tk, "rot": [round(-ang, 1), 0, 0]})
            rleg_keys.append({"t": tk, "rot": [round(ang, 1), 0, 0]})

    props = [
        _part("leg_l", leg_blk, -0.14, 0.0, 0.0, [0.24, 0.75, 0.24], [0, 0.75, 0], lleg_keys),
        _part("leg_r", leg_blk, 0.14, 0.0, 0.0, [0.24, 0.75, 0.24], [0, 0.75, 0], rleg_keys),
        _part("body", body_blk, 0.0, 0.75, 0.0, [0.52, 0.75, 0.26], [0, 0.375, 0]),
        _part("arm_l", arm_blk, -0.39, 0.75, 0.0, [0.24, 0.75, 0.24], [0, 0.70, 0], larm_keys),
        _part("arm_r", arm_blk, 0.39, 0.75, 0.0, [0.24, 0.75, 0.24], [0, 0.70, 0], rarm_keys),
        _part("head", head_blk, 0.0, 1.50, 0.0, [0.5, 0.5, 0.5], [0, 0.0, 0], head_keys),
    ]
    return {"props": props}


CHOREO_TYPES = {
    "assembly": assembly,
    "hinge": hinge,
    "bridge": bridge,
    "puppet": puppet,
}


def needs_expand(plan: dict[str, Any]) -> bool:
    """Return True if *plan* uses any visuals, camera moves, presets, or choreo sugar."""
    if plan.get("visuals") or any(k in plan for k in _SUGAR_PLAN_KEYS):
        return True
    player = plan.get("player") or {}
    if any(k in player for k in _PLAYER_GEAR_KEYS):
        return True
    for c in plan.get("cameras") or []:
        if isinstance(c, dict) and ("move" in c or "preset" in c):
            return True
    for a in plan.get("actions") or []:
        if isinstance(a, dict) and (a.get("do") in _SUGAR_ACTION_KINDS or "target" in a or "by" in a):
            return True
    return False


def expand_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Expand player gear, mobs, set geometry, models, action sugar, and camera presets."""
    out = copy.deepcopy(plan)
    setup: list[str] = list(out.get("setup") or [])
    watch: list[str] = list(out.get("watch") or [])
    events: list[dict[str, Any]] = list(out.get("events") or [])
    props: list[dict[str, Any]] = list(out.get("props") or [])
    visuals_list: list[dict[str, Any]] = list(out.get("visuals") or [])

    player = out.get("player") or {}
    if player:
        _expand_player_gear(player, setup)

    mob_positions = _expand_mobs(out, setup, watch)
    _expand_set(out, setup, props)

    for idx, m in enumerate(out.get("models") or []):
        item = dict(m)
        item.setdefault("id", f"model_{idx + 1}")
        item.setdefault("type", "assembly")
        visuals_list.append(item)

    known_ids = set(mob_positions.keys())
    if out.get("actions"):
        out["actions"] = _expand_actions(out, events, known_ids, mob_positions)

    player_pos = [float(v) for v in player.get("pos", [0, 0, 0])]
    for c in out.get("cameras") or []:
        if not isinstance(c, dict):
            continue
        preset_name = c.pop("preset", None)
        if preset_name:
            if preset_name not in CAMERA_PRESETS:
                raise SystemExit(
                    f"camera '{c.get('name', '?')}': unknown preset '{preset_name}' "
                    f"(presets: {', '.join(CAMERA_PRESETS)})"
                )
            fr = dict(c.get("frame") or {})
            for k, v in CAMERA_PRESETS[preset_name].items():
                fr.setdefault(k, copy.deepcopy(v))
            fr.setdefault("subjects", ["player"])
            c["frame"] = fr
        if "move" in c and isinstance(c.get("subject"), str):
            subj = c["subject"]
            if subj == "player":
                c["subject"] = [player_pos[0], player_pos[1] + 1.0, player_pos[2]]
            elif subj in mob_positions:
                mp = mob_positions[subj]
                c["subject"] = [mp[0], mp[1] + 1.0, mp[2]]

    if setup:
        out["setup"] = setup
    if watch:
        out["watch"] = watch
    if events:
        out["events"] = events
    if props:
        out["props"] = props
    if visuals_list:
        out["visuals"] = visuals_list

    for k in _SUGAR_PLAN_KEYS:
        out.pop(k, None)
    if isinstance(out.get("player"), dict):
        for k in _PLAYER_GEAR_KEYS:
            out["player"].pop(k, None)
    return out
