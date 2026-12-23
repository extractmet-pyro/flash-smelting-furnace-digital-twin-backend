# Test Report — backend

Release 1.1.0 · run 2026-12-23 · Python 3.12.3, pytest 8.3.4 · Linux x86-64

**Result: 97 passed, 0 failed** (full run 59 s). One deprecation warning from a third-party library (starlette test client), not from this code.

Command: `pytest -q` from the repository root (see README). JUnit XML: `docs/test_results_junit.xml`.

| Suite | Tests | Covers |
|---|---|---|
| unit | 62 | thermodynamics and stoichiometry, materials, steady state and inverse, heat loss, shaft and settler closures, dynamic model, estimation, ML, literature calibration (release 1.1) |
| mpc | 8 | bounds and rate limits, hard limits never softened, fallback on stale data, unhealthy estimator, extrapolation or timeout, configuration validation, movement toward the grade target |
| integration | 12 | API endpoints end to end, sessions, jobs, SSE, imports, literature register endpoint |
| security | 14 | authentication, bad tokens, role gates, CORS allow-list, request size limit, no plant write path in code, OPC UA adapter refuses writes, no committed secrets, production secret guard, password-free mode |
| regression | 1 | base case against the stored reference within tolerance |

## All tests

| Module | Test | Time (s) | Result |
|---|---|---|---|
| integration.test_api | `test_health_meta` | 0.45 | passed |
| integration.test_api | `test_steady_solve_and_error_format` | 0.15 | passed |
| integration.test_api | `test_unknown_lot_404` | 0.00 | passed |
| integration.test_api | `test_sweep_and_tornado` | 0.31 | passed |
| integration.test_api | `test_materials_crud_requires_engineer` | 0.10 | passed |
| integration.test_api | `test_blend_optimizer` | 0.01 | passed |
| integration.test_api | `test_simulation_lifecycle_and_stream` | 2.73 | passed |
| integration.test_api | `test_mpc_recommend_and_decision` | 1.72 | passed |
| integration.test_api | `test_data_import_validation` | 0.10 | passed |
| integration.test_api | `test_ml_train_job_and_predict` | 2.66 | passed |
| integration.test_api | `test_audit_trail` | 0.01 | passed |
| integration.test_api | `test_literature_register_endpoint` | 0.11 | passed |
| mpc.test_mpc | `test_recommendation_respects_bounds_and_rates` | 1.03 | passed |
| mpc.test_mpc | `test_hard_limit_never_softened` | 0.08 | passed |
| mpc.test_mpc | `test_stale_data_fallback` | 0.00 | passed |
| mpc.test_mpc | `test_estimator_unhealthy_fallback` | 0.00 | passed |
| mpc.test_mpc | `test_extrapolation_blocked` | 0.00 | passed |
| mpc.test_mpc | `test_timeout_reason` | 0.01 | passed |
| mpc.test_mpc | `test_config_validation` | 0.00 | passed |
| mpc.test_mpc | `test_moves_toward_grade_target` | 0.75 | passed |
| regression.test_regression | `test_base_case_matches_reference` | 0.11 | passed |
| security.test_open_mode | `test_open_mode_grants_role_without_token` | 0.00 | passed |
| security.test_open_mode | `test_open_mode_ignores_stale_token` | 0.00 | passed |
| security.test_open_mode | `test_open_mode_login_needs_no_password` | 0.00 | passed |
| security.test_open_mode | `test_open_mode_production_starts_without_passwords` | 0.00 | passed |
| security.test_open_mode | `test_invalid_mode_and_role_rejected` | 0.00 | passed |
| security.test_security | `test_write_endpoints_require_auth` | 0.01 | passed |
| security.test_security | `test_bad_token_rejected` | 0.00 | passed |
| security.test_security | `test_role_enforced` | 0.00 | passed |
| security.test_security | `test_cors_allowlist` | 0.00 | passed |
| security.test_security | `test_request_size_limit` | 0.01 | passed |
| security.test_security | `test_no_plant_write_path_in_code` | 0.01 | passed |
| security.test_security | `test_opcua_adapter_refuses_writes` | 0.00 | passed |
| security.test_security | `test_no_secrets_committed` | 0.01 | passed |
| security.test_security | `test_production_requires_secret` | 0.00 | passed |
| unit.test_dynamic | `test_conservation_every_interval` | 0.83 | passed |
| unit.test_dynamic | `test_starts_near_steady_state` | 0.00 | passed |
| unit.test_dynamic | `test_levels_rise_without_tapping` | 0.00 | passed |
| unit.test_dynamic | `test_tapping_lowers_level_and_respects_taphole` | 0.63 | passed |
| unit.test_dynamic | `test_oxygen_step_responds_fast_temperature_slow` | 0.46 | passed |
| unit.test_dynamic | `test_checkpoint_roundtrip` | 0.14 | passed |
| unit.test_dynamic | `test_closed_dust_loop_bounded` | 0.65 | passed |
| unit.test_estimation | `test_delayed_assay_corrects_state` | 0.49 | passed |
| unit.test_estimation | `test_outlier_rejected` | 0.35 | passed |
| unit.test_estimation | `test_bad_quality_not_applied` | 0.33 | passed |
| unit.test_estimation | `test_observability_report` | 0.34 | passed |
| unit.test_estimation | `test_reconciliation_closes_balances` | 0.06 | passed |
| unit.test_heat_loss | `test_refractory_profile_monotone_and_balanced` | 0.00 | passed |
| unit.test_heat_loss | `test_thicker_lining_less_loss` | 0.00 | passed |
| unit.test_heat_loss | `test_freeze_lining_superheat_dependence` | 0.00 | passed |
| unit.test_heat_loss | `test_no_double_count_area_split` | 0.00 | passed |
| unit.test_literature | `test_base_case_inside_published_plant_bands` | 0.11 | passed |
| unit.test_literature | `test_ignition_fitted_near_960K` | 0.00 | passed |
| unit.test_literature | `test_labile_sulfur_fully_released_in_shaft` | 0.00 | passed |
| unit.test_literature | `test_large_furnace_specific_loss_matches_plant_anchor` | 0.10 | passed |
| unit.test_literature | `test_register_complete_and_sourced` | 0.00 | passed |
| unit.test_literature | `test_plant_cycle_settings` | 0.00 | passed |
| unit.test_literature | `test_unmeasured_feeder_bias_scenario` | 8.62 | passed |
| unit.test_materials | `test_demo_lots_expand_and_close` | 0.01 | passed |
| unit.test_materials | `test_allocation_conserves_elements` | 0.01 | passed |
| unit.test_materials | `test_infeasible_preference_reported` | 0.00 | passed |
| unit.test_materials | `test_validation_messages` | 0.00 | passed |
| unit.test_materials | `test_no_silent_normalisation` | 0.00 | passed |
| unit.test_ml | `test_no_forbidden_features` | 0.01 | passed |
| unit.test_ml | `test_leakage_check_passes` | 0.01 | passed |
| unit.test_ml | `test_time_ordered_splits_with_gap` | 9.77 | passed |
| unit.test_ml | `test_baselines_reported` | 0.00 | passed |
| unit.test_ml | `test_reproducible` | 19.39 | passed |
| unit.test_ml | `test_registry_hash_and_gate` | 0.29 | passed |
| unit.test_ml | `test_promotion_requires_role` | 0.07 | passed |
| unit.test_shaft_settler | `test_rosin_rammler_mass_fractions` | 0.00 | passed |
| unit.test_shaft_settler | `test_fines_burn_out_faster_than_coarse` | 0.04 | passed |
| unit.test_shaft_settler | `test_finer_feed_more_dust` | 0.09 | passed |
| unit.test_shaft_settler | `test_entrainment_trends` | 0.00 | passed |
| unit.test_shaft_settler | `test_tap_flow_zero_below_taphole` | 0.00 | passed |
| unit.test_steady_state | `test_base_case_accepted` | 0.00 | passed |
| unit.test_steady_state | `test_kpis_plausible_ranges` | 0.00 | passed |
| unit.test_steady_state | `test_more_oxygen_raises_grade_and_temperature` | 0.17 | passed |
| unit.test_steady_state | `test_more_flux_lowers_fe_sio2` | 0.17 | passed |
| unit.test_steady_state | `test_heat_loss_multiplier_cools_furnace` | 0.21 | passed |
| unit.test_steady_state | `test_pathways_conserve_and_agree` | 0.21 | passed |
| unit.test_steady_state | `test_overoxidation_flagged_or_infeasible` | 0.10 | passed |
| unit.test_steady_state | `test_starved_oxygen_infeasible_or_low_grade` | 0.05 | passed |
| unit.test_steady_state | `test_closed_recycle_loop_converges` | 0.53 | passed |
| unit.test_steady_state | `test_inverse_reaches_targets` | 1.75 | passed |
| unit.test_steady_state | `test_conflicting_targets_reported` | 1.19 | passed |
| unit.test_steady_state | `test_geometry_presets_scale` | 0.27 | passed |
| unit.test_steady_state | `test_hand_calc_single_reaction_energy` | 0.00 | passed |
| unit.test_thermo_stoich | `test_all_reactions_balanced_programmatically` | 0.00 | passed |
| unit.test_thermo_stoich | `test_each_reaction_element_matrix_zero` | 0.00 | passed |
| unit.test_thermo_stoich | `test_core_reactions_independent[detailed]` | 0.00 | passed |
| unit.test_thermo_stoich | `test_core_reactions_independent[net]` | 0.00 | passed |
| unit.test_thermo_stoich | `test_formation_reference_and_continuity` | 0.00 | passed |
| unit.test_thermo_stoich | `test_enthalpy_increases_with_T` | 0.00 | passed |
| unit.test_thermo_stoich | `test_fes_oxidation_exothermic_magnitude` | 0.00 | passed |
| unit.test_thermo_stoich | `test_equilibrium_constant_consistency` | 0.00 | passed |
| unit.test_thermo_stoich | `test_slag_and_matte_heat_content_plausible` | 0.00 | passed |

