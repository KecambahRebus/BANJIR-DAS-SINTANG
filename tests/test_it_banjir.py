import unittest

import numpy as np
import pandas as pd

from src.model.it_banjir import build_features


class BuildWokwiFeaturesTests(unittest.TestCase):
    def test_incomplete_history_keeps_available_values_and_marks_missing_features(self):
        dates = pd.date_range("2026-12-09", periods=2, freq="D")
        discharge = pd.Series([10.0, 14.0], index=dates)

        features = build_features(
            discharge,
            None,
            dates[-1],
            allow_incomplete=True,
        )

        self.assertEqual(features["q_stg_lag_0"], 14.0)
        self.assertEqual(features["q_stg_lag_1"], 10.0)
        self.assertEqual(features["q_stg_diff_1"], 4.0)
        self.assertEqual(features["q_stg_roll_mean_3"], 12.0)
        self.assertTrue(np.isnan(features["q_stg_lag_2"]))
        self.assertTrue(np.isnan(features["q_kh_lag_0"]))

    def test_incomplete_history_is_rejected_for_regular_glofas_prediction(self):
        dates = pd.date_range("2026-12-09", periods=2, freq="D")
        discharge = pd.Series([10.0, 14.0], index=dates)

        with self.assertRaisesRegex(ValueError, "butuh >= 8"):
            build_features(discharge, None, dates[-1])


if __name__ == "__main__":
    unittest.main()
