"""Checks the deploy files (compose, Jaeger config, Dockerfile, .env.example) without Docker."""
import ast
import pathlib
import re
import unittest

import yaml

BACKEND = pathlib.Path(__file__).resolve().parent
DEPLOY = BACKEND.parent / "deploy"


def _yaml(path: pathlib.Path) -> dict:
    return yaml.safe_load(path.read_text())


def _published_ports(service: dict) -> list[str]:
    return [str(p) for p in service.get("ports", [])]


class TestCompose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = _yaml(DEPLOY / "docker-compose.yml")["services"]

    def test_jaeger_service_exists(self):
        self.assertIn("jaeger", self.services)

    def test_jaeger_image_is_pinned(self):
        image = self.services["jaeger"]["image"]
        self.assertIn(":", image)
        tag = image.rsplit(":", 1)[1]
        self.assertNotEqual(tag, "latest")
        self.assertRegex(tag, r"^\d")

    def test_jaeger_and_gatus_ports_bind_to_localhost(self):
        for name in ("jaeger", "gatus"):
            for port in _published_ports(self.services[name]):
                self.assertTrue(port.startswith("127.0.0.1:"), f"{name} publishes {port}")

    def test_jaeger_does_not_publish_otlp_port(self):
        for port in _published_ports(self.services["jaeger"]):
            self.assertNotIn("4318", port)

    def test_jaeger_has_memory_limit(self):
        self.assertTrue(self.services["jaeger"].get("mem_limit"))

    def test_backend_sends_traces_to_the_jaeger_service(self):
        value = self.services["backend"]["environment"]["OTEL_EXPORTER_OTLP_ENDPOINT"]
        # The default after "-" must use the compose service name as host.
        self.assertRegex(value, r"http://jaeger:\d+")


class TestJaegerConfig(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cfg = _yaml(DEPLOY / "jaeger" / "config.yaml")
        cls.backends = cls.cfg["extensions"]["jaeger_storage"]["backends"]

    def test_pipeline_exporter_uses_an_existing_store(self):
        pipeline = self.cfg["service"]["pipelines"]["traces"]
        self.assertTrue(pipeline["exporters"])
        for name in pipeline["exporters"]:
            store = self.cfg["exporters"][name]["trace_storage"]
            self.assertIn(store, self.backends)

    def test_query_reads_from_an_existing_store(self):
        store = self.cfg["extensions"]["jaeger_query"]["storage"]["traces"]
        self.assertIn(store, self.backends)

    def test_pipeline_receivers_are_defined(self):
        for name in self.cfg["service"]["pipelines"]["traces"]["receivers"]:
            self.assertIn(name, self.cfg["receivers"])
        self.assertIn("otlp", self.cfg["receivers"])

    def test_memory_store_has_a_trace_limit(self):
        memory_stores = [b["memory"] for b in self.backends.values() if "memory" in b]
        self.assertTrue(memory_stores)
        for mem in memory_stores:
            self.assertIn("max_traces", mem)
            self.assertLessEqual(mem["max_traces"], 20000)
            self.assertGreater(mem["max_traces"], 0)

    def test_extensions_in_service_are_configured(self):
        for name in self.cfg["service"]["extensions"]:
            self.assertIn(name, self.cfg["extensions"])


class TestDockerfile(unittest.TestCase):
    def setUp(self):
        text = (BACKEND / "Dockerfile").read_text()
        copied = set()
        for line in text.splitlines():
            if line.startswith("COPY ") and "--from" not in line:
                copied.update(t for t in line.split()[1:-1] if t.endswith(".py"))
        self.copied = copied

    def test_tracing_and_main_are_copied(self):
        self.assertIn("tracing.py", self.copied)
        self.assertIn("main.py", self.copied)

    def test_every_local_module_needed_by_main_is_copied(self):
        needed, todo = set(), ["main.py"]
        while todo:
            name = todo.pop()
            if name in needed:
                continue
            needed.add(name)
            for node in ast.walk(ast.parse((BACKEND / name).read_text())):
                modules = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                elif isinstance(node, ast.Constant) and str(node.value).endswith(".py"):
                    modules = [node.value.removesuffix(".py")]  # a script started by file name
                files = [f"{m.split('.')[0]}.py" for m in modules]
                todo.extend(f for f in files if (BACKEND / f).is_file())
        self.assertIn("audio_decode.py", needed)
        self.assertEqual(needed - self.copied, set(), "modules missing in the Dockerfile COPY line")

    def test_every_download_has_a_checksum(self):
        lines = (BACKEND / "Dockerfile").read_text().splitlines()
        downloads = [l for l in lines if l.startswith("ADD ") and "https://" in l]
        self.assertTrue(downloads)
        for line in downloads:
            self.assertRegex(line, r"--checksum=sha256:[0-9a-f]{64}\s")

    def test_tests_are_not_copied_into_the_image(self):
        self.assertFalse([f for f in self.copied if f.startswith("test")])


class TestEnvExample(unittest.TestCase):
    def test_otel_lines_have_no_real_secret(self):
        lines = (DEPLOY / ".env.example").read_text().splitlines()
        otel = [l for l in lines if re.match(r"\s*#?\s*OTEL_", l)]
        self.assertTrue(otel)
        for line in otel:
            if line.lstrip().startswith("#"):
                continue
            value = line.split("=", 1)[1].strip()
            # Only plain settings or placeholders are fine (number, URL without credentials, <...>).
            self.assertNotRegex(value, r"://[^/@\s]+:[^/@\s]+@", "credentials in URL")
            self.assertNotRegex(value, r"(?i)(key|token|secret|bearer)")
            self.assertRegex(value, r"^(<[^>]+>|[\d.]+|https?://[^\s@]+|)$")

    def test_otel_headers_are_not_set(self):
        # OTLP headers usually carry an API key, so they must not be active in the example file.
        for line in (DEPLOY / ".env.example").read_text().splitlines():
            self.assertFalse(line.startswith("OTEL_EXPORTER_OTLP_HEADERS"))


if __name__ == "__main__":
    unittest.main()
