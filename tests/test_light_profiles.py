"""Offline tests of the capability profile model."""
import importlib.util
from pathlib import Path
import sys
import unittest

path = Path(__file__).resolve().parents[1] / "custom_components/smarttub_enhanced/light_profiles.py"
spec = importlib.util.spec_from_file_location("smarttub_light_profiles_test", path)
lp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lp
spec.loader.exec_module(lp)


class LightProfiles(unittest.TestCase):
    def test_exterior_all_levels(self):
        profile = lp.PROFILES["j375_exterior"]
        for i in range(101):
            expected = 0 if i == 0 else 33 if i <= 33 else 66 if i <= 66 else 100
            self.assertEqual(profile.map_intensity(i), expected)
        self.assertFalse(profile.effects)
        self.assertEqual(profile.mode_for_on(None, "PURPLE"), "ON")

    def test_interior_continuous(self):
        profile = lp.PROFILES["j375_interior"]
        self.assertTrue(profile.effects)
        for i in range(101):
            self.assertEqual(profile.map_intensity(i), i)
        self.assertEqual(profile.mode_for_on(None, "BLUE"), "BLUE")
        self.assertEqual(profile.mode_for_on(None, "UNKNOWN"), "RED")
        for mode in ("WHITE", "AMBER", "ON", "PARTY"):
            with self.assertRaises(ValueError):
                profile.mode_for_on(mode, None)

    def test_profile_is_explicit_per_spa_and_zone(self):
        opts = {lp.OPTION_PROFILES: {"spa1": {"2": "j375_exterior"}}}
        self.assertIs(lp.profile_for(opts, "spa1", 2), lp.PROFILES["j375_exterior"])
        self.assertIs(lp.profile_for(opts, "spa1", 1), lp.PROFILES["legacy"])
        self.assertIs(lp.profile_for(opts, "spa2", 2), lp.PROFILES["legacy"])

    def test_recover_unreadable_account_without_enabling_undiscovered_equipment(self):
        damaged = {lp.OPTION_PROFILES: None}
        profiles = lp.profiles_for_commissioning(damaged, "spa1", [1])
        profiles["spa1"]["1"] = "white_on_off"
        restored = {lp.OPTION_PROFILES: profiles}
        self.assertIs(lp.profile_for(restored, "spa1", 1), lp.PROFILES["white_on_off"])
        self.assertIs(lp.profile_for(restored, "spa1", 2), lp.INVALID_PROFILE)
        self.assertIs(lp.profile_for(restored, "spa2", 1), lp.INVALID_PROFILE)
        self.assertIsNone(damaged[lp.OPTION_PROFILES])

        # A later session can repair one more zone without lifting other restrictions.
        second = lp.profiles_for_commissioning(restored, "spa2", [1, 2])
        second["spa2"]["1"] = "j375_exterior"
        options = {lp.OPTION_PROFILES: second}
        self.assertIs(lp.profile_for(options, "spa2", 1), lp.PROFILES["j375_exterior"])
        for spa, zone in (("spa1", 2), ("spa2", 2), ("spa2", 3), ("spa3", 1)):
            self.assertFalse(lp.profile_for(options, spa, zone).modes)

    def test_healthy_draft_preserves_legacy_defaults_and_does_not_mutate_saved_options(self):
        stored = {lp.OPTION_PROFILES: {"spa1": {"1": "white_on_off"}}}
        draft = lp.profiles_for_commissioning(stored, "spa1", [1])
        draft["spa1"]["1"] = "j375_interior"
        self.assertIs(lp.profile_for(stored, "spa1", 1), lp.PROFILES["white_on_off"])
        self.assertIs(lp.profile_for({lp.OPTION_PROFILES: draft}, "spa1", 2), lp.PROFILES["legacy"])

    def test_malformed_profile_does_not_enable_legacy_modes(self):
        for profiles in (None, [], {"spa": None}, {"spa": []}):
            profile = lp.profile_for({lp.OPTION_PROFILES: profiles}, "spa", 1)
            self.assertFalse(profile.modes)
        for broken in (None, [], "unknown", {"modes": None}, {"modes": "ON"},
                       {"modes": [[], {}, None, "UNKNOWN"]}):
            opts = {lp.OPTION_PROFILES: {"spa": {"1": broken, "2": "j375_exterior"}}}
            profile = lp.profile_for(opts, "spa", 1)
            self.assertFalse(profile.modes)
            self.assertFalse(profile.has_dimming)
            self.assertIs(lp.profile_for(opts, "spa", 2), lp.PROFILES["j375_exterior"])

    def test_bad_dimming_evidence_keeps_only_known_modes(self):
        for fields in (
            {"steps": None, "dimming": "stepped"},
            {"effect_dimming": None, "dimming": "continuous"},
            {"dimming_assessment_version": [], "dimming": "continuous"},
            {"dimming_assessment_version": 3, "brightness_test_mode": [],
             "effect_dimming": {"RED": {"steps": None, "dimming": "stepped"}}},
            {"dimming_assessment_version": 3, "effect_dimming": {"RED": []}},
        ):
            raw = {"modes": ["RED", {}, "RED"], **fields}
            opts = {lp.OPTION_PROFILES: {"spa": {"1": raw}}}
            profile = lp.profile_for(opts, "spa", 1)
            self.assertEqual(profile.modes, ("RED",))
            self.assertFalse(profile.has_dimming)
            self.assertEqual(profile.default_mode, "RED")

    def test_on_off(self):
        profile = lp.PROFILES["white_on_off"]
        self.assertEqual(profile.map_intensity(0), 0)
        self.assertEqual(profile.map_intensity(1), 100)
        self.assertFalse(profile.effects)

    def test_commissioned_white_only_has_no_effects(self):
        profile = lp.profile_for({lp.OPTION_PROFILES: {"spa": {"1": {
            "modes": ["WHITE"], "default_mode": "WHITE", "dimming": "stepped",
            "steps": [33, 66, 100], "colour_changing": False,
        }}}}, "spa", 1)
        self.assertFalse(profile.effects)
        self.assertEqual(profile.default_mode, "WHITE")

    def test_per_effect_mapping(self):
        opts = {lp.OPTION_PROFILES: {"spa": {"1": {
            "modes": ["RED", "BLUE", "HIGH_SPEED_WHEEL", "LOW_SPEED_WHEEL"],
            "default_mode": "RED", "dimming": "continuous", "brightness_test_mode": "RED",
            "dimming_assessment_version": 2, "effect_dimming": {
                "RED": {"dimming": "continuous"},
                "HIGH_SPEED_WHEEL": {"dimming": "stepped", "steps": [33, 66, 100], "activation": "mode_only", "activation_verified": True},
                "LOW_SPEED_WHEEL": {"dimming": "unverified", "activation": "mode_only", "activation_verified": True, "activation_intensity": 60},
            },
        }}}}
        profile = lp.profile_for(opts, "spa", 1)
        self.assertTrue(profile.has_dimming)
        self.assertEqual(profile.capability("BLUE").map(42), 42)
        self.assertEqual(profile.capability("HIGH_SPEED_WHEEL").map(42), 66)
        self.assertFalse(profile.capability("LOW_SPEED_WHEEL").dimmable)
        self.assertEqual(profile.capability("LOW_SPEED_WHEEL").activation_intensity, 60)

    def test_old_commissioned_dynamic_is_unverified(self):
        opts = {lp.OPTION_PROFILES: {"spa": {"1": {
            "modes": ["RED", "HIGH_SPEED_WHEEL"], "dimming": "continuous", "default_mode": "RED",
        }}}}
        profile = lp.profile_for(opts, "spa", 1)
        self.assertTrue(profile.capability("RED").dimmable)
        self.assertFalse(profile.capability("HIGH_SPEED_WHEEL").dimmable)

    def test_mode_only_and_experimental(self):
        self.assertFalse(lp.parse_assessment({"dimming": "mode_only"}).dimmable)
        self.assertTrue(lp.parse_assessment({"dimming": "experimental"}).dimmable)
        self.assertEqual(lp.effect_label("HIGH_SPEED_WHEEL"), "Fast Wheel")
        self.assertEqual(lp.effect_mode("Fast Wheel"), "HIGH_SPEED_WHEEL")
        self.assertEqual(lp.effect_mode("high_speed_wheel"), "HIGH_SPEED_WHEEL")
        self.assertEqual(lp.effect_mode("low_speed_wheel"), "LOW_SPEED_WHEEL")
        self.assertEqual(lp.effect_mode("colorloop"), "HIGH_SPEED_COLOR_WHEEL")

    def test_presentation_and_aliases(self):
        for mode in lp.LEGACY_MODES:
            self.assertEqual(lp.effect_mode(lp.effect_label(mode)), mode)
            self.assertEqual(lp.effect_mode(mode.lower()), mode)
        self.assertEqual(lp.effect_label("RED"), "Red")
        self.assertEqual(lp.effect_label("GREEN"), "Green")
        self.assertEqual(lp.effect_label("COLOR_WHEEL"), "Colour Wheel")
        self.assertEqual(lp.effect_label("HIGH_SPEED_COLOR_WHEEL"), "Colour Loop")
        self.assertEqual(lp.effect_mode("colorloop"), "HIGH_SPEED_COLOR_WHEEL")
        self.assertEqual(lp.zone_name_key({"zoneType": "INTERIOR"}), "interior_light_zone")
        self.assertEqual(lp.zone_name_key({"zoneType": "EXTERIOR"}, True), "exterior_light_zone_numbered")
        self.assertEqual(lp.zone_name_key({"zone": 1}), "light_zone")
