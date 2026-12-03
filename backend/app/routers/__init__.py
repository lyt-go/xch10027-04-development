"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, analysis, stats

# 固定前缀的 analysis / stats 必须先注册，否则会被 resource 的
# /api/{module}/{entry_id} 动态路径抢先匹配（entry_id 解析失败返回 422）。
ROUTERS = [analysis, stats, resource]