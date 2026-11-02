"""Explicit local VPA research workbench; market collections remain read only."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import socket
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def validate_port(value: str) -> int:
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError("port=1..65535 required")
    return port


def database_uri(config_file: Path | None) -> str:
    """Assemble the existing authoritative config; create no per-strategy config."""
    path = config_file or Path(os.getenv("QA_DATABASE_CONFIG") or
                               str(Path(os.environ["LOCALAPPDATA"]) / "quantaxis-local/database.json"))
    uri = json.loads(path.read_text(encoding="utf-8")).get("uri")
    if not isinstance(uri, str):
        raise ValueError("existing database.json must contain uri")
    parsed = urlsplit(uri)
    if (parsed.scheme != "mongodb" or parsed.hostname != "192.168.1.35" or parsed.port != 27017
            or not parsed.username or not parsed.password or parse_qs(parsed.query).get("authSource") != ["admin"]):
        raise ValueError("configured authenticated shared MongoDB required; no localhost fallback")
    return uri


async def serve(host: str, port: int, database_config: Path | None, initialize: bool) -> None:
    sys.path.insert(0, str(ROOT / "QUANTAXIS/QAStrategy"))
    from pymongo import MongoClient
    from tornado.httpserver import HTTPServer
    from tornado.web import Application
    import vpa.contracts as contracts
    from vpa import VPAParameters
    from vpa.components import component
    from vpa.service import ResearchService

    repository_type = component("QASU", "repository").ResearchRepository
    inputs_type = component("QAFetch", "inputs").MongoVPAInputs
    routes = component("QAWebServer", "handlers").vpa_routes
    client = MongoClient(database_uri(database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=16000, appname="quantaxis-vpa-dev")
    service = server = None
    try:
        client.admin.command("ping")
        repository = repository_type(client.quantaxis)
        if initialize:
            repository.initialize()
        service = ResearchService(inputs_type(client.quantaxis, contracts), repository, VPAParameters.load(),
                                  owner_host=socket.gethostname())
        app = Application(routes(service), debug=False, autoreload=False, compress_response=True)
        server = HTTPServer(app, max_body_size=2 * 1024 * 1024)
        server.listen(port, address=host)
        print(f"VPA research workbench: http://{host}:{port}/strategies/vpa", flush=True)
        print("environment=dev; market data read only; collector/scheduler/gateway disabled", flush=True)
        await asyncio.Event().wait()
    finally:
        if server is not None:
            server.stop()
        if service is not None:
            service.close()
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=validate_port, default=18092)
    parser.add_argument("--database-config", type=Path)
    parser.add_argument("--initialize", action="store_true", help="Explicitly create the four dev VPA research collections/indexes")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        asyncio.run(serve(args.host, args.port, args.database_config, args.initialize))
    except KeyboardInterrupt:
        print("VPA workbench stopped; research records retained.", flush=True)


if __name__ == "__main__":
    main()
