import unittest

import lamp
import lamp_actions


def state(
    *, power=True, lumens=450, kelvin=4000, auto=False, motion=False, daylight=False
):
    return lamp.State(power, lumens, kelvin, auto, motion, daylight)


class LampActionPlanTests(unittest.TestCase):
    def test_status_and_idempotent_power_commands(self):
        on = state(power=True)
        off = state(power=False)

        self.assertEqual(lamp_actions.plan(["status"], on), {})
        self.assertEqual(lamp_actions.plan(["status"], off), {})
        self.assertEqual(lamp_actions.plan(["on"], off), {"power": 1})
        self.assertEqual(lamp_actions.plan(["on"], on), {})
        self.assertEqual(lamp_actions.plan(["off"], on), {"power": 0})
        self.assertEqual(lamp_actions.plan(["off"], off), {})

    def test_brightness_steps_and_defaults(self):
        current = state(lumens=450)
        self.assertEqual(lamp_actions.plan(["brighter"], current), {"lumens": 550})
        self.assertEqual(lamp_actions.plan(["dimmer"], current), {"lumens": 350})
        self.assertEqual(
            lamp_actions.plan(["brighter", "250"], current), {"lumens": 700}
        )
        self.assertEqual(lamp_actions.plan(["dimmer", "200"], current), {"lumens": 250})

    def test_brightness_clamps_to_supported_range(self):
        self.assertEqual(
            lamp_actions.plan(["brighter"], state(lumens=950)), {"lumens": 1000}
        )
        self.assertEqual(
            lamp_actions.plan(["dimmer"], state(lumens=150)), {"lumens": 100}
        )
        self.assertEqual(lamp_actions.plan(["brighter"], state(lumens=1000)), {})
        self.assertEqual(lamp_actions.plan(["dimmer"], state(lumens=100)), {})

    def test_off_lamp_brightness_rules(self):
        off = state(power=False, lumens=450)
        self.assertEqual(
            lamp_actions.plan(["brighter"], off), {"power": 1, "lumens": 550}
        )
        self.assertEqual(lamp_actions.plan(["dimmer"], off), {})

    def test_direct_lumens_and_kelvin_settings(self):
        current = state()
        self.assertEqual(lamp_actions.plan(["lumens", "100"], current), {"lumens": 100})
        self.assertEqual(
            lamp_actions.plan(["lumens", "1000"], current), {"lumens": 1000}
        )
        self.assertEqual(
            lamp_actions.plan(["kelvin", "2700"], current), {"kelvin": 2700}
        )
        self.assertEqual(
            lamp_actions.plan(["kelvin", "6500"], current), {"kelvin": 6500}
        )

    def test_scenes_and_off_lamp_wakeup(self):
        current = state(motion=True, auto=True, daylight=True)
        off = state(power=False, motion=True, auto=True, daylight=True)

        self.assertEqual(lamp_actions.plan(["reading"], current), {"preset": 1})
        self.assertEqual(lamp_actions.plan(["relax"], current), {"preset": 2})
        self.assertEqual(lamp_actions.plan(["precision"], current), {"preset": 3})
        self.assertEqual(
            lamp_actions.plan(["gaming"], current), {"lumens": 250, "kelvin": 3500}
        )

        waking_scenes = {
            "reading": {"power": 1, "preset": 1},
            "relax": {"power": 1, "preset": 2},
            "precision": {"power": 1, "preset": 3},
            "gaming": {"power": 1, "lumens": 250, "kelvin": 3500},
        }
        for command, expected in waking_scenes.items():
            with self.subTest(off_scene=command):
                changes = lamp_actions.plan([command], off)
                self.assertEqual(changes, expected)
                self.assertEqual(next(iter(changes)), "power")

    def test_scenes_do_not_toggle_unrelated_sensors(self):
        current = state(motion=True, auto=False, daylight=True)
        for command in ("reading", "gaming", "relax", "precision"):
            with self.subTest(command=command):
                changes = lamp_actions.plan([command], current)
                self.assertNotIn("auto", changes)
                self.assertNotIn("motion", changes)
                self.assertNotIn("daylight", changes)

    def test_sensor_commands_change_only_the_requested_sensor(self):
        current = state(auto=False, motion=True, daylight=False)
        expected = {
            ("auto", "on"): {"auto": 1},
            ("auto", "off"): {"auto": 0},
            ("motion", "on"): {"motion": 1},
            ("motion", "off"): {"motion": 0},
            ("daylight", "on"): {"daylight": 1},
            ("daylight", "off"): {"daylight": 0},
        }
        for args, changes in expected.items():
            with self.subTest(args=args):
                self.assertEqual(lamp_actions.plan(list(args), current), changes)

    def test_invalid_commands_raise_even_when_lamp_is_off(self):
        off = state(power=False)
        invalid_commands = (
            [],
            ["unknown"],
            ["status", "extra"],
            ["on", "extra"],
            ["reading", "1"],
            ["lumens"],
            ["kelvin"],
            ["auto"],
            ["auto", "yes"],
            ["motion", "1"],
            ["daylight", "on", "extra"],
            ["brighter", "0"],
            ["dimmer", "-1"],
            ["brighter", "2.5"],
            ["lumens", "99"],
            ["lumens", "1001"],
            ["kelvin", "2699"],
            ["kelvin", "6501"],
        )
        for args in invalid_commands:
            with self.subTest(args=args), self.assertRaises(ValueError):
                lamp_actions.plan(args, off)


if __name__ == "__main__":
    unittest.main()
