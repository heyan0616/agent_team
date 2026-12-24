from __future__ import annotations

import mimetypes
from pathlib import Path

from app.core.errors import not_found
from app.core.utils import safe_filename
from app.domain.models import Artifact


class ArtifactStore:
    """File-backed deliverables with a tiny JSON sidecar index."""

    def __init__(self, workspace_dir: Path):
        self.workspace = Path(workspace_dir)
        self.root = self.workspace / "artifacts"
        self.root.mkdir(parents=True, exist_ok=True)

    def create(
        self,
        run_id: str,
        name: str,
        content: str | bytes,
        media_type: str | None = None,
        step_id: str | None = None,
        description: str = "",
    ) -> Artifact:
        folder = self.root / safe_filename(run_id, "run")
        folder.mkdir(parents=True, exist_ok=True)
        artifact = Artifact(run_id=run_id, name=name, step_id=step_id, description=description)
        safe = safe_filename(name, "artifact")
        artifact.media_type = media_type or mimetypes.guess_type(safe)[0] or (
            "text/markdown" if safe.lower().endswith(".md") else "text/plain"
        )
        filename = f"{artifact.id}-{safe}"
        data = content.encode("utf-8") if isinstance(content, str) else content
        path = folder / filename
        path.write_bytes(data)
        artifact.size_bytes = len(data)
        artifact.storage_uri = str(path.relative_to(self.workspace))
        sidecar = folder / f"{artifact.id}.json"
        sidecar.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
        return artifact

    def content_path(self, artifact_id: str) -> tuple[Path, Artifact]:
        for path in self.root.glob(f"*/{artifact_id}.json"):
            try:
                artifact = Artifact.model_validate_json(path.read_text(encoding="utf-8"))
                content = self.workspace / artifact.storage_uri
                if content.exists() and content.is_file():
                    return content, artifact
            except (OSError, ValueError):
                continue
        raise not_found("artifact", artifact_id)

    def metadata(self, artifact_id: str) -> Artifact:
        _, artifact = self.content_path(artifact_id)
        return artifact

