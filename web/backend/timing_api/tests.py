import os
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from .explain import ExplainError, explain_path
from .models import Analysis

C17 = settings.REPO_ROOT / "examples" / "c17.bench"
SAMPLE_LIB = settings.REPO_ROOT / "examples" / "sample.lib"
NANGATE = settings.REPO_ROOT / ".cache" / "nangate45_typ.lib.gz"


class AnalyzeTests(TestCase):
    def test_examples_listed(self):
        data = self.client.get("/api/examples/").json()
        self.assertIn("examples/c17.bench", data["netlists"])
        self.assertIn("iscas85/c432.bench", data["netlists"])
        self.assertIn("sample.lib", data["libraries"])

    def test_upload_nldm(self):
        response = self.client.post("/api/analyses/", {
            "netlist": SimpleUploadedFile("c17.bench", C17.read_bytes()),
            "library": SimpleUploadedFile("sample.lib", SAMPLE_LIB.read_bytes()),
        })
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual(data["engine"], "nldm")
        self.assertEqual(data["circuit"], "c17")
        self.assertAlmostEqual(data["summary"]["circuit_delay_ps"], 120.5828, places=3)
        nets = [s["net"] for s in data["critical_path"]]
        self.assertEqual(nets, ["3", "11", "16", "22"])
        # the highlighted edges are exactly the consecutive path hops
        critical_edges = {(e["source"], e["target"]) for e in data["edges"] if e["critical"]}
        self.assertEqual(critical_edges, {("3", "11"), ("11", "16"), ("16", "22")})
        self.assertEqual({n["id"] for n in data["nodes"] if n["critical"]}, set(nets))
        self.assertNotIn("report_text", data)
        self.assertEqual(Analysis.objects.count(), 1)

    def test_example_selection_and_report_download(self):
        data = self.client.post("/api/analyses/", {
            "netlist_example": "examples/rca4.bench", "library_example": "sample.lib",
        }).json()
        report = self.client.get(f"/api/analyses/{data['id']}/report.txt")
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"Critical path:", report.content)

    def test_bad_netlist_reports_error_without_server_paths(self):
        response = self.client.post("/api/analyses/", {
            "netlist": SimpleUploadedFile("bad.bench", b"INPUT(1)\n2 = NAND(1, 9)\nOUTPUT(2)\n"),
            "library_example": "sample.lib",
        })
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"]
        self.assertIn("undriven net '9'", detail)
        self.assertTrue(detail.startswith("bad.bench"), detail)

    def test_unknown_example_rejected(self):
        response = self.client.post("/api/analyses/", {
            "netlist_example": "../../etc/passwd", "library_example": "sample.lib",
        })
        self.assertEqual(response.status_code, 400)

    def test_liberty_rise_fall(self):
        if not NANGATE.exists():
            self.skipTest("run `python benchmarks/common.py` to download Nangate 45nm")
        data = self.client.post("/api/analyses/", {
            "netlist_example": "iscas85/c432.bench", "library_example": "nangate45_typ.lib.gz",
        }).json()
        self.assertEqual(data["engine"], "liberty")
        self.assertAlmostEqual(data["summary"]["circuit_delay_ps"], 783.352, places=2)  # = OpenSTA
        self.assertEqual(len(data["critical_path"]), 21)
        self.assertIn(data["critical_path"][-1]["transition"], ("rise", "fall"))


def _fake_response(text="## Path\nIt is slow.", stop_reason="end_turn"):
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason,
        model="claude-opus-5-5",
    )


class ExplainTests(TestCase):
    def setUp(self):
        self.id = self.client.post("/api/analyses/", {
            "netlist_example": "examples/c17.bench", "library_example": "sample.lib",
        }).json()["id"]

    @mock.patch("timing_api.explain.anthropic.Anthropic")
    def test_explain_sends_path_report_and_caches(self, client_cls):
        create = client_cls.return_value.beta.messages.create
        create.return_value = _fake_response()

        first = self.client.post(f"/api/analyses/{self.id}/explain/", {}, content_type="application/json")
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(first.json()["explanation"], "## Path\nIt is slow.")
        self.assertFalse(first.json()["cached"])

        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs["model"], "claude-opus-5-5")
        self.assertEqual(kwargs["fallbacks"], "default")
        prompt = kwargs["messages"][0]["content"]
        self.assertIn("Critical path, launch to capture", prompt)
        self.assertIn("NAND2_X1", prompt)

        second = self.client.post(f"/api/analyses/{self.id}/explain/", {}, content_type="application/json")
        self.assertTrue(second.json()["cached"])
        self.assertEqual(create.call_count, 1)

        self.client.post(f"/api/analyses/{self.id}/explain/", {"refresh": True}, content_type="application/json")
        self.assertEqual(create.call_count, 2)

    @mock.patch("timing_api.explain.anthropic.Anthropic")
    def test_refusal_is_an_error(self, client_cls):
        client_cls.return_value.beta.messages.create.return_value = _fake_response("", "refusal")
        response = self.client.post(f"/api/analyses/{self.id}/explain/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 422)

    @override_settings(STA_EXPLAIN_MODEL="claude-haiku-5-5")
    @mock.patch("timing_api.explain.anthropic.Anthropic")
    def test_no_fallbacks_for_models_without_them(self, client_cls):
        create = client_cls.return_value.beta.messages.create
        create.return_value = _fake_response()
        explain_path("report")
        self.assertNotIn("fallbacks", create.call_args.kwargs)

    def test_missing_credentials_is_a_clear_503(self):
        # real SDK, no network: with no key it fails while building the request
        env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
        with mock.patch.dict(os.environ, env, clear=True):
            response = self.client.post(f"/api/analyses/{self.id}/explain/", {}, content_type="application/json")
        if response.status_code != 503 and "credentials" not in response.json().get("detail", ""):
            self.skipTest("a credential profile on disk is configured; can't simulate 'no credentials'")
        self.assertEqual(response.status_code, 503, response.content[:300])
        self.assertIn("ANTHROPIC_API_KEY", response.json()["detail"])

    @mock.patch("timing_api.views.explain_path")
    def test_llm_error_status_passed_through(self, explain):
        explain.side_effect = ExplainError("no key", 503)
        response = self.client.post(f"/api/analyses/{self.id}/explain/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"], "no key")
