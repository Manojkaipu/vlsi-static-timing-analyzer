import uuid

from django.db import models


class Analysis(models.Model):
    """One STA run. `result` holds the JSON the UI renders (see services.run_analysis)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    circuit = models.CharField(max_length=200)
    library = models.CharField(max_length=200)
    engine = models.CharField(max_length=16)
    mapping = models.CharField(max_length=16, blank=True, default="")
    result = models.JSONField()
    report_text = models.TextField()
    explanation = models.TextField(blank=True, default="")
    explanation_model = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.circuit} / {self.library} ({self.created_at:%Y-%m-%d %H:%M})"
