"""三评分验证工具：秩相关、分位收益与消融汇总（纯函数）。"""
from __future__ import annotations

from typing import Any, Sequence

__all__ = ["quintile_means", "spearman", "summarize"]

_SCORE_KEYS = ("composite", "chan", "supply", "demand", "trend")


def _rank(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    position = 0
    while position < len(order):
        end = position
        while end + 1 < len(order) and values[order[end + 1]] == values[order[position]]:
            end += 1
        average = (position + end) / 2 + 1
        for index in range(position, end + 1):
            ranks[order[index]] = average
        position = end + 1
    return ranks


def spearman(pairs: Sequence[tuple[float, float]]) -> float | None:
    usable = [(float(x), float(y)) for x, y in pairs if x is not None and y is not None]
    if len(usable) < 3:
        return None
    xs = _rank([item[0] for item in usable])
    ys = _rank([item[1] for item in usable])
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    denominator = (sum((x - mean_x) ** 2 for x in xs)
                   * sum((y - mean_y) ** 2 for y in ys)) ** 0.5
    return round(numerator / denominator, 6) if denominator > 0 else None


def quintile_means(
    records: Sequence[dict[str, Any]], *, score_key: str = "composite",
    return_key: str = "return", bins: int = 5,
) -> list[dict[str, Any]]:
    usable = [item for item in records
              if item.get(score_key) is not None and item.get(return_key) is not None]
    if len(usable) < bins:
        return []
    ordered = sorted(usable, key=lambda item: item[score_key])
    size = len(ordered) / bins
    result = []
    for index in range(bins):
        start = int(round(index * size))
        end = int(round((index + 1) * size))
        chunk = ordered[start:end]
        if not chunk:
            continue
        returns = [float(item[return_key]) for item in chunk]
        result.append({
            "quintile": index + 1,
            "sample": len(chunk),
            "mean_return": round(sum(returns) / len(returns), 6),
            "up_rate": round(sum(1 for value in returns if value > 0) / len(returns), 6),
        })
    return result


def summarize(records: Sequence[dict[str, Any]], *, return_key: str = "return") -> dict[str, Any]:
    usable = [item for item in records if item.get(return_key) is not None]
    ic = {
        key: spearman([(item.get(key), item.get(return_key)) for item in usable])
        for key in _SCORE_KEYS
    }
    return {
        "sample_size": len(usable),
        "ic": ic,
        "quintiles": quintile_means(usable, return_key=return_key),
        "validation_status": "in_sample_descriptive_not_out_of_sample",
        "notes": [
            "秩相关与分位为样本内描述，未做样本外验证。",
            "样本 < 3 或分位不足时不输出数值，不补 0。",
        ],
    }
