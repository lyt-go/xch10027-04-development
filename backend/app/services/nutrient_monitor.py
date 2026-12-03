"""营养盐监测领域服务：链接水质监测，为赤潮预警提供营养盐富集化分析与复燃同窗口补测。"""
from __future__ import annotations

from datetime import datetime

from app.services.base import BaseModuleService
from app.services.cross_module import CrossModule
from app.store import store


class NutrientMonitorService(BaseModuleService):
    MODULE = "nutrient_monitor"
    ENTITY = "营养盐数据"
    OPERATION_TERM = "采集水样"
    ACTION_HOLD = None
    LIST_FIELDS = ["监测站点", "硝酸盐浓度", "磷酸盐浓度", "硅酸盐浓度", "氨氮浓度", "采样深度", "监测时间", "备注说明"]
    REQUIRED_FIELDS = ["监测站点", "硝酸盐浓度", "磷酸盐浓度"]
    STATUS_ORDER = ["待采集", "已采集", "已分析", "超标预警"]
    ACTION_RULES = {"采集水样": "已采集", "提交数据": "已分析", "标记预警": "超标预警", "同窗口补测": "已分析"}
    NEGATIVE_ACTIONS = []

    # ── 复燃同窗口补测 ────────────────────────────────────

    @staticmethod
    def _resurgent_alert_for(station: str) -> dict | None:
        """同海域内仍可处置的复燃警情（凭复燃回执接办）。"""
        candidates = [
            row for row in store.rows("red_tide_alert")
            if row.get("复燃回执")
            and row.get("status") != "已消散"
            and str(row.get("发生海域", "")) in station
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda row: int(row.get("id", 0)))

    def run_action(self, entry_id: int, action: str):
        if action != "同窗口补测":
            return super().run_action(entry_id, action)
        now = datetime.now().isoformat(timespec="seconds")
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            station = str(entry.get("监测站点") or "")
            alert = self._resurgent_alert_for(station)
            if alert is None:
                return None, "当前海域没有待核查的复燃警情，无需同窗口补测"
            alert_id = alert["id"]
            receipt = alert.get("复燃回执")
            entry["status"] = self.ACTION_RULES[action]
            entry["pending"] = False
            entry["abnormal"] = False
            entry["补测回执"] = receipt
            entry["补测警情"] = alert_id
            entry.setdefault("处置轨迹", []).append({
                "类型": "同窗口补测",
                "复燃回执": receipt,
                "警情编号": alert_id,
                "登记时间": now,
            })
        # 回写赤潮警情：补测完成留痕，警情保持可继续处置
        with store.edit("red_tide_alert"):
            alert = store.find("red_tide_alert", alert_id)
            if alert is not None:
                alert.setdefault("处置轨迹", []).append({
                    "类型": "同窗口补测完成",
                    "补测记录": entry_id,
                    "原始浓度": alert.get("藻密度"),
                    "采样时刻": alert.get("发现日期"),
                    "登记时间": now,
                })
                alert["pending"] = True
        return entry, f"{self.ENTITY}已同窗口补测，赤潮警情 #{alert_id} 仍可继续处置"

    # ── 查询与面板 ────────────────────────────────────────

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(filters=filters, keyword=keyword, status=status, page=page, size=size)
        for item in items:
            station_name = item.get("监测站点", "")
            quality = CrossModule.water_quality_by_station(store, station_name)
            area = station_name
            redtide = CrossModule.red_tide_alerts_by_sea(store, area)
            item["_link_quality"] = len(quality)
            item["_link_redtide"] = len(redtide)
            item["_eutrophication_risk"] = "高" if item.get("status") == "超标预警" else "中"
            if item.get("补测回执"):
                item["_link_补测回执"] = item["补测回执"]
                item["_link_补测警情"] = f"警情#{item.get('补测警情')}"
        return items, total

    def cross_module_snapshot(self) -> dict:
        return {
            "nutrient_warning": len([r for r in store.rows(self.MODULE) if r.get("status") == "超标预警"]),
            "total_nutrients": len(store.rows(self.MODULE)),
        }
