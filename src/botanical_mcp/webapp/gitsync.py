"""Keep the herbarium in a (private) GitHub repository: clone on start, pull before writes, commit+push after.

Configured via environment:
  HERBARIUM_GIT_URL     https://github.com/<you>/<repo>.git  (the repo that contains herbarium/)
  HERBARIUM_GIT_BRANCH  default: main
  GITHUB_TOKEN          fine-grained token with "Contents: read & write" on that repo only
The token is passed through an in-memory credential helper and never written into .git/config or logs.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

from botanical_mcp.core.logging import get_logger, log_event

logger = get_logger("app.git")


class GitSync:
    def __init__(self, workdir: Path, url: str | None, branch: str = "main", token: str | None = None) -> None:
        self.workdir = workdir
        self.url = url
        self.branch = branch
        self.token = token
        self._lock = asyncio.Lock()

    @classmethod
    def from_env(cls, workdir: Path) -> GitSync:
        return cls(
            workdir,
            os.environ.get("HERBARIUM_GIT_URL"),
            os.environ.get("HERBARIUM_GIT_BRANCH", "main"),
            os.environ.get("GITHUB_TOKEN"),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def _git(self, *args: str, cwd: Path | None = None) -> str:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        cmd = ["git"]
        if self.token:
            env["GIT_TOKEN"] = self.token
            helper = '!f() { echo "username=x-access-token"; echo "password=$GIT_TOKEN"; }; f'
            cmd += ["-c", f"credential.helper={helper}"]
        cmd += ["-c", "user.name=Botanical App", "-c", "user.email=botanical-app@users.noreply.github.com", *args]
        out = subprocess.run(  # noqa: S603 - fixed git argv, no shell
            cmd,
            cwd=cwd or self.workdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if out.returncode != 0:
            raise RuntimeError(f"git {args[0]} failed: {out.stderr.strip()[:300]}")
        return out.stdout

    def ensure_clone(self) -> None:
        if not self.enabled:
            return
        if (self.workdir / ".git").is_dir():
            self._git("pull", "--rebase", "--autostash", "origin", self.branch)
            return
        self.workdir.parent.mkdir(parents=True, exist_ok=True)
        self._git("clone", "--depth", "50", "--branch", self.branch, self.url or "", str(self.workdir), cwd=self.workdir.parent)
        log_event(logger, "cloned herbarium repository", branch=self.branch)

    async def pull(self) -> None:
        if self.enabled:
            async with self._lock:
                await asyncio.to_thread(self._git, "pull", "--rebase", "--autostash", "origin", self.branch)

    async def commit_and_push(self, message: str) -> bool:
        if not self.enabled:
            return False
        async with self._lock:

            def work() -> bool:
                self._git("add", "herbarium")
                if not self._git("status", "--porcelain", "herbarium").strip():
                    return False
                self._git("commit", "-m", message)
                try:
                    self._git("push", "origin", f"HEAD:{self.branch}")
                except RuntimeError:
                    self._git("pull", "--rebase", "origin", self.branch)
                    self._git("push", "origin", f"HEAD:{self.branch}")
                return True

            return await asyncio.to_thread(work)
