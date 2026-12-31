"""读报巡检。仅汇报已登记的信源名和统计数字。"""
from datetime import timedelta

from . import intake, reading


def gap_due(api, *, now=None):
    """补查任务只看启用新闻源的最近成功时间，不把空跑或某条更新失败计作整轮失败。"""
    from .layout import NAMES
    now = now or reading._time(intake.now())
    feeds = {s["id"] for s in intake.config() if not intake.board_only(s)}
    latest = max((t for row in api.read(NAMES["信源库"])
                  if row.get("启用") is True and row.get("编号") in feeds
                  and (t := reading._time(row.get("最近成功"))) and t <= now), default=None)
    return latest is None or now - latest >= timedelta(hours=4)
