"""Test configuration."""

import sys

import pytest

# Upstream tests of behaviour this copy changed on purpose. They are skipped with the reason, so that any
# other red test is a real one.
CHANGED_ON_PURPOSE = {
    "backend/tests/test_cuda_download.py::test_cuda_download_requests_linux_x86_64_assets": "published GPU downloads are off",
    "backend/tests/test_cuda_download.py::test_cuda_status_reports_supported_platform[Linux-x86_64]": "published GPU downloads are off",
    "backend/tests/test_cuda_download.py::test_cuda_status_reports_supported_platform[Windows-AMD64]": "published GPU downloads are off",
    "backend/tests/test_designed_profiles.py::test_designed_profile_rejects_cloning_engine": "engine withdrawn in this copy",
    "backend/tests/test_download_state.py::test_tada_residency_is_size_aware": "engine withdrawn in this copy",
    "backend/tests/test_model_licences.py::test_omnivoice_is_flagged_non_commercial": "engine withdrawn in this copy",
    "backend/tests/test_model_licences.py::test_readme_table_matches_backend": "engine withdrawn in this copy",
    "backend/tests/test_model_load_progress_offline.py::test_uncached_model_load_does_not_force_offline_mode": "this copy stays offline unless a download is asked for",
    "backend/tests/test_models_load_by_name.py::test_load_dispatches_across_engine_families[chatterbox-tts]": "engine withdrawn in this copy",
    "backend/tests/test_models_load_by_name.py::test_unload_by_model_name_targets_that_model": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_compat.py::test_declared_languages_are_resolvable_by_omnivoice": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_compat.py::test_omnivoice_is_registered": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_download_omnivoice_allowed_elsewhere[plat0]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_download_omnivoice_allowed_elsewhere[plat1]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_download_refuses_omnivoice_on_intel_mac": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_engine_unavailable_reason[plat1-None]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_engine_unavailable_reason[plat2-None]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_load_refuses_omnivoice_on_intel_mac": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_model_status_reports_omnivoice_availability[plat0-False]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_model_status_reports_omnivoice_availability[plat1-True]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_model_status_reports_omnivoice_availability[plat2-True]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_validate_profile_engine_allows_omnivoice_elsewhere[plat0]": "engine withdrawn in this copy",
    "backend/tests/test_omnivoice_intel_mac.py::test_validate_profile_engine_allows_omnivoice_elsewhere[plat1]": "engine withdrawn in this copy",
    "backend/tests/test_readiness.py::test_needs_setup_when_engine_package_missing": "engine withdrawn in this copy",
    "backend/tests/test_rocm_download.py::test_download_rocm_binary_joins_split_libs_archive": "published GPU downloads are off",
    "backend/tests/test_rocm_download.py::test_download_rocm_binary_progress_reporting": "published GPU downloads are off",
    "backend/tests/test_setup.py::test_check_reports_every_probe_and_recommends_light_on_cpu": "this copy never contacts the model host by itself",
    "backend/tests/test_setup.py::test_hf_offline_env_skips_the_network": "this copy never contacts the model host by itself",
}

# Fail on the untouched official 0.7.3 too, on a Windows without the right to create symbolic links or with
# another ffmpeg: expected there, run normally elsewhere.
FAIL_ON_PLAIN_WINDOWS = {
    "backend/tests/test_download_state.py::test_dangling_snapshot_symlink_counts_as_missing",
    "backend/tests/test_download_state.py::test_failed_download_leaves_marker_and_model_not_installed",
    "backend/tests/test_download_state.py::test_failed_load_of_unrecorded_partial_snapshot_retries_online",
    "backend/tests/test_download_state.py::test_failed_load_of_verified_snapshot_is_not_retried",
    "backend/tests/test_download_state.py::test_failed_load_that_left_model_resident_is_not_retried",
    "backend/tests/test_download_state.py::test_failed_retry_raises_the_online_error_and_keeps_marker",
    "backend/tests/test_download_state.py::test_forced_download_reloads_resident_model_with_stale_marker",
    "backend/tests/test_download_state.py::test_marker_present_means_not_installed_until_verified",
    "backend/tests/test_download_state.py::test_non_file_error_on_unrecorded_snapshot_is_not_retried",
    "backend/tests/test_download_state.py::test_non_forced_load_of_resident_model_keeps_stale_marker",
    "backend/tests/test_download_state.py::test_offline_patch_is_not_forced_while_marker_exists",
    "backend/tests/test_download_state.py::test_redownload_of_partial_snapshot_runs_online_and_recovers",
    "backend/tests/test_download_state.py::test_resident_model_does_not_certify_an_incomplete_snapshot",
    "backend/tests/test_download_state.py::test_status_reports_partial_verified_snapshot_as_not_downloaded",
    "backend/tests/test_download_state.py::test_successful_download_records_snapshot_and_clears_marker",
    "backend/tests/test_download_state.py::test_unrecorded_legacy_download_falls_back_to_weights_heuristic",
    "backend/tests/test_download_state.py::test_untracked_whisper_load_path_clears_stale_marker",
    "backend/tests/test_download_state.py::test_verified_snapshot_missing_a_recorded_file_is_not_installed",
    "backend/tests/test_download_state.py::test_verified_snapshot_with_every_file_is_installed",
    "backend/tests/test_is_model_cached.py::test_orphaned_incomplete_blob_does_not_block_cache_hit",
    "backend/tests/test_offline_guard.py::test_nesting_opposite_mode_on_same_thread_raises_instead_of_deadlocking",
    "backend/tests/test_offline_guard.py::test_offline_session_does_not_leak_after_exit",
    "backend/tests/test_offline_guard.py::test_online_session_does_not_leak_into_offline_window",
    "backend/tests/test_offline_guard.py::test_uncached_load_never_observes_offline_flag_from_concurrent_cached_load",
    "backend/tests/test_rocm_build.py::TestRocmBuildE2E::test_rocm_binary_compiles_and_runs",
    "backend/tests/test_story_export.py::TestFFmpegEncodeIntegration::test_m4b_round_trip_carries_chapters",
}


@pytest.fixture(autouse=True)
def nothing_is_downloaded(request, monkeypatch):
    """A test that loads a model never fetches the real files (test_download_lock.py has its own hub on this computer)."""
    if request.path.name != "test_download_lock.py":
        monkeypatch.setattr("backend.backends.base.fetch_files", lambda *_args: None)


def pytest_collection_modifyitems(config, items):
    from pathlib import Path

    # these two read the PyInstaller spec, which a build generates (not in the repository)
    no_spec = not (Path(__file__).resolve().parent.parent / "voix-studio-server.spec").exists()
    for item in items:
        if no_spec and item.path.name in ("test_onnx_dll_bundle.py", "test_soxr_dll_bundle.py"):
            item.add_marker(pytest.mark.skip(reason="the spec file only exists after a build"))
        if sys.platform == "win32" and "backend/tests/" + item.nodeid.split("tests/")[-1] in FAIL_ON_PLAIN_WINDOWS:
            item.add_marker(pytest.mark.xfail(reason="fails on the official code too, on this kind of Windows", strict=False))
        reason = CHANGED_ON_PURPOSE.get("backend/tests/" + item.nodeid.split("tests/")[-1])
        if reason:
            item.add_marker(pytest.mark.skip(reason=reason))