## Key acceptance figures checked by the suite

* Element balance residual ≤ 0.1 % and energy residual ≤ 0.5 % of gross in steady state (observed ≤ 2×10⁻¹⁴ % and 4×10⁻⁶ %).
* Interval element and energy balances closed over dynamic runs (observed ≈ 10⁻¹¹ % and 10⁻⁷ %).
* Every reaction conserves elements (A·N = 0).
* Release 1.1 base case inside published plant bands: dust 5–6.5 %, slag SiO₂ 27–32 %, Fe/SiO₂ 1.0–1.45, slag Cu 0.8–1.2 % with dissolved > entrained, matte 1230–1280 °C, slag − matte 20–50 K, SO₂ 30–40 % dry, enrichment 50–54 %; D₅₀ ignition 940–980 K; FSF-L furnace loss 195–235 MJ/t.
* Plant cycle: hourly lab sampling, 1–2 h release delay; unmeasured feeder bias reaches the plant but not the twin's inputs.
* ML training uses time-ordered splits with a gap, passes the leakage check, reports baselines, is reproducible, and promotion requires the right role.
* MPC respects bounds, rate limits and hard limits, and falls back with a reason code on stale data, an unhealthy estimator, extrapolation or solver timeout.
* No code path writes to a plant system; production in login mode refuses to start without SECRET_KEY and DEMO_USERS.

## Not covered

* Live PostgreSQL (Alembic migration tested on SQLite only).
* Live historian or OPC UA servers (adapters are read-only stubs).
* Load testing beyond a single worker.
