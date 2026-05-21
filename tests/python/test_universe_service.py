from asset_allocation_runtime_common.strategy_engine import universe as universe_service


def test_build_table_specs_recognizes_as_of_date_tables() -> None:
    specs = universe_service._build_table_specs(
        [
            ("quiver_wall_street_bets_daily", "symbol", "text", "text"),
            ("quiver_wall_street_bets_daily", "as_of_date", "date", "date"),
            ("quiver_wall_street_bets_daily", "mention_count_90d", "integer", "int4"),
        ]
    )

    assert "quiver_wall_street_bets_daily" in specs
    assert specs["quiver_wall_street_bets_daily"].as_of_column == "as_of_date"


def test_gold_catalog_exposes_us_liquid_governed_fields(monkeypatch) -> None:
    specs = {
        "market_data": universe_service.UniverseTableSpec(
            name="market_data",
            as_of_column="date",
            columns={
                "market_cap": universe_service.UniverseColumnSpec(
                    name="market_cap",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "dollar_volume_20d": universe_service.UniverseColumnSpec(
                    name="dollar_volume_20d",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "primary_listing": universe_service.UniverseColumnSpec(
                    name="primary_listing",
                    data_type="boolean",
                    value_kind="boolean",
                    operators=universe_service._BOOLEAN_OPERATORS,
                ),
                "country": universe_service.UniverseColumnSpec(
                    name="country",
                    data_type="text",
                    value_kind="string",
                    operators=universe_service._STRING_OPERATORS,
                ),
                "price_liquidity_eligible": universe_service.UniverseColumnSpec(
                    name="price_liquidity_eligible",
                    data_type="boolean",
                    value_kind="boolean",
                    operators=universe_service._BOOLEAN_OPERATORS,
                ),
            },
        )
    }
    monkeypatch.setattr(universe_service, "_load_gold_table_specs", lambda _dsn: specs)

    fields = {field["field"] for field in universe_service.list_gold_universe_catalog("postgresql://test")["fields"]}

    assert {
        "security.market_cap",
        "market.dollar_volume_20d",
        "security.primary_listing",
        "security.country",
        "security.is_price_liquidity_eligible",
    }.issubset(fields)


def test_gold_catalog_exposes_runner_discovery_fields(monkeypatch) -> None:
    specs = {
        "market_data": universe_service.UniverseTableSpec(
            name="market_data",
            as_of_column="date",
            columns={
                "runner_distance_to_20d_high_pct": universe_service.UniverseColumnSpec(
                    name="runner_distance_to_20d_high_pct",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_distance_to_55d_high_pct": universe_service.UniverseColumnSpec(
                    name="runner_distance_to_55d_high_pct",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_base_age_days": universe_service.UniverseColumnSpec(
                    name="runner_base_age_days",
                    data_type="integer",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_volume_dryup_10d_50d": universe_service.UniverseColumnSpec(
                    name="runner_volume_dryup_10d_50d",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_close_location_value": universe_service.UniverseColumnSpec(
                    name="runner_close_location_value",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_range_expansion_atr": universe_service.UniverseColumnSpec(
                    name="runner_range_expansion_atr",
                    data_type="double precision",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_days_since_breakout": universe_service.UniverseColumnSpec(
                    name="runner_days_since_breakout",
                    data_type="integer",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_breakout_hold_1d": universe_service.UniverseColumnSpec(
                    name="runner_breakout_hold_1d",
                    data_type="integer",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
                "runner_failed_breakout_1d": universe_service.UniverseColumnSpec(
                    name="runner_failed_breakout_1d",
                    data_type="integer",
                    value_kind="number",
                    operators=universe_service._NUMBER_OPERATORS,
                ),
            },
        )
    }
    monkeypatch.setattr(universe_service, "_load_gold_table_specs", lambda _dsn: specs)

    fields = {field["field"] for field in universe_service.list_gold_universe_catalog("postgresql://test")["fields"]}

    assert {
        "runner.distance_to_20d_high_pct",
        "runner.distance_to_55d_high_pct",
        "runner.base_age_days",
        "runner.volume_dryup_10d_50d",
        "runner.close_location_value",
        "runner.range_expansion_atr",
        "runner.days_since_breakout",
        "runner.breakout_hold_1d",
        "runner.failed_breakout_1d",
    }.issubset(fields)


def test_gold_catalog_exposes_alternative_data_observed_fields(monkeypatch) -> None:
    specs = {
        table_name: universe_service.UniverseTableSpec(
            name=table_name,
            as_of_column="as_of_date",
            columns={
                "as_of_date": universe_service.UniverseColumnSpec(
                    name="as_of_date",
                    data_type="date",
                    value_kind="date",
                    operators=universe_service._NUMBER_OPERATORS,
                )
            },
        )
        for table_name in (
            "quiver_wall_street_bets_daily",
            "quiver_insider_trading_daily",
            "quiver_political_trading_daily",
            "quiver_government_contracts_daily",
            "quiver_institutional_holding_changes_daily",
            "quiver_patents_daily",
            "quiver_congress_holdings_daily",
        )
    }
    monkeypatch.setattr(universe_service, "_load_gold_table_specs", lambda _dsn: specs)

    fields = {field["field"] for field in universe_service.list_gold_universe_catalog("postgresql://test")["fields"]}

    assert {
        "alternative.wall_street_bets_observed_date",
        "alternative.insider_trading_observed_date",
        "alternative.congressional_trading_observed_date",
        "alternative.government_contract_observed_date",
        "alternative.institutional_holding_observed_date",
        "alternative.patent_observed_date",
        "alternative.congress_holding_observed_date",
    }.issubset(fields)
