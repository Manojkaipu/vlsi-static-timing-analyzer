from __future__ import annotations

import re
import tempfile
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from .explain import ExplainError, explain_path
from .models import Analysis
from .services import explain_report, run_analysis

_SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")


def _examples() -> dict[str, dict[str, Path]]:
    """Netlists and libraries shipped with the repository, keyed by a stable id."""
    root = settings.REPO_ROOT
    netlists = {f"examples/{p.name}": p for p in sorted((root / "examples").glob("*.bench"))}
    netlists.update({f"iscas85/{p.name}": p for p in sorted((root / "benchmarks" / "iscas85").glob("*.bench"))})
    libraries = {"sample.lib": root / "examples" / "sample.lib"}
    nangate = root / ".cache" / "nangate45_typ.lib.gz"
    if nangate.exists():
        libraries["nangate45_typ.lib.gz"] = nangate
    return {"netlists": netlists, "libraries": libraries}


def _summary(analysis: Analysis) -> dict:
    return {
        "id": str(analysis.id),
        "created_at": analysis.created_at.isoformat(),
        "circuit": analysis.circuit,
        "library": analysis.library,
        "engine": analysis.engine,
        "mapping": analysis.mapping or None,
        "circuit_delay_ps": analysis.result["summary"]["circuit_delay_ps"],
    }


def _detail(analysis: Analysis) -> dict:
    return {
        **analysis.result,
        "id": str(analysis.id),
        "created_at": analysis.created_at.isoformat(),
        "explanation": analysis.explanation or None,
        "explanation_model": analysis.explanation_model or None,
    }


class ExamplesView(APIView):
    def get(self, request):
        ex = _examples()
        return Response({kind: sorted(items) for kind, items in ex.items()})


class AnalysisListView(APIView):
    parser_classes = [MultiPartParser, FormParser]

    def get(self, request):
        return Response([_summary(a) for a in Analysis.objects.only(
            "id", "created_at", "circuit", "library", "engine", "mapping", "result")[:20]])

    def post(self, request):
        mapping = request.data.get("mapping") or "exact"
        examples = _examples()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                bench = self._input(request, "netlist", examples["netlists"], Path(tmp), ".bench")
                library = self._input(request, "library", examples["libraries"], Path(tmp), ".lib")
                result = run_analysis(bench, library, mapping)
            except (ValueError, KeyError, UnicodeDecodeError, OSError) as exc:
                detail = _error_text(exc, [tmp, settings.REPO_ROOT])
                return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)

        report_text = result.pop("report_text")
        analysis = Analysis.objects.create(
            circuit=result["circuit"],
            library=result["library"],
            engine=result["engine"],
            mapping=result["mapping"] or "",
            result=result,
            report_text=report_text,
        )
        return Response(_detail(analysis), status=status.HTTP_201_CREATED)

    @staticmethod
    def _input(request, field: str, examples: dict[str, Path], tmp: Path, default_suffix: str) -> Path:
        """An uploaded file (`<field>`) or a bundled example (`<field>_example`)."""
        upload = request.FILES.get(field)
        if upload is not None:
            if upload.size > settings.MAX_UPLOAD_BYTES:
                raise ValueError(f"{field} file is larger than {settings.MAX_UPLOAD_BYTES // 2**20} MB")
            name = _SAFE_NAME.sub("_", Path(upload.name).name).strip("._") or field
            if not (name.endswith(default_suffix) or name.endswith(".gz") or "." in name):
                name += default_suffix
            path = tmp / name
            with open(path, "wb") as f:
                for chunk in upload.chunks():
                    f.write(chunk)
            return path
        example = request.data.get(f"{field}_example")
        if example:
            if example not in examples:
                raise ValueError(f"unknown {field} example {example!r}")
            return examples[example]
        raise ValueError(f"upload a {field} file or choose an example")


class AnalysisDetailView(APIView):
    def get(self, request, pk):
        return Response(_detail(get_object_or_404(Analysis, pk=pk)))


class AnalysisReportView(APIView):
    def get(self, request, pk):
        analysis = get_object_or_404(Analysis, pk=pk)
        response = HttpResponse(analysis.report_text, content_type="text/plain; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{analysis.circuit}_timing.txt"'
        return response


class ExplainView(APIView):
    parser_classes = [JSONParser]

    def post(self, request, pk):
        analysis = get_object_or_404(Analysis, pk=pk)
        refresh = bool(request.data.get("refresh")) if isinstance(request.data, dict) else False
        if analysis.explanation and not refresh:
            return Response(self._payload(analysis, cached=True))
        prompt_report = explain_report(analysis.result)
        try:
            text, model = explain_path(prompt_report)
        except ExplainError as exc:
            return Response({"detail": exc.message}, status=exc.status)
        analysis.explanation, analysis.explanation_model = text, model
        analysis.save(update_fields=["explanation", "explanation_model"])
        return Response(self._payload(analysis, cached=False))

    @staticmethod
    def _payload(analysis: Analysis, cached: bool) -> dict:
        return {
            "explanation": analysis.explanation,
            "model": analysis.explanation_model,
            "cached": cached,
        }


def _error_text(exc: Exception, dirs: list) -> str:
    """Parse errors quote the full file path; don't leak server paths to the client."""
    text = str(exc) or exc.__class__.__name__
    for d in dirs:
        for form in {str(d), str(d).replace("\\", "/")}:
            text = text.replace(form + "\\", "").replace(form + "/", "")
    return text
