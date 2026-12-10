"""Pure portal configuration checks; never start a business service."""
import argparse
from pathlib import Path
import runpy
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = runpy.run_path(str(ROOT / "run/start_portal.py"))


class PortalConfigTests(unittest.TestCase):
    def test_config_keeps_paths_methods_and_errors(self):
        with tempfile.TemporaryDirectory(prefix="qa portal ") as directory:
            root = Path(directory)
            (root / "index.html").write_text("portal", encoding="utf-8")
            (root / "mime.types").write_text("types {}", encoding="utf-8")
            config = LAUNCHER["render_config"](root, root / "mime.types", 19090)
        self.assertNotIn("__DIST_ROOT__", config)
        self.assertIn("listen 127.0.0.1:19090;", config)
        # One backend hosts the strategy adapters; no separate strategy ports.
        self.assertEqual(config.count("proxy_pass http://127.0.0.1:18089;"), 5)
        self.assertNotIn("18091", config)
        self.assertNotIn("18092", config)
        self.assertIn("location /vpa/api/", config)
        self.assertIn("location /chanvpa/api/", config)
        self.assertIn("location /dragon/api/", config)
        self.assertIn("proxy_intercept_errors off;", config)
        self.assertIn("proxy_next_upstream off;", config)
        self.assertIn("try_files $uri $uri/ =404;", config)
        self.assertNotIn("rewrite ", config)
        self.assertNotIn("proxy_method", config)

    def test_missing_build_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(FileNotFoundError):
                LAUNCHER["render_config"](root, root / "mime.types", 19090)

    def test_missing_mime_types_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index.html").touch()
            with self.assertRaises(FileNotFoundError):
                LAUNCHER["render_config"](root, root / "missing", 19090)

    def test_rejects_config_injection_in_path(self):
        for name in ('unsafe$path', 'unsafe;path'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                LAUNCHER["config_path"](ROOT / name)

    def test_port_boundaries(self):
        parse = LAUNCHER["port_number"]
        self.assertEqual(parse("19090"), 19090)
        for value in ("0", "65536", "invalid"):
            with self.subTest(value=value), self.assertRaises(argparse.ArgumentTypeError):
                parse(value)

    def test_fnos_profile_is_the_only_dev_profile(self):
        profile = LAUNCHER["load_profile"]("fnos-dev")
        self.assertEqual(profile["environment"], "dev")
        self.assertEqual(profile["backend_upstream"], "http://127.0.0.1:18089")
        self.assertEqual(profile["funnel_upstream"], "http://127.0.0.1:18089")
        self.assertFalse((ROOT / "deploy/navigation/environments/windows-dev.json").exists())
        self.assertFalse((ROOT / "deploy/navigation/environments/ubuntu-dev.json").exists())

    def test_profiles_and_proxy_contract(self):
        prod = LAUNCHER["load_profile"]("prod")
        public = LAUNCHER["public_configuration"](prod)
        self.assertEqual(public["environment"], "prod")
        self.assertEqual(set(public), {"environment", "label", "strategies"})
        self.assertEqual(set(public["strategies"]), {"funnel", "vpa", "chanvpa", "dragon"})
        self.assertFalse(public["strategies"]["vpa"]["enabled"])
        self.assertFalse(public["strategies"]["dragon"]["enabled"])
        self.assertIn("return 503", LAUNCHER["proxy_directive"](None))
        for unsafe in ('http://host:80;return 200', 'http://host:80/path', 'https://host:80'):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                LAUNCHER["proxy_directive"](unsafe)

    def test_deployment_uses_separate_portal_image(self):
        compose = (ROOT / "deploy/35/compose.yaml").read_text(encoding="utf-8")
        self.assertIn('quantaxis-portal:${QUANTAXIS_IMAGE_TAG', compose)
        self.assertIn('dockerfile: frontend/Dockerfile', compose)
        dockerfile = (ROOT / "frontend/Dockerfile").read_text(encoding="utf-8")
        self.assertIn('npm ci', dockerfile)
        self.assertIn('FROM nginx:', dockerfile)


if __name__ == "__main__":
    unittest.main()
