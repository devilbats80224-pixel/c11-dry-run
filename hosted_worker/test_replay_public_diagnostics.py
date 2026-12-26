"""Failure receipts expose actionable statuses, not private fixture contents."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PublicDiagnosticsTest(unittest.TestCase):
    def test_worker_crash_retains_stage_and_class_without_private_text(self):
        worker = Path(__file__).resolve().parent / "source" / "c11_worker"
        sys.path.insert(0, str(worker))
        self.addCleanup(sys.path.pop, 0)
        import startup_status

        secret = "PRIVATE_FIXTURE_VALUE_DO_NOT_PRINT"
        namespace = {}
        exec(compile("def complete(): raise KeyError(secret)", "/private/data/native_minute_admission_loop.py", "exec"),
             {"secret": secret}, namespace)
        try:
            namespace["complete"]()
        except KeyError as err:
            classify = getattr(startup_status, "runtime_fault", None)
            failure = classify(err) if classify else "MISSING_CLASSIFIER"
        else:
            self.fail("the test must exercise a thrown completion failure")
        expected = "KEY_ERROR_HISTORY_MINUTE_ADMISSION"
        if failure != expected and (summary := os.environ.get("GITHUB_STEP_SUMMARY")):
            with Path(summary).open("a", encoding="utf-8") as handle:
                handle.write("### C11 native Worker failure diagnostic\n"
                             "Case: accepted history reply then completion exception. "
                             "Expected: safe exception class and owned stage. "
                             "Actual: missing or wrong safe category. "
                             "Last success: history reply; first failure: minute admission.\n")
        self.assertEqual(failure, expected)
        self.assertNotIn(secret, failure)
        self.assertNotIn("/private", failure)
        with self.assertRaises(RuntimeError) as cm:
            raise RuntimeError(secret)
        self.assertEqual(startup_status.runtime_fault(cm.exception), "RUNTIME_ERROR_NO_OWNED_FRAME")
        entry = (worker.parent / "c11_owned_modules" / "release_stage.py").read_text(encoding="utf-8")
        self.assertIn("runtime_fault(exc)", entry)

    def test_worker_subclass_and_allowlisted_method_do_not_emit_private_values(self):
        worker = Path(__file__).resolve().parent / "source" / "c11_worker"
        sys.path.insert(0, str(worker))
        self.addCleanup(sys.path.pop, 0)
        import startup_status
        space = {'CustomPrivateError': type('CustomPrivateError', (TimeoutError,), {})}
        exec(compile("def observe_native_positions(): raise CustomPrivateError('sensitive')",
                     "/private/native_worker.py", "exec"), space)
        try:
            space['observe_native_positions']()
        except TimeoutError as err:
            self.assertEqual(startup_status.runtime_fault(err),
                             'TIMEOUT_NATIVE_WORKER_POSITION_OBSERVATION')
        else:
            self.fail('expected the synthetic Worker timeout')

    def test_known_native_worker_call_boundaries_are_safe_and_specific(self):
        worker = Path(__file__).resolve().parent / "source" / "c11_worker"
        sys.path.insert(0, str(worker))
        self.addCleanup(sys.path.pop, 0)
        import startup_status

        secret = "PRIVATE_FIXTURE_VALUE_DO_NOT_PRINT"
        methods = {
            "primary_inputs": "PRIMARY_FACTS",
            "create_trade": "TRADE_CREATION",
            "_offer_owned_after_protection": "POST_PROTECTION_OFFER",
            "_owned_exit_projection": "EXIT_PROJECTION",
            "_owned_exit_projection_unchanged": "EXIT_PROJECTION_CURRENT",
            "_flush_sizing_after_protection": "POST_PROTECTION_SIZING",
            "_check_depth_of_market": "DEPTH_CHECK",
            "enter_nw5": "NW5_ENTRY", "nw5_inputs": "NW5_FACTS",
            "supplement_inputs": "SUPPLEMENT_FACTS",
            "observed_ranked": "RANK_OBSERVATION",
            "capture_primary_clock": "PRIMARY_CLOCK",
            "get_valid_enter_price_and_stake": "ENTRY_PRICE_STAKE",
        }
        for method, label in methods.items():
            with self.subTest(method=method):
                namespace = {"secret": secret}
                # Actual Python traceback shape follows a class method inside
                # the existing allowlisted owned module, not a fake traceback.
                exec(compile(f"class PaperBot:\n def {method}(self): raise ValueError(secret)\n",
                             "/private/path/native_worker.py", "exec"), namespace)
                try:
                    getattr(namespace["PaperBot"](), method)()
                except ValueError as exc:
                    actual = startup_status.runtime_fault(exc)
                else:
                    self.fail("expected synthetic site failure")
                self.assertEqual(actual, "VALUE_ERROR_NATIVE_WORKER_" + label)
                self.assertNotIn(secret, actual)
                self.assertNotIn("/private", actual)
        # Unknown method/qualname and unknown exception classes retain
        # generic allowlisted categories; arbitrary names never get emitted.
        namespace = {"secret": secret}
        exec(compile("class PaperBot:\n def private_unlisted_method(self): raise Exception(secret)\n",
                     "/private/path/native_worker.py", "exec"), namespace)
        try:
            namespace["PaperBot"]().private_unlisted_method()
        except Exception as exc:
            self.assertEqual(startup_status.runtime_fault(exc),
                             "UNCLASSIFIED_ERROR_NATIVE_WORKER")
        else:
            self.fail("expected synthetic unknown site failure")

    def test_native_static_site_registry_covers_current_source_and_nested_qualification(self):
        import ast
        worker = Path(__file__).resolve().parent / "source" / "c11_worker"
        sys.path.insert(0, str(worker))
        self.addCleanup(sys.path.pop, 0)
        import startup_status

        names = set()
        qualified = set()
        def visit(body, prefix=""):
            for node in body:
                if isinstance(node, ast.ClassDef):
                    visit(node.body, prefix + node.name + ".")
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qualified.add(prefix + node.name)
                    names.add(node.name)
                    visit(node.body, prefix + node.name + ".<locals>.")
        visit(ast.parse((worker / "native_worker.py").read_text(encoding="utf-8")).body)
        self.assertTrue(set(startup_status.NATIVE_RUNTIME_SITES) <= names)
        self.assertTrue(set(startup_status.NATIVE_QUALIFIED_RUNTIME_SITES) <= qualified)
        self.assertTrue(qualified <= set(startup_status.NATIVE_QUALIFIED_RUNTIME_SITES) |
                        {q for q in qualified if q.rsplit(".", 1)[-1] in startup_status.NATIVE_RUNTIME_SITES})

        for snippet, call, expected in [
            ("class PaperBot:\n def __init__(self): raise ValueError('private')", "PaperBot", "BOT_CONSTRUCTION"),
            ("class PaperWorker:\n def __init__(self): raise ValueError('private')", "PaperWorker", "WORKER_CONSTRUCTION"),
            ("class PaperBot:\n def _owned_exit_projection(self):\n  def check(): raise ValueError('private')\n  check()",
             "run", "EXIT_PROJECTION_CHECK"),
            ("def check(): raise ValueError('private')", "check", ""),
        ]:
            space = {}
            exec(compile(snippet, "/private/native_worker.py", "exec"), space)
            if call == "run":
                space["run"] = space["PaperBot"]()._owned_exit_projection
            try:
                space[call]()
            except ValueError as exc:
                self.assertEqual(startup_status.runtime_fault(exc),
                                 "VALUE_ERROR_NATIVE_WORKER" + ("_" + expected if expected else ""))
            else:
                self.fail("expected a synthetic qualified failure")

    def test_failed_persistence_counts_and_reports_first_safe_reason(self):
        sensitive = "PRIVATE_FIXTURE_VALUE_DO_NOT_PRINT"
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "replay.log"
            summary = Path(temp) / "summary.md"
            log.write_text(json.dumps({
                "status": "JCT_REPLAY_HELD",
                "phase": "carry",
                "prefix_statuses": ["SCHEDULED_NATIVE_MINUTES", "OLD_STATE_NOT_BOUND", sensitive],
                "prefix_observations": [
                    {"phase": "cold", "reason": "RPD_OBSERVATION_AFTER_CYCLE_CLOCK", "age_ms": 9000},
                    {"phase": "entry", "reason": sensitive, "age_ms": 8000},
                ],
                "persist_refusals": [
                    {"stage_reason": "DELIVERY_SCOPE_LOST", "symbol": sensitive},
                    {"stage_reason": "NATIVE_BATCH_REFUSED", "response": sensitive},
                    {"stage_reason": "DELIVERY_SCOPE_LOST"},
                    {"stage_reason": sensitive},
                ],
            }), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(Path(__file__).with_name("verify-replay.py")),
                 "auto-stale", str(log)],
                capture_output=True, text=True, check=False,
                env={**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)},
            )
            md = summary.read_text() if summary.exists() else ""
        self.assertNotEqual(result.returncode, 0, "a held replay must still fail")
        self.assertIn(
            "C11_HOSTED_PERSIST_DIAGNOSTIC auto-stale first=DELIVERY_SCOPE_LOST "
            "counts=DELIVERY_SCOPE_LOST:2,NATIVE_BATCH_REFUSED:1,UNCLASSIFIED:1",
            result.stdout,
        )
        self.assertIn("C11_HOSTED_PREFIX_DIAGNOSTIC auto-stale phase=cold first=RPD_OBSERVATION_AFTER_CYCLE_CLOCK age_ms=9000",
                      result.stdout)
        self.assertIn("::error title=C11 replay (auto-stale)::Expected original 5m VETO "
                      "in the target cycle; actual JCT_REPLAY_HELD; phase=cold; reason=RPD_OBSERVATION_AFTER_CYCLE_CLOCK",
                      result.stdout)
        self.assertIn("Expected original 5m VETO", md)
        self.assertIn("RPD_OBSERVATION_AFTER_CYCLE_CLOCK", md)
        self.assertNotIn(sensitive, result.stdout + result.stderr + md)

    def test_missing_result_still_has_safe_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "replay.log"
            log.write_text("secret payload\n", encoding="utf-8")
            summary = Path(temp) / "summary.md"
            result = subprocess.run(
                [sys.executable, "-I", "-B", str(Path(__file__).with_name("verify-replay.py")),
                 "auto-stale", str(log)], capture_output=True, text=True, check=False,
                env={**os.environ, "GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(summary)},
            )
            md = summary.read_text() if summary.exists() else ""
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("REPLAY_RESULT_MISSING_OR_DUPLICATE", md)
        self.assertNotIn("secret payload", result.stdout + result.stderr + md)


    def test_no_listing_case_is_identified_and_can_pass_without_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "replay.log"
            summary = Path(temp) / "summary.md"
            e=1795773600000
            blocked=dict(status="JCT_REPLAY_HELD",phase="cold",archive_public_receipts=0,
                         retained_stages=dict(PERSISTED=8),
                         prefix_observations=[dict(phase="cold",reason="AUTO_RECENT_MINUTES_ONLY_ORIGINAL_STATE_UNVERIFIED",age_ms=5500)])
            def run(receipt, listing=True):
                log.write_text("C11_CI_ABSENT_CHECKPOINT_NO_LISTING_SETUP\n"+json.dumps(receipt),encoding="utf-8")
                return subprocess.run(
                    [sys.executable, "-I", "-B", str(Path(__file__).with_name("verify-replay.py")),
                     "early-roster-return", str(log), "no", "no", "no", "yes" if listing else "no"],
                    capture_output=True,text=True,check=False,
                    env={**os.environ,"GITHUB_ACTIONS":"true","GITHUB_STEP_SUMMARY":str(summary)})
            failed=run(blocked)
            md=summary.read_text()
            self.assertNotEqual(failed.returncode,0)
            self.assertIn("unseeded-no-listing",md)
            self.assertIn("historical archives disabled by this fixture",md)
            self.assertIn("confirmed 1m pages stored: 8",md)
            valid=dict(status="JCT_ORIGINAL_5M_VETO",zero_orders=True,archive_public_receipts=0,
                       replay_boundary=e,shared_1m_requests=[[e-900000,e,15,e+1]],
                       discovery_configured=False,automatic_archive=True,automatic_stale_repair=False,
                       reviewed_partial_repair=False,roster_drop_return_verified=True,
                       initial_cold_start_age_ms=5000,observed_replay_age_ms=6000,strategy_native_veto=True,
                       original_entry_advice=[dict(status="ORIGINAL_NATIVE_CALLBACK",last_enter_long=0,age_ms=6000)],
                       decision_sources=[dict(status="VETO",owner_code="causal_bars.py",method="inputs",
                                              boundary=e,inside_original_target_callback=True,age_ms=6000)])
            passed=run(valid)
            self.assertEqual(passed.returncode,0,passed.stderr)
            self.assertNotEqual(run(valid,False).returncode,0)
            self.assertNotEqual(run({**valid,"original_entry_advice":[]}).returncode,0)
            self.assertNotEqual(run({**valid,"archive_public_receipts":1}).returncode,0)
            def run_pinned(receipt):
                log.write_text("C11_REVIEWED_REMOTE_ONLY_NO_LISTING_DISCOVERY\n"+json.dumps(receipt),encoding="utf-8")
                return subprocess.run(
                    [sys.executable,"-I","-B",str(Path(__file__).with_name("verify-replay.py")),
                     "early-roster-return",str(log),"no","yes","no","no","no","yes"],
                    capture_output=True,text=True,check=False)
            def on_demand(receipt, outage=False):
                log.write_text("C11_ON_DEMAND_PUBLIC_ARCHIVE_NO_PRELOADED_SOURCE\n"+json.dumps(receipt), encoding="utf-8")
                return subprocess.run(
                    [sys.executable,"-I","-B",str(Path(__file__).with_name("verify-replay.py")),
                     "early-roster-return",str(log),"no","no","no","no","no","no",
                     "yes" if outage else "no","no" if outage else "yes"],
                    capture_output=True,text=True,check=False)
            official={**valid,"discovery_configured":True,"archive_public_receipts":74,
                      "verified_archive_minute_only":True,"retained_stages":{"PERSISTED":1}}
            passed=on_demand(official)
            self.assertEqual(passed.returncode,0,passed.stderr)
            for invalid in ({"archive_public_receipts":0},{"discovery_configured":False},{"original_entry_advice":[]},
                            {"verified_raw_archive_cache":True},{"verified_archive_minute_only":False},
                            {"shared_1m_requests":[]},{"retained_stages":{"PERSISTED":0}}):
                with self.subTest(invalid=invalid):
                    self.assertNotEqual(on_demand({**official,**invalid}).returncode,0)
            outage=dict(status="JCT_ARCHIVE_OUTAGE_HELD",archive_public_receipts=1,
                        no_cursor=True,no_strategy_callback=True,zero_orders=True)
            self.assertEqual(on_demand(outage,True).returncode,0)
            self.assertNotEqual(on_demand(outage).returncode,0)
            self.assertNotEqual(on_demand(official,True).returncode,0)
            self.assertNotEqual(on_demand({**outage,"no_cursor":False},True).returncode,0)
            self.assertNotEqual(on_demand({**outage,"archive_public_receipts":0},True).returncode,0)
            pinned={**valid,"pinned_remote":True,"archive_public_receipts":74}
            passed=run_pinned(pinned)
            self.assertEqual(passed.returncode,0,passed.stderr)
            for invalid in ({"archive_public_receipts":0},{"discovery_configured":True},{"original_entry_advice":[]}):
                with self.subTest(invalid=invalid):
                    self.assertNotEqual(run_pinned({**pinned,**invalid}).returncode,0)

    def test_prepared_stale_requires_old_cursor_and_bounded_native_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "replay.log"
            e = 1795773600000
            receipt = dict(status="JCT_ORIGINAL_5M_VETO", zero_orders=True, archive_public_receipts=0,
                           verified_raw_archive_cache=True, pinned_remote=False, replay_boundary=e,
                           automatic_archive=True, automatic_stale_repair=True, reviewed_partial_repair=False,
                           observed_replay_age_ms=6000, strategy_native_veto=True,
                           stale_cursor_age_ms=365*86400000,
                           shared_1m_requests=[[e-15*60000,e,15,e+1]],
                           original_entry_advice=[dict(status="ORIGINAL_NATIVE_CALLBACK",last_enter_long=0,age_ms=6000)],
                           decision_sources=[dict(status="VETO",owner_code="causal_bars.py",method="inputs",
                                                  boundary=e,inside_original_target_callback=True,age_ms=6000)])
            def run(changes):
                log.write_text("C11_RECOVERY_REUSED_PREPARED_CHECKPOINT\n"+json.dumps({**receipt,**changes}))
                return subprocess.run(
                    [sys.executable,"-I","-B",str(Path(__file__).with_name("verify-replay.py")),
                     "auto-stale",str(log),"yes","no","yes"],capture_output=True,text=True,check=False)
            good = run({})
            self.assertEqual(good.returncode, 0, good.stderr)
            self.assertIn("C11_STALE_CHECKPOINT_NO_LISTING_AND_ORIGINAL_CALLBACK", good.stdout)
            for changes in ({"stale_cursor_age_ms":None},{"stale_cursor_age_ms":60000},
                            {"shared_1m_requests":[[e-365*86400000,e,15,e+1]]},
                            {"archive_public_receipts":1},{"original_entry_advice":[]}):
                with self.subTest(changes=changes):
                    result = run(changes)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn("C11_STALE_CHECKPOINT_NO_LISTING_AND_ORIGINAL_CALLBACK", result.stdout)

    def test_optional_veto_must_be_from_exact_close_and_original_producer(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "replay.log"
            tagged = dict(status="VETO", method="record_verified_veto", owner_code="native_primary_lane.py",
                          age_ms=4250, boundary=1795773600000)
            receipt = dict(status="JCT_ORIGINAL_5M_VETO", zero_orders=True,
                           verified_raw_archive_cache=True, pinned_remote=False, archive_public_receipts=0,
                           automatic_archive=True, automatic_stale_repair=False, reviewed_partial_repair=False,
                           roster_drop_return_verified=True, initial_cold_start_age_ms=5000,
                           observed_replay_age_ms=54750, replay_boundary=1795773600000)
            def run(veto):
                log.write_text(json.dumps({**receipt, "decision_sources": [veto]}), encoding="utf-8")
                return subprocess.run(
                    [sys.executable, "-I", "-B", str(Path(__file__).with_name("verify-replay.py")),
                     "early-roster-return", str(log), "yes", "no"],
                    capture_output=True, text=True, check=False,
                )
            self.assertEqual(run(tagged).returncode, 0)
            for wrong in ({"boundary": 1795772700000}, {"age_ms": 60000}, {"owner_code": "synthetic.py"}):
                with self.subTest(wrong=wrong):
                    result = run({**tagged, **wrong})
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("ORIGINAL_STRATEGY_VERDICT_NOT_PROVEN", result.stderr)


class ReleaseTransportProtocol(unittest.TestCase):
    def test_expired_redirect_and_pin_retention(self):
        cmd=[sys.executable,"-I","-B",str(Path(__file__).with_name("test_release_fixture_transport.py"))]
        reply=subprocess.run(cmd,capture_output=True,text=True,check=False)
        self.assertEqual(reply.returncode,0,reply.stdout+reply.stderr)

    def test_pinned_artifact_fixture_reuse(self):
        cmd=[sys.executable,"-I","-B",str(Path(__file__).with_name("test_replay_artifact_envelope.py"))]
        reply=subprocess.run(cmd,capture_output=True,text=True,check=False)
        self.assertEqual(reply.returncode,0,reply.stdout+reply.stderr)


if __name__ == "__main__":
    unittest.main()
