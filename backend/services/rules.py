# -*- coding: utf-8 -*-
"""缫丝茧检台 · 行业规则册（功能题切口预留）。"""
from __future__ import annotations
from typing import Any

CHAIN = '鲜茧点收 → 煮茧锅次 → 索绪台 → 纤度检定 → 切断落绪 → 捻接台 → 小籰成绞 → 公检标签'
FORBID = '轧染/色牢度/渥堆/F0/扣留匣/切向'
PRODUCT = 'cc-silkreel-lab'

TEST_STATUSES = {"草稿", "试焙", "试煮", "试凝", "试拆", "试配"}


def _entry(step: int, slug: str, title: str, table: str, default_status: str,
           row: dict[str, Any] | None) -> dict[str, Any]:
    row = row or {}
    status = str(row.get("status") or default_status)
    return {
        "step": step,
        "slug": slug,
        "title": title,
        "table": table,
        "status": status,
        "default_status": default_status,
        "hint": f"{title}当前态={status}；主链={CHAIN}",
    }


def _blockers(entry: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if entry["status"] in TEST_STATUSES:
        out.append(f"{entry['title']}仍为试/草稿档，下游正式写口应拒")
    if entry["status"] == "失败":
        out.append(f"{entry['title']}失败档禁止签发类写口")
    return out


def rule_cocoons_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """鲜茧点收入口规则：状态与邻工序对照。"""
    return _entry(1, 'cocoons', '鲜茧点收', 'cocoon_intake', '草稿', row)


def rule_cocoons_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """鲜茧点收阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_cocoons_entry(row))


def rule_cooks_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """煮茧锅次入口规则：状态与邻工序对照。"""
    return _entry(2, 'cooks', '煮茧锅次', 'cook_batch', '试煮', row)


def rule_cooks_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """煮茧锅次阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_cooks_entry(row))


def rule_brushings_entry(row: dict[str, Any] | None = None) -> list[str]:
    """索绪台入口规则：状态与邻工序对照。"""
    return _entry(3, 'brushings', '索绪台', 'brushing_desk', '待索', row)


def rule_brushings_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """索绪台阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_brushings_entry(row))


def rule_deniers_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """纤度检定入口规则：状态与邻工序对照。"""
    return _entry(4, 'deniers', '纤度检定', 'denier_test', '未检', row)


def rule_deniers_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """纤度检定阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_deniers_entry(row))


def rule_drops_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """切断落绪入口规则：状态与邻工序对照。"""
    return _entry(5, 'drops', '切断落绪', 'drop_end', '未清', row)


def rule_drops_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """切断落绪阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_drops_entry(row))


def rule_splices_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """捻接台入口规则：状态与邻工序对照。"""
    return _entry(6, 'splices', '捻接台', 'splice_desk', '待捻', row)


def rule_splices_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """捻接台阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_splices_entry(row))


def rule_reels_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """小籰成绞入口规则：状态与邻工序对照。"""
    return _entry(7, 'reels', '小籰成绞', 'small_reel', '待成', row)


def rule_reels_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """小籰成绞阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_reels_entry(row))


def rule_tags_entry(row: dict[str, Any] | None = None) -> dict[str, Any]:
    """公检标签入口规则：状态与邻工序对照。"""
    return _entry(8, 'tags', '公检标签', 'qc_tag', '草稿', row)


def rule_tags_blockers(row: dict[str, Any] | None = None) -> list[str]:
    """公检标签阻断文案（基线占位，出题时钉死真门闩）。"""
    return _blockers(rule_tags_entry(row))


def all_rule_entries() -> list[dict[str, Any]]:
    return [
        rule_cocoons_entry(),
        rule_cooks_entry(),
        rule_brushings_entry(),
        rule_deniers_entry(),
        rule_drops_entry(),
        rule_splices_entry(),
        rule_reels_entry(),
        rule_tags_entry(),
    ]


def rules_bundle() -> dict[str, Any]:
    return {
        "product": PRODUCT,
        "chain": CHAIN,
        "forbid": FORBID,
        "entries": all_rule_entries(),
    }
