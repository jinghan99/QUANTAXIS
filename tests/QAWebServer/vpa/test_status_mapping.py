"""K 线接口状态映射：有数据但分析降级时不应返回 422。"""
import importlib.util
import pathlib
import sys
import unittest

MODULE_PATH = pathlib.Path(__file__).resolve().parents[3] / 'QUANTAXIS/QAWebServer/vpa/handlers.py'
spec = importlib.util.spec_from_file_location('vpa_handlers_under_test', MODULE_PATH)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class ChartStatusTests(unittest.TestCase):
    def test_ready_chart_is_200(self):
        self.assertEqual(module.chart_http_status({'status': 'ready', 'bars': [1]}), 200)

    def test_unavailable_with_bars_is_200(self):
        # 分析降级但 K 线可用：浏览器不应把它当成网络错误
        self.assertEqual(module.chart_http_status({
            'status': 'unavailable', 'bars': [{'date': '2026-12-10'}],
            'analysis': {'status': 'unavailable'}}), 200)

    def test_unavailable_without_bars_is_422(self):
        self.assertEqual(module.chart_http_status({'status': 'unavailable', 'bars': []}), 422)

    def test_non_dict_payload_defaults_to_200(self):
        self.assertEqual(module.chart_http_status(None), 200)


if __name__ == '__main__':
    unittest.main()
