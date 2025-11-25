#!/usr/bin/env python3
"""
language_tagger.py

Utility that discovers all Semgrep projects for a deployment, infers the
languages used by each project from their most recent full scan metrics, and
ensures each language is represented as a Semgrep project tag.

The script only requires the SEMGREP_APP_TOKEN environment variable and will
automatically discover the deployment slug and id before making subsequent API
calls.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import quote

import requests


LOGGER = logging.getLogger("language_tagger")


class SemgrepLanguageTagger:
    """Encapsulates the workflow for tagging projects with detected languages."""

    BASE_URL = "https://semgrep.dev/api/v1"

    def __init__(self, api_token: str) -> None:
        if not api_token:
            raise ValueError("A SEMGREP_APP_TOKEN must be provided.")

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Authorization": f"Bearer {api_token.strip()}",
                "Accept": "application/json",
            }
        )
        self.deployment_slug: Optional[str] = None
        self.deployment_id: Optional[str] = None

    # --- Discovery helpers -------------------------------------------------

    def discover_deployment(self) -> None:
        """Populate deployment slug and id using only the API token."""
        url = f"{self.BASE_URL}/deployments"
        LOGGER.debug("Discovering deployment via %s", url)

        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        deployments = response.json().get("deployments", [])

        if not deployments:
            raise RuntimeError("No deployments found for the provided token.")

        deployment = deployments[0]
        self.deployment_slug = deployment["slug"]
        self.deployment_id = str(deployment["id"])

        LOGGER.info(
            "Discovered deployment '%s' (slug=%s id=%s)",
            deployment.get("name"),
            self.deployment_slug,
            self.deployment_id,
        )

    # --- Project enumeration -----------------------------------------------

    def fetch_all_projects(self) -> List[Dict]:
        """Return every project for the deployment, handling pagination."""
        if not self.deployment_id:
            raise RuntimeError("Deployment ID not set.")

        projects: List[Dict] = []
        page = 0
        page_size = 100

        while True:
            params = {"page": page, "page_size": page_size}
            url = f"{self.BASE_URL}/deployments/{quote(self.deployment_id)}/projects"
            LOGGER.debug("Fetching projects page %s via %s", page, url)

            response = self.session.get(url, params=params, timeout=30)
            response.raise_for_status()
            payload = response.json()

            page_projects = payload.get("projects", [])
            LOGGER.info("Retrieved %d projects on page %d", len(page_projects), page)
            projects.extend(page_projects)

            if len(page_projects) < page_size:
                break
            page += 1

        LOGGER.info("Discovered %d total projects", len(projects))
        return projects

    # --- Language detection ------------------------------------------------

    def _fetch_latest_scan_id(self, project_id: int) -> Optional[int]:
        """Fetch the most recent scan id for the given project."""
        if not self.deployment_id:
            raise RuntimeError("Deployment ID not set.")

        url = f"{self.BASE_URL}/deployments/{self.deployment_id}/scans/search"
        body = {
            "repository_id": project_id,
            "branch": "",
            "cursor": "",
            "limit": 1,
        }
        LOGGER.debug("Fetching latest scan via %s payload=%s", url, body)

        response = self.session.post(url, json=body, timeout=30)
        response.raise_for_status()
        scans = response.json().get("scans", [])

        if not scans:
            LOGGER.warning("No scans found for project_id=%s", project_id)
            return None

        scan_id = scans[0]["id"]
        LOGGER.debug("Most recent scan id for project_id=%s is %s", project_id, scan_id)
        return scan_id

    def _fetch_scan_metrics(self, scan_id: int) -> Dict:
        """Return the scan metrics payload for a scan id."""
        if not self.deployment_id:
            raise RuntimeError("Deployment ID not set.")

        url = f"{self.BASE_URL}/deployments/{self.deployment_id}/scan/{scan_id}"
        LOGGER.debug("Fetching scan metrics via %s", url)

        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _extract_languages(scan_metrics: Dict) -> List[str]:
        """Extract language names from the scan metrics parse_rate structure."""
        stats = scan_metrics.get("stats") or {}
        parse_rate = stats.get("parse_rate") or {}
        languages = sorted(parse_rate.keys())

        LOGGER.debug("Detected languages from parse_rate: %s", languages)
        return languages

    def detect_project_languages(self, project: Dict) -> List[str]:
        """Infer the set of languages for a specific project."""
        project_id = project.get("id")
        if project_id is None:
            LOGGER.warning("Skipping project without id: %s", project)
            return []

        scan_id = self._fetch_latest_scan_id(project_id)
        if not scan_id:
            return []

        metrics = self._fetch_scan_metrics(scan_id)
        languages = self._extract_languages(metrics)

        if languages:
            LOGGER.info(
                "Project %s uses languages: %s", project.get("name"), ", ".join(languages)
            )
        else:
            LOGGER.info("No language data available for project %s", project.get("name"))
        return languages

    # --- Tag management ----------------------------------------------------

    def _tag_exists(self, project: Dict, tag: str) -> bool:
        """Check whether a tag already exists on the project payload."""
        existing_tags = project.get("tags") or []
        return tag in existing_tags

    def _add_tag_to_project(self, project_name: str, tag: str) -> None:
        """Invoke the Semgrep API to add a tag to a project."""
        if not self.deployment_slug:
            raise RuntimeError("Deployment slug not set.")

        encoded_project_name = quote(project_name, safe="")
        url = f"{self.BASE_URL}/deployments/{self.deployment_slug}/projects/{encoded_project_name}/tags"
        payload = {"tags": [tag]}
        headers = {"Content-Type": "application/json"}
        LOGGER.debug("Adding tag %s via %s", tag, url)

        response = self.session.put(
            url,
            json=payload,
            headers=headers,
            timeout=30,
        )
        response.raise_for_status()
        LOGGER.info("Tag '%s' added to project %s", tag, project_name)

    def apply_language_tags(self, project: Dict, languages: List[str]) -> None:
        """Ensure each language is represented as a project tag."""
        if not languages:
            return

        project_name = project.get("name") or "unknown"
        for language in languages:
            tag_value = language.lower()
            if self._tag_exists(project, tag_value):
                LOGGER.debug(
                    "Project %s already has tag %s; skipping", project_name, tag_value
                )
                continue

            try:
                self._add_tag_to_project(project_name, tag_value)
                project.setdefault("tags", []).append(tag_value)
            except requests.HTTPError as exc:
                LOGGER.error(
                    "Failed to add tag '%s' to project %s: %s",
                    tag_value,
                    project_name,
                    exc.response.text if exc.response else exc,
                )

    # --- Public workflow ---------------------------------------------------

    def run(self) -> None:
        """Entry point for tagging every project."""
        self.discover_deployment()
        projects = self.fetch_all_projects()

        for project in projects:
            project_name = project.get("name")
            LOGGER.info("Processing project %s", project_name)

            try:
                languages = self.detect_project_languages(project)
                self.apply_language_tags(project, languages)
            except requests.HTTPError as exc:
                LOGGER.error(
                    "API error while processing %s: %s",
                    project_name,
                    exc.response.text if exc.response else exc,
                )
            except Exception as exc:
                LOGGER.exception("Unexpected error while processing %s: %s", project_name, exc)


def _configure_logging(log_path: Path) -> None:
    """Configure console and file logging for auditing."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)

    LOGGER.setLevel(logging.INFO)
    LOGGER.addHandler(file_handler)
    LOGGER.addHandler(console_handler)


def main() -> None:
    token = os.getenv("SEMGREP_APP_TOKEN")
    if not token:
        LOGGER.error("SEMGREP_APP_TOKEN is not set. Please export the token and retry.")
        sys.exit(1)

    log_file = Path(__file__).resolve().with_suffix(".log")
    _configure_logging(log_file)
    LOGGER.info("Starting language tagging workflow")

    tagger = SemgrepLanguageTagger(token)
    try:
        tagger.run()
        LOGGER.info("Language tagging workflow completed successfully.")
    except Exception as exc:
        LOGGER.exception("Workflow failed: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

