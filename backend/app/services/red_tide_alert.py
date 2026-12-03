"""赤潮预警领域服务：整合水质和营养盐数据，提供赤潮风险等级评估与复燃续办。"""
from __future__ import annotations

from datetime import datetime

from app.services.base import BaseModuleService
from app.services.cross_module import CrossModule
from app.store import store


class RedTideAlertService(BaseModuleService):
    MODULE = "red_tide_alert"
    ENTITY = "赤潮记录"
    OPERATION_TERM = "上报赤潮"
    ACTION_HOLD = None
    LIST_FIELDS = ["发生海域", "优势藻种", "藻密度", "影响面积", "持续天数", "记录人", "发现日期", "备注说明"]
    REQUIRED_FIELDS = ["发生海域", "优势藻种", "藻密度"]
    STATUS_ORDER = ["已发现", "已上报", "持续中", "已消散"]
    ACTION_RULES = {"上报赤潮": "已上报", "更新状态": "持续中", "确认消散": "已消散"}
    NEGATIVE_ACTIONS = []

    # ── 复燃办理 ──────────────────────────────────────────

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def _same_alerts(self, area: str, algae: str) -> list[dict]:
        return [
            row for row in store.rows(self.MODULE)
            if str(row.get("发生海域", "")).strip() == area
            and str(row.get("优势藻种", "")).strip() == algae
        ]

    def _create_entry(self, values):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, [f"缺少必填字段：{'、'.join(missing)}"]
        area = str(values.get("发生海域") or "").strip()
        algae = str(values.get("优势藻种") or "").strip()
        siblings = self._same_alerts(area, algae)
        actionable = [row for row in siblings if row.get("status") != self.STATUS_ORDER[-1]]
        if actionable:
            keep = actionable[0]
            return None, [
                f"同海域同藻种仅允许一份仍可处置的警情：#{keep['id']}（{keep.get('status')}），"
                f"复测浓度更正请续办该警情"
            ]
        entry, problems = super()._create_entry(values)
        if entry is None:
            return None, problems
        dissipated = [row for row in siblings if row.get("status") == self.STATUS_ORDER[-1]]
        if dissipated:
            source = max(dissipated, key=lambda row: int(row.get("id", 0)))
            receipt = f"FH-{int(source['id']):04d}-{int(entry['id']):04d}"
            retest = {
                "类型": "复测导入",
                "原始浓度": entry.get("藻密度"),
                "采样时刻": entry.get("发现日期"),
                "登记时间": self._now(),
                "复燃回执": receipt,
                "复燃警情": entry["id"],
            }
            # 新警情继承原警情的处置轨迹（含本次确认消散），交班人员可接着核查
            trail = list(source.get("处置轨迹", []))
            trail.append({**retest, "来源警情": source["id"]})
            entry["复燃回执"] = receipt
            entry["复燃来源"] = source["id"]
            entry["处置轨迹"] = trail
            # 原消散警情同样留下复测痕迹，双向可查
            source.setdefault("处置轨迹", []).append(retest)
        return entry, []

    def create_message(self, entry) -> str:
        receipt = entry.get("复燃回执")
        if receipt:
            return (
                f"{self.ENTITY}已登记，复燃回执 {receipt}，"
                f"接续已消散警情 #{entry.get('复燃来源')}，交班人员可凭回执继续核查"
            )
        return super().create_message(entry)

    def _on_status_change(self, entry_id: int, action: str, target: str) -> None:
        if action == "确认消散":
            entry = store.find(self.MODULE, entry_id)
            if entry is not None:
                entry.setdefault("处置轨迹", []).append({
                    "类型": "确认消散",
                    "原始浓度": entry.get("藻密度"),
                    "采样时刻": entry.get("发现日期"),
                    "登记时间": self._now(),
                })

    # ── 查询与面板 ────────────────────────────────────────

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(filters=filters, keyword=keyword, status=status, page=page, size=size)
        for item in items:
            area = item.get("发生海域", "")
            quality = [r for r in store.rows("water_quality") if area in r.get("监测站点", "")]
            nutrient = [r for r in store.rows("nutrient_monitor") if area in r.get("监测站点", "")]
            item["_link_quality"] = len(quality)
            item["_link_nutrient"] = len(nutrient)
            item["_risk_score"] = min(100, len(quality) * 10 + len(nutrient) * 15)
            if item.get("复燃回执"):
                item["_link_复燃回执"] = item["复燃回执"]
                item["_link_复燃来源"] = f"警情#{item.get('复燃来源')}"
            if item.get("处置轨迹"):
                item["_link_处置轨迹"] = f"{len(item['处置轨迹'])}条"
        return items, total

    def cross_module_snapshot(self) -> dict:
        return CrossModule.red_tide_panel(store)
