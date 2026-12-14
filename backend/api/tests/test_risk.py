from django.test import SimpleTestCase

from api.risk import (HIGH, LOW, MODERATE, NO_TRAVEL, SEVERE, classify, rain_level, snow_level, wind_level)


class ThresholdTests(SimpleTestCase):
    def test_wind_boundaries(self):
        cases = [(0, LOW), (24.9, LOW), (25, MODERATE), (34.9, MODERATE), (35, HIGH), (44.9, HIGH),
                 (45, SEVERE), (54.9, SEVERE), (55, NO_TRAVEL), (80, NO_TRAVEL)]
        for mph, expected in cases:
            self.assertEqual(wind_level(mph), expected, mph)

    def test_rain_boundaries(self):
        cases = [(0.09, LOW), (0.10, MODERATE), (0.24, MODERATE), (0.25, HIGH), (0.49, HIGH),
                 (0.50, SEVERE), (1.00, SEVERE), (1.01, NO_TRAVEL)]
        for v, expected in cases:
            self.assertEqual(rain_level(v), expected, v)

    def test_snow_boundaries(self):
        cases = [(0.4, LOW), (0.5, MODERATE), (0.99, MODERATE), (1.0, HIGH), (1.99, HIGH),
                 (2.0, SEVERE), (3.0, SEVERE), (3.01, NO_TRAVEL)]
        for v, expected in cases:
            self.assertEqual(snow_level(v), expected, v)


class LoadRuleTests(SimpleTestCase):
    def test_wind_55_is_no_travel_for_any_load(self):
        self.assertEqual(classify(55, 0, 0, 1_000)["level"], NO_TRAVEL)

    def test_wind_45_to_54_heavy_load_is_no_travel(self):
        self.assertEqual(classify(50, 0, 0, 30_001)["level"], NO_TRAVEL)
        self.assertEqual(classify(50, 0, 0, 30_000)["level"], SEVERE)  # not "above" 30,000

    def test_wind_35_to_44_very_heavy_load_is_severe(self):
        self.assertEqual(classify(40, 0, 0, 40_001)["level"], SEVERE)
        self.assertEqual(classify(40, 0, 0, 40_000)["level"], HIGH)    # not "above" 40,000
        self.assertTrue(classify(40, 0, 0, 40_001)["load_adjusted"])

    def test_load_rule_does_not_lower_other_hazards(self):
        self.assertEqual(classify(40, 1.5, 0, 50_000)["level"], NO_TRAVEL)  # rain dominates

    def test_overall_is_worst_hazard(self):
        r = classify(10, 0.3, 2.5, 20_000)
        self.assertEqual(r["level"], SEVERE)
        self.assertEqual(r["drivers"], ["snow"])


class MissingDataTests(SimpleTestCase):
    """Missing weather must never be reported as Low/safe."""

    def test_all_missing_is_unknown_not_low(self):
        r = classify(None, None, None, 40_000)
        self.assertIsNone(r["level"])
        self.assertEqual(r["label"], "Unknown")
        self.assertEqual(r["missing"], ["wind", "rain", "snow"])

    def test_calm_known_values_with_one_missing_is_unknown(self):
        r = classify(5, 0, None, 10_000)
        self.assertIsNone(r["level"])
        self.assertEqual(r["lower_bound"], LOW)

    def test_missing_value_cannot_hide_a_known_no_travel(self):
        r = classify(60, None, None, 10_000)
        self.assertEqual(r["level"], NO_TRAVEL)

    def test_known_severe_with_missing_value_stays_unknown(self):
        r = classify(50, None, 0, 10_000)  # could still be No Travel once the missing value is known
        self.assertIsNone(r["level"])
        self.assertEqual(r["lower_bound"], SEVERE)
