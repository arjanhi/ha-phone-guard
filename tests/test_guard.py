from pathlib import Path
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "phone_guard" / "rootfs" / "opt" / "phone_guard"
sys.path.insert(0, str(SRC))

from guard import GuardPolicy, format_outbound_number, normalize_number  # noqa: E402
from render_config import (  # noqa: E402
    ConfigError,
    build_extensions,
    build_pjsip,
    runtime_policy,
    validate_options,
)


class NumberNormalizationTests(unittest.TestCase):
    def test_dutch_mobile_variants_match(self):
        expected = "+31612345678"
        for raw in (
            "0612345678",
            "06 12345678",
            "0031612345678",
            "31612345678",
            "+31612345678",
            "+31 (6) 1234-5678",
        ):
            self.assertEqual(normalize_number(raw, "31"), expected)

    def test_short_codes_stay_short(self):
        self.assertEqual(normalize_number("112", "31"), "112")
        self.assertEqual(normalize_number("12345", "31"), "12345")

    def test_anonymous_and_invalid_are_empty(self):
        for raw in ("", "anonymous", "Unavailable", "abc", "+31abc"):
            self.assertEqual(normalize_number(raw, "31"), "")

    def test_sip_uri(self):
        self.assertEqual(
            normalize_number("sip:+31612345678@example.net;user=phone", "31"),
            "+31612345678",
        )


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.policy = GuardPolicy(
            {
                "country_code": "31",
                "outbound_format": "e164_plus",
                "incoming": {"+31612345678": "Jan"},
                "outgoing": {"+31209876543": "Huisarts"},
                "emergency": {"112": "Emergency"},
            }
        )

    def test_incoming_exact_allow(self):
        result = self.policy.check("in", "0612345678")
        self.assertTrue(result.allowed)
        self.assertEqual(result.label, "Jan")
        self.assertEqual(result.reason, "incoming_allowlist")

    def test_incoming_default_deny(self):
        result = self.policy.check("in", "0611111111")
        self.assertFalse(result.allowed)
        self.assertEqual(result.reason, "no_match")

    def test_outgoing_exact_allow(self):
        result = self.policy.check("out", "0209876543")
        self.assertTrue(result.allowed)
        self.assertEqual(result.dial_number, "+31209876543")

    def test_emergency_list_is_explicit(self):
        self.assertTrue(self.policy.check("out", "112").allowed)
        no_emergency = GuardPolicy(
            {
                "country_code": "31",
                "outbound_format": "e164_plus",
                "incoming": {},
                "outgoing": {},
                "emergency": {},
            }
        )
        self.assertFalse(no_emergency.check("out", "112").allowed)

    def test_outbound_formats(self):
        number = "+31612345678"
        self.assertEqual(format_outbound_number(number, "e164_plus", "31"), number)
        self.assertEqual(format_outbound_number(number, "e164_no_plus", "31"), "31612345678")
        self.assertEqual(format_outbound_number(number, "national", "31"), "0612345678")


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(ROOT / "tests" / "sample_options.json", encoding="utf-8") as handle:
            cls.options = json.load(handle)

    def test_sample_options_validate(self):
        config = validate_options(self.options)
        self.assertEqual(config["incoming"], {"+31612345678": "Jan"})
        self.assertIn("112", config["emergency"])

    def test_generated_pjsip_contains_restricted_contexts(self):
        config = validate_options(self.options)
        pjsip = build_pjsip(config)
        self.assertIn("context=from-phone", pjsip)
        self.assertIn("context=from-provider", pjsip)
        self.assertIn("line=yes", pjsip)
        self.assertIn("match=203.0.113.10", pjsip)

    def test_generated_dialplan_checks_before_dial(self):
        config = validate_options(self.options)
        dialplan = build_extensions(config)
        out_check = dialplan.index("AGI(phone_guard.py,check,out")
        out_dial = dialplan.index("Dial(PJSIP/${PG_DIAL_NUMBER}@provider")
        in_check = dialplan.index("AGI(phone_guard.py,check,in")
        in_dial = dialplan.index("PJSIP_DIAL_CONTACTS(1001)")
        self.assertLess(out_check, out_dial)
        self.assertLess(in_check, in_dial)

    def test_runtime_policy_does_not_contain_secrets(self):
        config = validate_options(self.options)
        runtime = json.dumps(runtime_policy(config))
        self.assertNotIn("provider-secret", runtime)
        self.assertNotIn("correct-horse-battery-staple", runtime)

    def test_duplicate_normalized_number_is_rejected(self):
        options = json.loads(json.dumps(self.options))
        options["incoming_numbers"].append({"name": "Duplicate", "number": "+31612345678"})
        with self.assertRaises(ConfigError):
            validate_options(options)

    def test_default_phone_password_is_rejected(self):
        options = json.loads(json.dumps(self.options))
        options["phone_password"] = "CHANGE-ME-TO-A-LONG-PASSWORD"
        with self.assertRaises(ConfigError):
            validate_options(options)


if __name__ == "__main__":
    unittest.main()
