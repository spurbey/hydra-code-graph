"""Stage 1: File Walker.

Walks a repository and discovers source files, filtering out ignored files
based on git and .hcgignore, and assigning a language based on extension.
"""

from __future__ import annotations

import fnmatch
import subprocess
from pathlib import Path


class FileWalker:
    def __init__(self, repo_path: Path | str) -> None:
        self.repo_path = Path(repo_path).resolve()
        self._hcgignore_patterns: list[str] = self._load_hcgignore()

    def _load_hcgignore(self) -> list[str]:
        ignore_path = self.repo_path / ".hcgignore"
        if not ignore_path.exists():
            return []
        
        patterns = []
        for line in ignore_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line)
        return patterns

    def _is_ignored_by_hcg(self, rel_path: str) -> bool:
        for pattern in self._hcgignore_patterns:
            if fnmatch.fnmatch(rel_path, pattern) or fnmatch.fnmatch(rel_path, f"{pattern}/*"):
                return True
        return False

    def _detect_language(self, path: Path) -> str | None:
        ext = path.suffix.lower()
        if ext == ".py":
            return "python"
        if ext in (".ts", ".tsx", ".js", ".jsx"):
            return "typescript"
        return None

    def walk(self) -> list[tuple[Path, str]]:
        """Walk the repository and return a list of (absolute_path, language).
        
        Uses git ls-files if available to respect .gitignore completely.
        Falls back to manual rglob if not a git repo.
        """
        results: list[tuple[Path, str]] = []

        # Try git ls-files first
        is_git = (self.repo_path / ".git").exists()
        if is_git:
            try:
                proc = subprocess.run(
                    ["git", "ls-files"],
                    cwd=str(self.repo_path),
                    capture_output=True,
                    text=True,
                    check=True,
                )
                files = proc.stdout.splitlines()
                for f in files:
                    # Windows compat: git ls-files returns forward slashes
                    p = Path(f)
                    
                    if self._is_ignored_by_hcg(str(p.as_posix())):
                        continue
                        
                    lang = self._detect_language(p)
                    if lang:
                        abs_path = self.repo_path / p
                        if abs_path.is_file():
                            results.append((abs_path, lang))
                return results
            except subprocess.CalledProcessError:
                # Fallback if git fails for some reason
                pass

        # Fallback manual walk
        for p in self.repo_path.rglob("*"):
            if not p.is_file():
                continue
            
            try:
                rel_path = p.relative_to(self.repo_path)
            except ValueError:
                continue
                
            # Skip hidden git directory
            if ".git" in rel_path.parts:
                continue
                
            if self._is_ignored_by_hcg(str(rel_path.as_posix())):
                continue

            lang = self._detect_language(rel_path)
            if lang:
                results.append((p, lang))
                
        return results
