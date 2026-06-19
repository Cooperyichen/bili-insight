import re
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class DockerConfigurationTests(unittest.TestCase):
    def test_runtime_image_is_multistage_non_root_and_cache_clean(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        self.assertGreaterEqual(len(re.findall(r"^FROM ", dockerfile, re.MULTILINE)), 3)
        self.assertIn("FROM python:3.12-slim-bookworm AS runtime", dockerfile)
        self.assertIn("COPY --from=builder", dockerfile)
        self.assertIn("ca-certificates ffmpeg libgomp1", dockerfile)
        self.assertIn("rm -rf /var/lib/apt/lists/*", dockerfile)
        self.assertIn("PIP_NO_CACHE_DIR=1", dockerfile)
        self.assertRegex(dockerfile, r"(?m)^USER \$\{APP_UID\}:\$\{APP_GID\}$")
        self.assertIn("HEALTHCHECK", dockerfile)
        self.assertIn("python -m pip check", dockerfile)
        self.assertNotIn("sudo", dockerfile)

    def test_compose_hardening_volumes_and_loopback_binding(self):
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        parsed = yaml.safe_load(compose)
        service = parsed["services"]["app"]
        self.assertEqual(service["ports"], ["127.0.0.1:8765:8765"])
        self.assertEqual(service["user"], "10001:10001")
        self.assertEqual(service["cap_drop"], ["ALL"])
        self.assertTrue(service["read_only"])
        required = [
            '"127.0.0.1:8765:8765"',
            "bili-data:/data",
            "bili-models:/models",
            "bili-cache:/cache",
            "read_only: true",
            'user: "10001:10001"',
            "cap_drop:\n      - ALL",
            "no-new-privileges:true",
            "init: true",
            "restart: unless-stopped",
            "pids_limit: 512",
            "mem_limit: 10g",
            'cpus: "4.0"',
            "/tmp:rw,noexec,nosuid,nodev,size=2g",
            "BILI_INSIGHT_WORK_DIR: /tmp/bili-insight",
            'BILI_INSIGHT_MAX_DISK_MB: "1536"',
        ]
        for value in required:
            with self.subTest(value=value):
                self.assertIn(value, compose)
        self.assertNotRegex(compose, r'(?m)^\s*-\s*"?8765:8765')

    def test_container_write_paths_are_explicit(self):
        dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        for path in ("/data", "/models", "/cache"):
            self.assertIn(path, dockerfile)
            self.assertIn(path, compose)
        self.assertIn("TMPDIR=/tmp", dockerfile)
        self.assertIn("BILI_INSIGHT_WORK_DIR=/tmp/bili-insight", dockerfile)
        self.assertIn("BILI_INSIGHT_ALLOW_NON_LOOPBACK=1", dockerfile)

    def test_docker_context_excludes_local_and_vcs_state(self):
        ignored = set((ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines())
        self.assertTrue({".git", ".venv", "__pycache__", ".pytest_cache"} <= ignored)
