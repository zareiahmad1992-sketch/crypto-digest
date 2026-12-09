import unittest

from research.btc_lab.paper_market_costs import (
    MarketCostDataError,
    estimate_funding_cost,
    validate_usdm_contract_metadata,
    validate_paper_order_constraints,
)


def metadata(**overrides):
    value = {
        "source": "binance_usdm_exchange_info",
        "retrieved_at_ms": 1_000,
        "symbol": "BTCUSDT",
        "contractType": "PERPETUAL",
        "status": "TRADING",
        "quoteAsset": "USDT",
        "marginAsset": "USDT",
        "filters": [
            {"filterType": "PRICE_FILTER", "tickSize": "0.10",
             "minPrice": "0.10", "maxPrice": "10000000"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001",
             "minQty": "0.001", "maxQty": "1000"},
            {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001",
             "minQty": "0.001", "maxQty": "500"},
            {"filterType": "MIN_NOTIONAL", "notional": "100"},
        ],
    }
    value.update(overrides)
    return value


class PaperMarketCostTests(unittest.TestCase):
    def test_empty_metadata_is_reported_as_missing(self):
        with self.assertRaisesRegex(MarketCostDataError, "CONTRACT_METADATA_REQUIRED"):
            validate_usdm_contract_metadata({}, as_of_ms=2_000)

    def test_contract_metadata_requires_min_notional_filter(self):
        value = metadata(filters=metadata()["filters"][:-1])
        with self.assertRaisesRegex(MarketCostDataError, "MIN_NOTIONAL_FILTER_REQUIRED"):
            validate_usdm_contract_metadata(value, as_of_ms=2_000)

    def test_fresh_verified_contract_metadata_is_normalized(self):
        result = validate_usdm_contract_metadata(metadata(), as_of_ms=2_000)
        self.assertEqual(result["tick_size"], 0.1)
        self.assertEqual(result["step_size"], 0.001)
        self.assertEqual(result["metadata_age_ms"], 1_000)
        self.assertFalse(result["order_submitted"])

    def test_order_must_obey_tick_lot_and_min_notional_filters(self):
        contract = validate_usdm_contract_metadata(metadata(), as_of_ms=2_000)
        valid = validate_paper_order_constraints(
            contract, entry_price=100000, stop_price=99000, quantity_btc=0.01,
        )
        self.assertEqual(valid["notional_usdt"], 1000)
        with self.assertRaisesRegex(MarketCostDataError, "ENTRY_PRICE_NOT_ON_TICK"):
            validate_paper_order_constraints(
                contract, entry_price=100000.05, stop_price=99000, quantity_btc=0.01,
            )
        with self.assertRaisesRegex(MarketCostDataError, "QUANTITY_NOT_ON_MARKET_STEP"):
            validate_paper_order_constraints(
                contract, entry_price=100000, stop_price=99000, quantity_btc=0.0105,
            )
        with self.assertRaisesRegex(MarketCostDataError, "ORDER_BELOW_MIN_NOTIONAL"):
            validate_paper_order_constraints(
                contract, entry_price=100000, stop_price=99000, quantity_btc=0.001,
            )

    def test_missing_unverified_stale_or_wrong_contract_blocks(self):
        cases = [
            ({}, 2_000, "CONTRACT_METADATA_REQUIRED"),
            (metadata(source="unverified"), 2_000, "UNVERIFIED_CONTRACT_METADATA_SOURCE"),
            (metadata(), 90_000_000, "STALE_CONTRACT_METADATA"),
            (metadata(contractType="CURRENT_QUARTER"), 2_000, "CONTRACT_NOT_ACTIVE_PERPETUAL"),
            (metadata(symbol="ETHUSDT"), 2_000, "UNEXPECTED_CONTRACT_SYMBOL"),
            (metadata(marginAsset="BUSD"), 2_000, "UNEXPECTED_CONTRACT_ASSET"),
        ]
        for item, now, reason in cases:
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(MarketCostDataError, reason):
                    validate_usdm_contract_metadata(item, as_of_ms=now)

    def test_required_filters_and_ranges_are_enforced(self):
        with self.assertRaisesRegex(MarketCostDataError, "REQUIRED_CONTRACT_FILTER_MISSING"):
            validate_usdm_contract_metadata(
                metadata(filters=[]), as_of_ms=2_000
            )
        bad = metadata(filters=[
            {"filterType": "PRICE_FILTER", "tickSize": "0.1",
             "minPrice": "100", "maxPrice": "10"},
            {"filterType": "LOT_SIZE", "stepSize": "0.001",
             "minQty": "0.001", "maxQty": "100"},
            {"filterType": "MARKET_LOT_SIZE", "stepSize": "0.001",
             "minQty": "0.001", "maxQty": "100"},
            {"filterType": "MIN_NOTIONAL", "notional": "100"},
        ])
        with self.assertRaisesRegex(MarketCostDataError, "INCONSISTENT_CONTRACT_FILTER_RANGE"):
            validate_usdm_contract_metadata(bad, as_of_ms=2_000)

    def test_funding_cost_long_and_short_signs(self):
        records = [
            {"source": "binance_usdm_funding_rate", "funding_time_ms": 10,
             "funding_rate": "0.001", "mark_price": "100000"},
            {"source": "binance_usdm_funding_rate", "funding_time_ms": 20,
             "funding_rate": "-0.0005", "mark_price": "100000"},
        ]
        long = estimate_funding_cost(
            side="LONG", quantity_btc=0.01,
            expected_funding_times_ms=[10, 20], funding_records=records,
        )
        short = estimate_funding_cost(
            side="SHORT", quantity_btc=0.01,
            expected_funding_times_ms=[10, 20], funding_records=records,
        )
        self.assertAlmostEqual(long["funding_cost_usdt"], 0.5)
        self.assertAlmostEqual(short["funding_cost_usdt"], -0.5)
        self.assertTrue(long["funding_complete"])

    def test_missing_duplicate_or_unverified_funding_fails_closed(self):
        with self.assertRaisesRegex(MarketCostDataError, "FUNDING_SCHEDULE_MISMATCH"):
            estimate_funding_cost(
                side="LONG", quantity_btc=0.01,
                expected_funding_times_ms=[10, 20],
                funding_records=[{"source": "binance_usdm_funding_rate",
                                  "funding_time_ms": 10, "funding_rate": "0.001",
                                  "mark_price": "100000"}],
            )
        duplicate = [
            {"source": "binance_usdm_funding_rate", "funding_time_ms": 10,
             "funding_rate": "0.001", "mark_price": "100000"},
            {"source": "binance_usdm_funding_rate", "funding_time_ms": 10,
             "funding_rate": "0.001", "mark_price": "100000"},
        ]
        with self.assertRaisesRegex(MarketCostDataError, "DUPLICATE_FUNDING_RECORD"):
            estimate_funding_cost(
                side="LONG", quantity_btc=0.01,
                expected_funding_times_ms=[10], funding_records=duplicate,
            )
        with self.assertRaisesRegex(MarketCostDataError, "UNVERIFIED_FUNDING_RECORD"):
            estimate_funding_cost(
                side="LONG", quantity_btc=0.01,
                expected_funding_times_ms=[10],
                funding_records=[{"source": "other", "funding_time_ms": 10,
                                  "funding_rate": "0.001", "mark_price": "100000"}],
            )


if __name__ == "__main__":
    unittest.main()
