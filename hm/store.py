"""飞书为线上唯一数据源。离线 JSON 与线上数据完全分离。"""

import hashlib
import json
import os
from pathlib import Path


def columns(names):
    kinds = {"#": 2, "?": 7, "@": 17}
    return {"编号": 1, **{x.lstrip("#?@"): kinds.get(x[0], 1) for x in names.split()}}


QUESTIONS = "测什么 谁测的 和谁比 现实里等于什么 可信吗".split()
SCHEMA = {
    k: columns(v)
    for k, v in {
        "信源库": "名称 类别 地址 评测 ?启用 #间隔小时 最近成功 最近检查 运行结果 上次目录 信源角色 独立性 #连续无更新 #连续失败 信源分类 主要价值 信源简介",
        "人工收件箱": "原始链接 备注 @附件 评测 状态 情报编号",
        "跑分档案": "信源编号 外部编号 评测 版本 模型 公司 测试方 条件 指标 #得分 单位 日期 原始链接 备注 #排名 采集时间 上次编号 @截图 实际意义 不可推导边界 方法局限",
        "情报库": "标题 原始链接 发布时间 采集时间 摘要 类型 评测 备注 信源编号 采集方式 收件编号 跑分编号 状态 信源角色 独立性 事件编号 关联事件 证据角色 筛选反馈 中文摘要 推荐理由 事实摘录 摘要状态 中文标题 手机速读 ?晚上聊 我的想法 ?阅读中 已聊指纹 情报分类 研究对象 内容性质 同题来源 引用链接 ?笔记待聊 学习内容 评测类型 ?经典案例",
        "选题库": "题目 评测 情报编号 栏目 #H #K #R #总分 理由 状态 ?已核实 创建时间 黄毛切入角度 关联母稿 制作模式 当前稿件 云稿链接 ?常青 ?可发存稿 下一步 平台 核心观点 入选素材 行文大纲 栏目版本 栏目指纹 建议栏目 亮点 视觉抓手 推荐平台 载体平台 排期 单一主线 素材编号",
        "选题素材": "takeaways 栏目归属 低粉爆文拆解 情报编号 情绪钩子 爆点 行文范式 匹配理由 #H #K #R 理由 原始链接 素材编号 选题编号 素材类型",
        "作品库": "选题编号 平台 标题 备选标题 测什么 谁测的 和谁比 现实里等于什么 可信吗 正文 出处 ?常青 ?商单合作 ?标注已检查 状态 审核指纹 事实依据 文档链接 创建时间 栏目 栏目版本 栏目指纹 制作模式 关联母稿 文案 @插图 插图位置 ?是否发布 载体平台",
        "账号库": "名称 平台 定位 负责人 ?启用",
        "发布记录": "作品编号 选题编号 稿件标题 账号 平台 计划时间 实际时间 链接 状态 审核指纹 ?24小时缺测 ?7天缺测",
        "运营快照": "发布编号 观察期 #阅读 #点赞 #收藏 #涨粉 #分享 #评论 备注",
        "复盘": "日期 观察期 报告 下周调整",
        "商业月报": "月份 公司 产品 评测 #排名 用量份额 价格 最新融资 状态 跑分编号 事件编号 来源",
        "素材库": "名称 类型 作品编号 原始链接 授权说明 @附件",
        "知识库": "标题 分类 内容 链接 关联编号 ?启用 版本 品牌 载体平台 写作技能 成稿视图",
        "客户达人库": "名称 类型 领域 接单偏好 账号 报价 跟进状态 备注",
        "商单": "客户 客户编号 类型 作品编号 状态 #报价 #成本 #实收 回款日期 截止日期 合同链接",
        "任务": "任务 负责人 关联编号 截止时间 状态 交付物",
        "工作台": "日期 今日安排 预算账本",
    }.items()
}


def uid(prefix, *args):
    body = json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
    return prefix + "-" + hashlib.sha256(body.encode()).hexdigest()[:20]


class Store:
    def __init__(self, path=None, remote=None):
        self.path = Path(path) if path else None
        self.remote = remote
        self.data = {}
        if self.path and self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        self.changes = {}
        self.written = 0
        self.max_writes = None

    def rows(self, name):
        if name not in SCHEMA:
            raise ValueError("未知表 " + name)
        if name not in self.data:
            raw = self.remote.read(name) if self.remote else []
            self.data[name] = {}
            for r in raw:
                key = r.get("编号") or uid("R", name, r["_rid"])
                if key in self.data[name]:
                    raise ValueError(name + " 有重复编号 " + key)
                # 手工记录按飞书 record_id 生成稳定编号，读操作不回写。
                self.data[name][key] = {**r, "编号": key}
                if not r.get("编号"):
                    self.data[name][key]["_blank"] = True
        return list(self.data[name].values())

    def get(self, name, key):
        if name not in self.data:
            self.rows(name)
        return self.data[name].get(key)

    def require(self, name, key):
        r = self.get(name, key)
        if not r:
            raise ValueError(f"{name} 找不到 {key}")
        return r

    def put(self, name, key, **fields):
        old = self.get(name, key) or {}
        new = {}
        for k, v in fields.items():
            kind = SCHEMA[name].get(k)
            if kind not in (1, 2, 7) or k == "编号":
                raise ValueError(f"{name} 不支持写入 {k}")
            if v is None:
                continue
            if kind == 1:
                v = str(v)
                if len(v) > 95000:
                    raise ValueError(f"{name} {k} 过长")
            if kind == 7 and type(v) != bool:
                raise ValueError(k + " 需要 true 或 false")
            if kind == 2 and type(v) not in (float, int):
                raise ValueError(k + " 需要数字")
            if v != old.get(k):
                new[k] = v
        if new or not old or old.get("_blank"):
            payload = self.changes.setdefault(name, {}).setdefault(key, {"编号": key})
            if old.get("_rid"):
                payload["_rid"] = old["_rid"]
            payload.update(new)
            self.data[name][key] = {**old, **payload}
            self.data[name][key].pop("_blank", None)
        return key

    def save(self):
        if self.remote:
            pending = sum(map(len, self.changes.values()))
            if self.max_writes is not None and self.written + pending > self.max_writes:
                raise RuntimeError("超过本次飞书写入上限，本批未写入，请检查信源")
            self.written += pending
            # 保存成功时间放最后，部分失败后可重新采集并按业务编号去重。
            order = [
                "跑分档案",
                "情报库",
                "人工收件箱",
                "选题素材",
                "选题库",
                "作品库",
                "发布记录",
                "运营快照",
            ]
            for name in dict.fromkeys(
                order + [x for x in self.changes if x != "信源库"] + ["信源库"]
            ):
                if self.changes.get(name):
                    self.remote.write(name, list(self.changes[name].values()))
            for name in self.changes:
                self.data.pop(name, None)
        elif self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2, allow_nan=False),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)
        self.changes.clear()
