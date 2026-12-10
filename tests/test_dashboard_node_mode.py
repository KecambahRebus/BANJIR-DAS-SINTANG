import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from psycopg.errors import UndefinedTable

from src.api import main
from src.api.main import level_from_wokwi_discharge
from src.db import queries


class WokwiDischargeLevelTests(unittest.TestCase):
    def test_discharge_thresholds_are_inclusive(self):
        self.assertEqual(level_from_wokwi_discharge(1699.99), "NORMAL")
        self.assertEqual(level_from_wokwi_discharge(1700), "WASPADA")
        self.assertEqual(level_from_wokwi_discharge(2765), "SIAGA")
        self.assertEqual(level_from_wokwi_discharge(3200), "AWAS")

    def test_alarm_flag_is_used_when_discharge_is_missing(self):
        self.assertEqual(level_from_wokwi_discharge(None, alarm_active=True), "WASPADA")
        self.assertEqual(level_from_wokwi_discharge(None), "NORMAL")

    def test_node_alerts_are_formatted_from_supabase_alert_rows(self):
        alerts = pd.DataFrame(
            [
                {
                    "alert_id": "SIM-POS-SINTANG-01-SIAGA",
                    "station_id": "POS-SINTANG-01",
                    "level": "SIAGA",
                    "headline": "Alarm lokal Wokwi aktif: SIAGA",
                    "area_desc": "POS-SINTANG-01",
                    "certainty": "Debit 2800 m3/s",
                    "instruction": "Verifikasi kondisi sensor.",
                    "valid_from": "2026-12-10T12:00:00+00:00",
                    "valid_until": "2026-12-10T12:02:00+00:00",
                    "created_at": "2026-12-10T12:00:00+00:00",
                    "sim_label": "SIMULASI",
                    "source": "SIMULATED_TELEMETRY",
                }
            ]
        )
        with patch.object(main.db, "query_df", return_value=alerts) as query:
            result = main.api_alerts(limit=30, source="node")

        self.assertIn("FROM public.alerts", query.call_args.args[0])
        self.assertEqual(result["alerts"][0]["level"], "SIAGA")
        self.assertEqual(result["counts"]["SIAGA"], 1)

    def test_missing_public_alerts_table_returns_actionable_service_error(self):
        with patch.object(
            main.db, "query_df", side_effect=UndefinedTable('relation "public.alerts" does not exist')
        ):
            with self.assertRaises(HTTPException) as raised:
                main.api_alerts(limit=30, source="node")

        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("public.alerts", raised.exception.detail)

    def test_node_station_sensor_level_is_not_overridden_by_model_tier(self):
        now = datetime.now(timezone.utc)
        node = pd.DataFrame([{
            "node_id": "POS-SINTANG-01",
            "water_level_cm": 30.0,
            "discharge_m3s": 10.0,
            "rainfall_mm_per_hour": 0.0,
            "battery_pct": 95.0,
            "local_alarm_triggered": False,
            "data_label": "SIMULASI",
            "received_at": now,
            "lat": 0.1,
            "lon": 111.5,
        }])
        with (
            patch.object(main, "it_banjir_prediction", return_value={"available": True, "tier": "SIAGA"}),
            patch.object(main.db, "query_df", return_value=node),
            patch.object(main.db, "query_one", return_value=("Desa Uji", "Kec Uji")),
            patch.object(main, "has_fresh_node_data", return_value=True),
        ):
            result = main.api_stations(source="node")

        station = result["stations"][0]
        self.assertEqual(station["level_sensor"], "NORMAL")
        self.assertEqual(station["level_model"], "SIAGA")
        self.assertEqual(station["level"], "NORMAL")

    def test_static_spatial_bundle_is_cached_without_sharing_mutable_results(self):
        queries._spatial_bundle_cached.cache_clear()
        self.addCleanup(queries._spatial_bundle_cached.cache_clear)
        with (
            patch.object(queries, "affected_villages", return_value=[{"name": "Desa"}]) as villages,
            patch.object(queries, "facilities_within", return_value=[]) as facilities,
            patch.object(queries, "warning_zone", return_value={"geojson": None}) as zone,
            patch.object(queries, "priority_table", return_value=[]) as priority,
        ):
            first = queries.spatial_bundle("siaga")
            first["villages"].clear()
            second = queries.spatial_bundle("siaga")

        self.assertEqual(second["villages"], [{"name": "Desa"}])
        villages.assert_called_once_with("siaga")
        facilities.assert_called_once_with("siaga", 3000)
        zone.assert_called_once_with("siaga", 2000)
        priority.assert_called_once_with("siaga", 3000)

    def test_node_kpi_counts_one_configured_wokwi_node_and_tracks_live_state(self):
        now = datetime.now(timezone.utc)
        station = {"station_id": "POS-SINTANG-01", "level": "NORMAL", "received_at": now}
        with (
            patch.object(
                main, "api_stations",
                side_effect=[
                    {"stations": [station], "prediction": {"available": True, "tier": "SIAGA"}},
                    {"stations": [], "prediction": {"available": False}},
                ],
            ),
            patch.object(
                main, "it_banjir_prediction",
                side_effect=AssertionError("duplicate model call"),
            ) as prediction_call,
            patch.object(main.db, "query_one", return_value=(now.isoformat(),)),
            patch.object(main, "now_utc", return_value=now),
            patch.object(
                queries,
                "spatial_bundle",
                return_value={"villages_affected": 0, "facilities_within_3km": 0, "facilities": []},
            ),
        ):
            live = main.api_kpi("node")
            stale = main.api_kpi("node")

        self.assertEqual(live["status_level"], "NORMAL")
        self.assertEqual(live["n_stations"], 1)
        self.assertEqual(live["n_stations_active"], 1)
        self.assertEqual(stale["n_stations"], 1)
        self.assertEqual(stale["n_stations_active"], 0)
        prediction_call.assert_not_called()

    def test_glofas_timeseries_uses_discharge_for_the_chart(self):
        station_id = next(iter(main.GLOFAS_LOCATION_BY_STATION))
        station = pd.DataFrame(
            [{
                "name": "Stasiun uji",
                "wl_waspada": 5.0, "wl_siaga": 6.0, "wl_awas": 7.0,
                "q_waspada": 1700.0, "q_siaga": 2765.0, "q_awas": 3200.0,
            }]
        )
        history = pd.DataFrame(columns=["ts_utc", "water_level_m", "discharge_m3s", "source", "seq"])
        observations = pd.DataFrame(
            [{
                "ts_utc": pd.Timestamp("2026-12-10T12:00:00Z"),
                "water_level_m": 5.5,
                "discharge_m3s": 2100.0,
                "source": "GloFAS (Supabase)",
                "seq": 1,
            }]
        )
        forecast = pd.DataFrame(
            [{
                "date": pd.Timestamp("2026-12-11"),
                "discharge_max": 3300.0,
                "water_level_m": 7.5,
            }]
        )

        with patch.object(
            main.db, "query_df", side_effect=[station, history, observations, forecast]
        ):
            result = main.api_timeseries(station_id, days=14)

        self.assertEqual(result["metric"], "discharge_m3s")
        self.assertEqual(result["metric_label"], "Debit air")
        self.assertEqual(result["unit"], "m³/s")
        self.assertEqual(result["q_thresholds"]["siaga"], 2765.0)
        self.assertEqual(result["series"][0]["discharge_m3s"], 2100.0)
        self.assertEqual(result["forecast"][0]["discharge_max"], 3300.0)


if __name__ == "__main__":
    unittest.main()
