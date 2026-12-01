#!/usr/bin/env python3
"""Standalone test runner for GDELT connectors (no pytest needed)."""
import asyncio
import sys
import traceback
from pathlib import Path

# Add engine to path
sys.path.insert(0, str(Path(__file__).parent))

from tests.test_gdelt_doc import *
from tests.test_gdelt_events import *

# Import client classes for test runner
from engine.data.gdelt_doc import GdeltDocClient
from engine.data.gdelt_events import GdeltEventsClient
from engine.data.gdelt_doc import CONNECTOR_VERSION as DOC_VERSION
from engine.data.gdelt_events import CONNECTOR_VERSION as EVT_VERSION


async def run_test(test_func, *args, **kwargs):
    """Run a single test function."""
    try:
        if asyncio.iscoroutinefunction(test_func):
            await test_func(*args, **kwargs)
        else:
            test_func(*args, **kwargs)
        return True, None
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


async def main():
    # Test fixtures that don't need fixtures
    clock = FakeClock()
    
    # Create temp databases
    import tempfile
    tmp_dir = Path(tempfile.mkdtemp())
    
    tests_run = 0
    tests_passed = 0
    failures = []
    
    # ---- test_gdelt_doc tests ----
    doc_tests = [
        ("test_query_success", lambda: test_query_success()),
        ("test_query_error_in_200", lambda: test_query_error_in_200()),
        ("test_query_empty_response", lambda: test_query_empty_response()),
        ("test_query_http_error", lambda: test_query_http_error()),
        ("test_query_malformed_json", lambda: test_query_malformed_json()),
        ("test_query_dedupe_by_url", lambda: test_query_dedupe_by_url()),
        ("test_query_invalid_articles_filtered", lambda: test_query_invalid_articles_filtered()),
        ("test_query_max_records_limit", lambda: test_query_max_records_limit()),
        ("test_rate_limiting", lambda: test_rate_limiting()),
        ("test_persist_idempotent", lambda: test_persist_idempotent()),
        ("test_get_recent_articles", lambda: test_get_recent_articles()),
        ("test_get_query_history", lambda: test_get_query_history()),
        ("test_no_secrets_in_logs", lambda: test_no_secrets_in_logs()),
        ("test_context_manager", lambda: test_context_manager()),
    ]
    
    print("Running GDELT DOC tests...")
    for name, test_fn in doc_tests:
        tests_run += 1
        ok, err = await run_test(test_fn)
        if ok:
            tests_passed += 1
            print(f"  PASS: {name}")
        else:
            failures.append(f"{name}: {err}")
            print(f"  FAIL: {name} - {err}")
    
    # ---- test_gdelt_events tests ----
    events_tests = [
        ("test_parse_lastupdate", lambda: test_parse_lastupdate()),
        ("test_parse_lastupdate_empty", lambda: test_parse_lastupdate_empty()),
        ("test_parse_lastupdate_malformed", lambda: test_parse_lastupdate_malformed()),
        ("test_fetch_lastupdate", lambda: test_fetch_lastupdate()),
        ("test_is_file_processed_new", lambda: test_is_file_processed_new()),
        ("test_is_file_processed_duplicate", lambda: test_is_file_processed_duplicate()),
        ("test_is_file_processed_different_size", lambda: test_is_file_processed_different_size()),
        ("test_download_and_verify_success", lambda: test_download_and_verify_success()),
        ("test_download_and_verify_wrong_size", lambda: test_download_and_verify_wrong_size()),
        ("test_download_and_verify_wrong_md5", lambda: test_download_and_verify_wrong_md5()),
        ("test_download_and_verify_exceeds_max_size", lambda: test_download_and_verify_exceeds_max_size()),
        ("test_download_and_verify_http_error", lambda: test_download_and_verify_http_error()),
        ("test_process_zip_events", lambda: test_process_zip_events()),
        ("test_process_zip_gkg", lambda: test_process_zip_gkg()),
        ("test_process_zip_truncated", lambda: test_process_zip_truncated()),
        ("test_process_zip_mentions_unsupported", lambda: test_process_zip_mentions_unsupported()),
        ("test_persist_events_idempotent", lambda: test_persist_events_idempotent()),
        ("test_persist_gkg_idempotent", lambda: test_persist_gkg_idempotent()),
        ("test_process_new_files_full_cycle", lambda: test_process_new_files_full_cycle()),
        ("test_process_new_files_duplicate_skipped", lambda: test_process_new_files_duplicate_skipped()),
        ("test_process_new_files_geo_pending", lambda: test_process_new_files_geo_pending()),
        ("test_get_recent_events", lambda: test_get_recent_events()),
        ("test_get_recent_gkg", lambda: test_get_recent_gkg()),
        ("test_no_secrets_in_logs", lambda: test_no_secrets_in_logs()),
        ("test_context_manager", lambda: test_context_manager()),
        ("test_run_events_cycle", lambda: test_run_events_cycle()),
    ]
    
    print("\nRunning GDELT Events tests...")
    for name, test_fn in events_tests:
        tests_run += 1
        ok, err = await run_test(test_fn)
        if ok:
            tests_passed += 1
            print(f"  PASS: {name}")
        else:
            failures.append(f"{name}: {err}")
            print(f"  FAIL: {name} - {err}")
    
    # Cleanup
    import shutil
    shutil.rmtree(tmp_dir, ignore_errors=True)
    
    print(f"\n{'='*50}")
    print(f"Results: {tests_passed}/{tests_run} passed")
    if failures:
        print(f"Failures ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        return 1
    else:
        print("All tests passed!")
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
