"""ChanVPA 策略 HTTP 适配器：挂载到主后端 18089，不新增端口。

初始化只读取参数与 JSON 快照，不创建集合、不写索引；行情与日历只读。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging

from QUANTAXIS.QAFetch.chanvpa.inputs import ChanVpaInputSource
from QUANTAXIS.QAIndicator.chanvpa.params import ChanVpaParams
from QUANTAXIS.QAStrategy.chanvpa.rank import ChanVpaRanker
from QUANTAXIS.QAStrategy.vpa.parameters import VPAParameters
from QUANTAXIS.QAWebServer.chanvpa.handlers import chanvpa_routes

LOGGER = logging.getLogger(__name__)


def mount(database, **_options):
    params = ChanVpaParams.load()
    vpa_parameters = VPAParameters.load()
    source = ChanVpaInputSource(database)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qa-chanvpa")
    ranker = ChanVpaRanker(database, source, params, vpa_parameters)
    LOGGER.info("ChanVPA strategy mounted into the main backend")

    def close() -> None:
        executor.shutdown(wait=False, cancel_futures=True)

    return {
        "routes": chanvpa_routes(database, source, params, vpa_parameters, executor,
                                 ranker=ranker),
        "close": close,
        "params": params,
        "source": source,
    }
