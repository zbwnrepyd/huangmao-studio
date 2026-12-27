"""独立栏目与飞书之间的登记接口。只在明确操作时写入，不自动发布。"""
from datetime import datetime
import hashlib
import json
from pathlib import Path

from . import columns, desk, editor, intake, layout
from .store import uid


def _text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 95000:
        raise ValueError("缺少必要文本或文本过长")
    return value.strip()


def _fields(data, names):
    return {k: _text(data.get(k)) for k in names.split()}


def _save(db, table, key, fields):
    old = db.get(table, key)
    if old and any(old.get(k) != v for k, v in fields.items()):
        raise ValueError("已有同编号内容发生变化，请保留原稿并另开版本")
    if not old:
        db.put(table, key, **fields)
    return key


def pending(db):
    return [{k: t[k] for k in ("编号","题目","评测","情报编号","亮点","黄毛切入角度","理由") if k in t}
            for t in db.rows("选题库") if t.get("状态") == "待处理" and not t.get("_blank")
            and not editor.PRIVATE.search(" ".join(str(t.get(k,"")) for k in ("题目","理由","黄毛切入角度")))]


def apply(db, stage, data):
    if not isinstance(data, dict):
        raise ValueError("请提供一份 JSON 对象")
    name = _text(data.get("栏目"))
    entry = next((e for e in columns._catalog() if e.default and e.name == name), None)
    if not entry:
        raise ValueError("栏目未启用")
    def material(kind, **fields):
        values = {"栏目归属": name, "素材类型": kind, **fields}
        return _save(db, "选题素材", uid("M", values), values)

    def linked(field, kind):
        row = db.require("选题素材", _text(data.get(field)))
        if row.get("栏目归属") != name or row.get("素材类型") != kind:
            raise ValueError("栏目或素材类型不符")
        return row

    if stage == "single":
        common = {"栏目", "题目", "单一主线", "行文大纲", "判断", "主编定题"}
        if set(data) not in (common | {"选题编号"}, common | {"情报编号"}):
            raise ValueError("请提供单篇登记所需字段及一个选题编号或情报编号")
        from .work import ids
        direct = "情报编号" in data
        if direct:
            intel_id = _text(data["情报编号"])
            if intel_id != data["情报编号"] or any(c in intel_id for c in ",\n\r"):
                raise ValueError("请提供一个完整稳定的情报编号")
            item = db.require("情报库", intel_id)
            if (item.get("_blank") or not (item.get("采集方式") or item.get("信源编号"))
                    or item.get("筛选反馈") == "不相关"):
                raise ValueError("情报不可用，请先核对稳定编号、来源和筛选反馈")
            related = [row for row in db.rows("选题库") if intel_id in ids(row.get("情报编号") or "")]
            topic_id = uid("T", "single", intel_id)
            if any(row["编号"] != topic_id for row in related):
                raise ValueError("已有其他关联选题，请提供选题编号")
            t = db.get("选题库", topic_id)
            if t and (not related or t.get("情报编号") != intel_id):
                raise ValueError("固定选题编号已被占用，请人工核对")
        else:
            t = db.require("选题库", _text(data.get("选题编号")))
        # 不复述来源中的保密内容，关联失效时也不能推定安全。
        for source_id in ([intel_id] if direct else ids(t.get("情报编号") or "")):
            source = db.require("情报库", source_id)
            if editor.PRIVATE.search(" ".join(str(source.get(k, "")) for k in ("标题", "中文标题", "备注", "我的想法"))):
                raise ValueError("保密内容请在原记录中处理")
        values = _fields(data, "题目 单一主线 行文大纲")
        point = _text(data.get("判断"))
        if data.get("主编定题") is not True or "\n" in values["单一主线"]:
            raise ValueError("等待主编定题并锁定单一主线和结构")
        if ((t and t.get("_blank")) or (t and editor.PRIVATE.search(" ".join(str(t.get(k, "")) for k in ("题目", "理由", "黄毛切入角度"))))
                or editor.PRIVATE.search(" ".join([*values.values(), point]))):
            raise ValueError("选题或内容不可用于登记")
        fields = {"栏目归属": name, "素材类型": "判断", "选题编号": topic_id if direct else t["编号"],
                  "情报编号": intel_id if direct else t.get("情报编号", ""), "takeaways": point}
        key = uid("M", fields)
        target = {**values, "栏目": name, "素材编号": key, "状态": "选题会"}
        if direct and not t:
            _save(db, "选题素材", key, fields)
            db.put("选题库", topic_id, **target, 情报编号=intel_id,
                   评测=item.get("评测") or "待核实", 已核实=False, 创建时间=intake.now(),
                   下一步="等待确认平台和排期")
            return topic_id
        if t.get("状态") == "选题会" and all(t.get(k) == v for k, v in target.items()):
            _save(db, "选题素材", key, fields)
            return t["编号"]
        if (direct or t.get("状态") != "待处理" or t.get("当前稿件") or t.get("已核实") or t.get("云稿链接")
                or any(t.get(k) and t[k] != target[k] for k in ("栏目", "单一主线", "行文大纲", "素材编号"))):
            raise ValueError("请核对原选题状态，不覆盖已有决定")
        _save(db, "选题素材", key, fields)
        db.put("选题库", t["编号"], **target, 下一步="等待确认平台和排期")
        return t["编号"]
    if stage == "takeaways":
        groups = data.get("条目")
        if not isinstance(groups, dict) or not groups:
            raise ValueError("至少选择一条待处理记录")
        available = {t["编号"]: t for t in pending(db)}
        if name == "AI选型指导" and set(groups) != set(available):
            raise ValueError("AI选型指导须覆盖全部可用待处理记录")
        batch = []
        for key, points in groups.items():
            if key not in available or not isinstance(points, list):
                raise ValueError("请核对待处理记录")
            items = [_text(p) for p in points]
            if len(set(items)) < 2 or len(set(items)) != len(items):
                raise ValueError("每条至少两条不同的判断")
            batch.extend((available[key], p) for p in items)
        return [material("判断", 选题编号=t["编号"], 情报编号=t.get("情报编号",""), takeaways=p) for t,p in batch]
    if stage == "example":
        return material("爆文", **_fields(data, "原始链接 低粉爆文拆解 情绪钩子 爆点 行文范式"))
    if stage == "match":
        point = linked("判断编号", "判断")
        example = linked("爆文编号", "爆文") if data.get("爆文编号") or name == "AI选型指导" else None
        if not all(type(data.get(k)) is int and 1 <= data[k] <= 3 for k in "HKR"):
            raise ValueError("HKR 需逐项给出 1–3 分")
        return material("匹配", 素材编号=point["编号"] + ("," + example["编号"] if example else ""),
                        选题编号=point["选题编号"], 情报编号=point.get("情报编号",""), takeaways=point["takeaways"],
                        **(_fields(example, "原始链接 低粉爆文拆解 情绪钩子 爆点 行文范式") if example else {}),
                        **_fields(data, "匹配理由 理由"), **{k:data[k] for k in "HKR"})
    if stage == "meeting":
        match = linked("匹配编号", "匹配")
        t = db.require("选题库", match["选题编号"])
        values = _fields(data, "题目 单一主线 行文大纲")
        if "\n" in values["单一主线"]:
            raise ValueError("请确认单一主线")
        if data.get("主编定题") is not True:
            raise ValueError("等待主编定题并锁定主线和结构")
        values.update(栏目=name, 素材编号=match["编号"], 状态="选题会")
        if t.get("状态") == "选题会" and all(t.get(k) == v for k,v in values.items()):
            return t["编号"]
        if t.get("状态") != "待处理" or t.get("当前稿件"):
            raise ValueError("请核对原选题状态，不覆盖已有决定")
        db.put("选题库", t["编号"], **values, 下一步="等待确认平台和排期")
        return t["编号"]
    if stage == "schedule":
        t = db.require("选题库", _text(data.get("选题编号")))
        if t.get("栏目") != name or data.get("主编确认排期") is not True:
            raise ValueError("等待主编确认平台和排期")
        for field in ("载体平台", "排期"):
            if data.get(field) and t.get(field) and data[field] != t[field]:
                raise ValueError(f"{field}与已有人工填写不符，请先核对")
        platform = _text(data.get("载体平台") or t.get("载体平台"))
        date = _text(data.get("排期") or t.get("排期"))
        if platform not in entry.platforms:
            raise ValueError("请确认栏目载体")
        datetime.strptime(date, "%Y-%m-%d %H:%M")
        values = {"载体平台": platform, "平台": platform, "排期": date, "状态": "已选"}
        if t.get("状态") == "已选" and all(t.get(k) == v for k,v in values.items()):
            return t["编号"]
        if t.get("状态") != "选题会" or t.get("当前稿件"):
            raise ValueError("请核对原选题状态，不覆盖已有决定")
        _fields(t, "题目 单一主线 行文大纲 素材编号")
        db.put("选题库", t["编号"], **values, 下一步="按已定提纲写稿，再确认正文和插图")
        return t["编号"]
    if stage == "final":
        t = db.require("选题库", _text(data.get("选题编号")))
        if (t.get("栏目") != name or t.get("状态") not in ("已选","写作中") or not t.get("素材编号")
                or data.get("主编审定图文") is not True):
            raise ValueError("需先定题并由主编确认完整图文")
        _fields(t, "单一主线 行文大纲 排期")
        platform = t["载体平台"]
        rule = columns.load(db, name, platform, desk.account_for(platform, name))
        values = _fields(data, "标题 文案 正文 出处")
        paths = data.get("插图")
        if not isinstance(paths, list) or not paths:
            raise ValueError("缺少已审插图")
        images = [_image(p) for p in paths]
        positions = data.get("插图位置")
        attached = db.get("选题素材", t["素材编号"])
        single = bool(attached and attached.get("素材类型") == "判断"
                      and attached.get("栏目归属") == name and attached.get("选题编号") == t["编号"])
        if name == "AI选型指导":
            length = len("".join(values["正文"].split()))
            if (not isinstance(positions, list) or len(positions) != len(images)
                    or any(type(p) is not int for p in positions)):
                raise ValueError("请提供与插图对应的正文非空白字位置数组")
            if single:
                if any(p < 1 or p > length for p in positions) or any(a >= b for a, b in zip(positions, positions[1:])):
                    raise ValueError("插图位置须按正文顺序排列，且位于正文范围内")
            else:
                gaps = [positions[0]] + [b-a for a,b in zip(positions, positions[1:])]
                if any(g < 200 or g > 300 for g in gaps) or not 0 <= length - positions[-1] <= 300:
                    raise ValueError("插图间隔须为 200–300 字，尾段不得超过 300 字")
        elif positions is not None:
            if (not isinstance(positions, list) or len(positions) != len(images)
                    or any(type(p) is not int for p in positions)
                    or (single and (any(p < 1 or p > len("".join(values["正文"].split())) for p in positions)
                                    or any(a >= b for a, b in zip(positions, positions[1:]))))):
                raise ValueError("插图位置须与图片对应并按正文顺序排列")
        if positions is not None:
            values["插图位置"] = json.dumps(positions, ensure_ascii=False)
        key = uid("W", t["编号"], name, platform, values, [hashlib.sha256(b).hexdigest() for b in images])
        old = db.get("作品库", key)
        if old:
            if t.get("当前稿件") not in (None, "", key):
                raise ValueError("已有其他当前稿件，请先核对")
            if any(old.get(k) != v for k,v in values.items()) or len(old.get("插图", [])) != len(images):
                raise ValueError("同版本云稿已修改，请先核对")
            if not t.get("当前稿件"):
                db.put("选题库", t["编号"], 当前稿件=key, 状态="写作中", 下一步="核实后登记发布")
            return key
        if t.get("当前稿件") or t.get("已核实") or t.get("云稿链接"):
            raise ValueError("已有已审稿或云稿，请先从原稿另开选题")
        values.update(编号=key, 记录类型="稿件", 制作模式="栏目成稿", 栏目=name, 栏目版本=rule["版本"], 栏目指纹=uid("C",rule["规范"]),
                      选题编号=t["编号"], 平台=platform, 载体平台=platform, 状态="已定稿", 是否发布=False,
                      创建时间=intake.now())
        api = db.remote.api
        base = api._table_path(layout.NAMES["作品库"])
        if api._fields(base).get("插图",{}).get("type") != 17:
            raise ValueError("请核对插图附件字段")
        values["插图"] = [{"file_token":api.upload_illustration(b)} for b in images]
        # 一次写入正文和附件，避免上传中途失败留下半篇成稿。
        api._call("POST", base + "/records", {"fields":values})
        db.remote.cache.pop("作品库", None)
        db.data.pop("作品库", None)
        saved = db.require("作品库", key)
        if len(saved.get("插图",[])) != len(images) or saved.get("正文") != values["正文"] or saved.get("插图位置") != values.get("插图位置"):
            raise ValueError("成稿回读不符，请先核对原记录")
        db.put("选题库", t["编号"], 当前稿件=key, 状态="写作中", 下一步="核实后登记发布")
        return key
    raise ValueError("未知步骤")


def _image(path):
    from PIL import Image
    p = Path(_text(path)).resolve(strict=True)
    if not p.is_relative_to(Path("runtime").resolve()) or not p.is_file() or p.stat().st_size > 20*1024**2:
        raise ValueError("插图须在 runtime 内且每幅不超过 20 MB")
    with Image.open(p) as im:
        if im.format not in ("PNG","JPEG","WEBP"):
            raise ValueError("请使用 PNG、JPEG 或 WebP 插图")
        im.verify()
    return p.read_bytes()
