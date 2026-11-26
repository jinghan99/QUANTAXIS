"""Explicit industry-board -> cycle-sector mapping for the funnel strategy.

The live board snapshot stores both ``industry`` and ``concept`` boards.  A
stock's *flow* board is chosen by board-flow strength and may be a concept
("专精特新", "QFII重仓"), which must never grant a cycle-sector bonus.  Cycle
classification therefore uses only the CSRC/Sina *industry* board and maps it
to the 15 sector names in ``parameters_v1.json:rules.cycle_sectors``.

The table is intentionally explicit: adding a new industry name requires a
reviewed mapping instead of silently receiving a macro score.
"""
from __future__ import annotations

from typing import Iterable

CYCLE_SECTORS = (
    '有色金属', '钢铁', '化工', '建材', '机械设备', '汽车',
    '采掘', '银行', '非银金融', '房地产',
    '食品饮料', '医药生物', '公用事业', '农林牧渔', '交通运输',
)

# CSRC/Sina industry board name -> cycle sector.  Names are used verbatim from
# funnel_board_definitions.board_name; concept boards are deliberately absent.
INDUSTRY_TO_CYCLE: dict[str, str] = {
    # 有色金属 / 钢铁 / 化工 / 建材
    '有色金属冶炼和压': '有色金属',
    '有色金属矿采选业': '有色金属',
    '黑色金属冶炼和压': '钢铁',
    '黑色金属矿采选业': '钢铁',
    '化学原料和化学制': '化工',
    '化学纤维制造业': '化工',
    '橡胶和塑料制品业': '化工',
    '石油化工、塑胶塑': '化工',
    '石油加工、炼焦和': '化工',
    '非金属矿物制品业': '建材',
    # 机械设备 / 汽车
    '机械、设备、仪表': '机械设备',
    '通用设备制造业': '机械设备',
    '专用设备制造业': '机械设备',
    '仪器仪表制造业': '机械设备',
    '金属制品、机械和': '机械设备',
    '汽车制造业': '汽车',
    # 采掘
    '煤炭采选业': '采掘',
    '煤炭开采和洗选业': '采掘',
    '石油和天然气开采': '采掘',
    '开采辅助活动': '采掘',
    '采掘服务业': '采掘',
    '采掘业': '采掘',
    '非金属矿采选业': '采掘',
    # 银行 / 非银金融
    '银行业': '银行',
    '货币金融服务': '银行',
    '证券、期货业': '非银金融',
    '资本市场服务': '非银金融',
    '保险业': '非银金融',
    '金融信托业': '非银金融',
    '其他金融业': '非银金融',
    # 房地产
    '房地产开发与经营': '房地产',
    '房地产业': '房地产',
    '房地产中介服务业': '房地产',
    '房地产管理业': '房地产',
    # 食品饮料 / 医药生物
    '食品、饮料': '食品饮料',
    '酒、饮料和精制茶': '食品饮料',
    '食品制造业': '食品饮料',
    '农副食品加工业': '食品饮料',
    '医药制造业': '医药生物',
    '医药、生物制品': '医药生物',
    '卫生': '医药生物',
    '卫生、保健、护理': '医药生物',
    # 公用事业
    '电力、热力生产和': '公用事业',
    '电力、供水供气业': '公用事业',
    '燃气生产和供应业': '公用事业',
    '水的生产和供应业': '公用事业',
    '自来水生产供应业': '公用事业',
    '煤气生产和供应业': '公用事业',
    '公共设施管理业': '公用事业',
    '生态保护和环境治': '公用事业',
    '水利管理业': '公用事业',
    # 农林牧渔
    '农业': '农林牧渔',
    '林业': '农林牧渔',
    '畜牧业': '农林牧渔',
    '渔业': '农林牧渔',
    '农、林、牧、渔业': '农林牧渔',
    '农、林、牧、渔服': '农林牧渔',
    # 交通运输
    '道路运输业': '交通运输',
    '水上运输业': '交通运输',
    '航空运输业': '交通运输',
    '铁路运输业': '交通运输',
    '公路运输业': '交通运输',
    '管道运输业': '交通运输',
    '装卸搬运和运输代': '交通运输',
    '仓储业': '交通运输',
    '邮政业': '交通运输',
    '交通运输辅助业': '交通运输',
    '其他交通运输业': '交通运输',
    '交通运输、仓储业': '交通运输',
}

if set(INDUSTRY_TO_CYCLE.values()) - set(CYCLE_SECTORS):
    raise ValueError('sector taxonomy contains an unknown cycle sector')


def map_cycle_sector(industry_name: str | None) -> str | None:
    """Return the cycle sector for an industry board name, or None if unmapped."""
    if not industry_name:
        return None
    return INDUSTRY_TO_CYCLE.get(str(industry_name).strip())


def unmapped_industries(names: Iterable[str]) -> list[str]:
    """Diagnostics: industry names that still need a reviewed mapping."""
    return sorted({str(name) for name in names
                   if name and str(name) not in INDUSTRY_TO_CYCLE})
