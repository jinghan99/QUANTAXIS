"""Explicit industry -> cycle taxonomy tests; no market data or I/O."""
import unittest

from run._funnel_packages import component, load_funnel_packages

TAXONOMY = component(load_funnel_packages(('QAStrategy',)), 'QAStrategy', 'sector_taxonomy')


class SectorTaxonomyTests(unittest.TestCase):
    def test_every_mapping_target_is_a_declared_cycle_sector(self):
        self.assertTrue(set(TAXONOMY.INDUSTRY_TO_CYCLE.values()) <= set(TAXONOMY.CYCLE_SECTORS))

    def test_representative_industries_map_to_expected_cycles(self):
        cases = {
            '有色金属冶炼和压': '有色金属',
            '黑色金属冶炼和压': '钢铁',
            '化学原料和化学制': '化工',
            '非金属矿物制品业': '建材',
            '机械、设备、仪表': '机械设备',
            '汽车制造业': '汽车',
            '煤炭开采和洗选业': '采掘',
            '银行业': '银行',
            '证券、期货业': '非银金融',
            '房地产开发与经营': '房地产',
            '食品、饮料': '食品饮料',
            '医药制造业': '医药生物',
            '电力、热力生产和': '公用事业',
            '农业': '农林牧渔',
            '道路运输业': '交通运输',
        }
        for industry, expected in cases.items():
            with self.subTest(industry=industry):
                self.assertEqual(TAXONOMY.map_cycle_sector(industry), expected)

    def test_concept_boards_never_grant_a_cycle_sector(self):
        for name in ('专精特新', 'QFII重仓', '半导体概念', '新能源车链', '乡村振兴', None, ''):
            with self.subTest(name=name):
                self.assertIsNone(TAXONOMY.map_cycle_sector(name))

    def test_unmapped_diagnostics_reports_unknown_names(self):
        self.assertEqual(TAXONOMY.unmapped_industries(['银行业', '未知行业']), ['未知行业'])


if __name__ == '__main__':
    unittest.main()
