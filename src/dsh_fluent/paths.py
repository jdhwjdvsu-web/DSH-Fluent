"""Installed resources are read-only; all task data lives in an explicit workspace."""
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path


def resource_root() -> Path:
    return Path(str(files("dsh_fluent").joinpath("assets")))


@dataclass(frozen=True)
class ApplicationPaths:
    workspace_root: Path
    config_root: Path | None = None
    ui_root: Path | None = None
    artifact_root: Path | None = None

    def __post_init__(self):
        assets = resource_root()
        object.__setattr__(self, "workspace_root", Path(self.workspace_root).resolve())
        object.__setattr__(self, "config_root", Path(self.config_root or assets / "config").resolve())
        object.__setattr__(self, "ui_root", Path(self.ui_root or assets / "ui").resolve())
        object.__setattr__(self, "artifact_root", Path(self.artifact_root or self.workspace_root).resolve())
        # Never use the installed package directory for mutable workspaces.
        if self.workspace_root == assets or assets in self.workspace_root.parents:
            raise ValueError("Workspace must be outside installed package assets")
