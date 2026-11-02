"""Run the dev research funnel on its own port, without a collector or scheduler.

Starting this explicit entry point initializes the two research-run indexes.
The configured shared market collections are read only.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from run._bootstrap import configure_console, load_database_uri, validate_port


async def serve(host: str, port: int, database_config: Path | None) -> None:
    from run._funnel_packages import component, load_funnel_packages
    packages = load_funnel_packages()
    from pymongo import MongoClient
    from tornado.httpserver import HTTPServer
    from tornado.web import Application
    FunnelParameters = packages['QAStrategy'].FunnelParameters
    task_module = component(packages, 'QAStrategy', 'tasks')
    ScanRepository = component(packages, 'QASU', 'repository').ScanRepository
    ModelArtifactSource = component(packages, 'QAFetch', 'model').ModelArtifactSource
    MongoFunnelInputs = component(packages, 'QAFetch', 'inputs').MongoFunnelInputs
    normalize = component(packages, 'QAData', 'normalize').canonical_qfq_window
    indicators = component(packages, 'QAIndicator', 'indicators')
    funnel_routes = component(packages, 'QAWebServer', 'handlers').funnel_routes

    client = MongoClient(load_database_uri(database_config), serverSelectionTimeoutMS=5000,
                         connectTimeoutMS=5000, socketTimeoutMS=16000,
                         appname='quantaxis-funnel-dev')
    manager = None
    server = None
    try:
        client.admin.command('ping')
        repository = ScanRepository(client.quantaxis)
        repository.initialize()
        inputs = MongoFunnelInputs(client.quantaxis, model_source=ModelArtifactSource(), normalizer=normalize)
        scanner = packages['QAStrategy'].FunnelScanner(FunnelParameters.load(), indicators=indicators)
        manager = task_module.FunnelTaskManager(repository, inputs, scanner.parameters, scanner=scanner)
        page = ROOT / 'QUANTAXIS/QAWebServer/funnel/web/index.html'
        app = Application(funnel_routes(manager, page), debug=False, autoreload=False,
                          compress_response=True, max_body_size=32768)
        server = HTTPServer(app, max_body_size=32768)
        server.listen(port, address=host)
        print(f'Funnel research UI: http://{host}:{port}/strategies/funnel', flush=True)
        print('Environment=dev; mode=research; market data read only; collector/scheduler disabled.', flush=True)
        await asyncio.Event().wait()
    finally:
        if server is not None:
            server.stop()
        if manager is not None:
            manager.close()
        client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', choices=('127.0.0.1',), default='127.0.0.1')
    parser.add_argument('--port', type=validate_port, default=18091)
    parser.add_argument('--database-config', type=Path)
    args = parser.parse_args()
    configure_console()
    try:
        asyncio.run(serve(args.host, args.port, args.database_config))
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
