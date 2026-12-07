"""Tests for engine/tools/choreo.py (mobs, player gear, sets, models, action choreography, camera presets)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "engine" / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import choreo  # noqa: E402
import scene  # noqa: E402
import visuals  # noqa: E402


class TestChoreoExpansion(unittest.TestCase):
    def test_player_gear_mobs_and_set(self) -> None:
        plan = {
            "name": "choreo_test",
            "length": 120,
            "player": {
                "pos": [0, 0, -4],
                "hand": "diamond_sword",
                "offhand": "shield",
                "armor": {"head": "iron_helmet", "chest": "iron_chestplate"},
                "hotbar": ["diamond_pickaxe", "water_bucket"],
            },
            "mobs": [
                {"id": "guard", "type": "warden", "at": [0, 0, 4], "face": "player", "no_push": True},
                {"id": "c1", "type": "creeper", "at": [3, 0, 2], "ai": False},
            ],
            "set": [
                {"floor": "stone_bricks", "from": [-5, -5], "to": [5, 5]},
                {"pedestal": "quartz_block", "at": [0, 0, 0], "height": 2, "item": "diamond", "glint": True},
            ],
            "cameras": [
                {"name": "cam1", "from": 0, "to": 60, "preset": "two_shot", "frame": {"subjects": ["player", "warden"]}},
                {"name": "cam2", "move": "orbit", "subject": "guard", "from": 60, "to": 120},
            ],
        }
        self.assertTrue(choreo.needs_expand(plan))
        expanded = visuals.expand(plan)

        setup_str = "\n".join(expanded["setup"])
        self.assertIn("item replace entity @p weapon.mainhand with minecraft:diamond_sword", setup_str)
        self.assertIn("item replace entity @p weapon.offhand with minecraft:shield", setup_str)
        self.assertIn("item replace entity @p armor.head with minecraft:iron_helmet", setup_str)
        self.assertIn("item replace entity @p hotbar.1 with minecraft:water_bucket", setup_str)
        self.assertIn("summon minecraft:warden ~0.000 ~0.000 ~4.000", setup_str)
        self.assertIn("minecraft:dig_cooldown", setup_str)
        self.assertIn("NoAI:1b", setup_str)
        self.assertIn("team modify se_mobs collisionRule never", setup_str)
        self.assertIn("fill ~-5 ~-1 ~-5 ~5 ~-1 ~5 stone_bricks", setup_str)
        self.assertIn("fill ~0 ~0 ~0 ~0 ~1 ~0 quartz_block", setup_str)

        self.assertIn("warden", expanded["watch"])
        self.assertIn("creeper", expanded["watch"])
        self.assertTrue(any(p.get("item") == "diamond" and p.get("glint") for p in expanded["props"]))

        cam1, cam2 = expanded["cameras"]
        self.assertEqual(cam1["frame"]["size"], "full")
        self.assertEqual(cam1["frame"]["angle"], [28, 42])
        self.assertIn("keys", cam2)
        self.assertGreater(len(cam2["keys"]), 5)

    def test_actions_path_sequence_relative_and_target_mobs(self) -> None:
        plan = {
            "name": "move_test",
            "length": 140,
            "player": {"pos": [0, 0, -4]},
            "mobs": [{"id": "bob", "type": "zombie", "at": [2, 0, 2], "ai": False}],
            "actions": [
                {"t": 5, "do": "walk", "by": [0, 0, 2], "id": "step_in"},
                {"after": "step_in.arrived", "do": "path", "points": [[2, 0, -2], [2, 0, 0]], "sprint": True, "id": "flank"},
                {
                    "after": "flank.arrived",
                    "do": "sequence",
                    "id": "combo",
                    "steps": [
                        {"do": "look", "entity": "zombie"},
                        {"wait": 4, "do": "attack", "entity": "zombie"},
                    ],
                },
                {"t": 10, "target": "bob", "do": "sequence", "id": "mob_seq", "steps": [
                    {"do": "walk", "to": [0, 0, 2], "speed": 0.15},
                    {"do": "face", "at": "player"},
                    {"wait": 3, "do": "pose", "pose": "CROUCHING"},
                ]},
            ],
            "cameras": [{"name": "c", "from": 0, "to": 140, "preset": "hero_hook"}],
        }
        expanded = visuals.expand(plan)
        acts = expanded["actions"]
        self.assertEqual(acts[0]["to"], [0.0, 0.0, -2.0])
        self.assertEqual(acts[1]["do"], "sprint")
        self.assertEqual(acts[1]["to"], [2, 0, -2])
        self.assertEqual(acts[2]["id"], "flank")
        self.assertEqual(acts[2]["after"], "flank_0.arrived")
        self.assertEqual(acts[3]["do"], "look")
        self.assertEqual(acts[4]["do"], "attack")
        self.assertEqual(acts[4]["delay"], 4)

        cmds = [e["cmd"] for e in expanded["events"]]
        self.assertTrue(any(c.startswith("!walkmob tag:bob 0.000 2.000 0.150") for c in cmds))
        self.assertTrue(any(c.startswith("!face tag:bob 0.000 -4.000") for c in cmds))
        self.assertTrue(any(c == "!pose tag:bob CROUCHING" for c in cmds))

    def test_models_and_scene_check_integration(self) -> None:
        plan = {
            "name": "models_test",
            "length": 100,
            "models": [
                {"id": "bot", "type": "puppet", "at": [0, 0, 0], "motion": "wave"},
                {"id": "door", "type": "hinge", "at": [3, 0, 0], "size": [1, 2, 0.2], "hinge": "left", "angle": 90, "open_t": 15},
                {"id": "span", "type": "bridge", "from": [-2, 0, 3], "to": [2, 0, 3], "block": "oak_planks", "t": 10, "every": 2},
                {"id": "turret", "type": "assembly", "at": [-3, 0, 0], "parts": [{"block": "iron_block", "at": [0, 0, 0]}, {"block": "dispenser", "at": [0, 1, 0]}], "rot": {"angle": 90, "t": 20, "ticks": 12}},
            ],
            "cameras": [{"name": "wide", "from": 0, "to": 100, "preset": "orbit_reveal"}],
        }
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "models_test.json"
            p.write_text(json.dumps(plan), encoding="utf-8")
            loaded = scene.load_plans([str(p)], write_expanded=False)
            scene.validate_plans(loaded)
            d = loaded[0][2]
            prop_ids = {pr["id"] for pr in d["props"]}
            self.assertIn("bot_head", prop_ids)
            self.assertIn("bot_arm_r", prop_ids)
            self.assertTrue(any(pid.startswith("door_") for pid in prop_ids))
            self.assertTrue(any(pid.startswith("span_") for pid in prop_ids))
            self.assertTrue(any(pid.startswith("turret_") for pid in prop_ids))


if __name__ == "__main__":
    unittest.main()
