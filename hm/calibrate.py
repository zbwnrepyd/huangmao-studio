"""Evaluate the first five editorial pitches against local annotations."""

import argparse
import json
from pathlib import Path

from hm.editor import propose


def _labels(day, key, index):
    values = day.get(key, [])
    if not isinstance(values, list) or any(
        not isinstance(value, str) or not value.strip() for value in values
    ):
        raise ValueError(f"第 {index} 天的 {key} 必须是非空编号字符串的列表")
    return {value.strip() for value in values}


def _ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def evaluate(days):
    """Aggregate counts across days, leaving undefined rates as None."""
    if not isinstance(days, list):
        raise ValueError("回测样本必须是按天排列的列表")

    selected = effective = judged = missed = positive = duplicates = 0
    for index, day in enumerate(days, 1):
        if not isinstance(day, dict) or not isinstance(day.get("items"), list):
            raise ValueError(f"第 {index} 天必须包含 items 列表")
        items = day["items"]
        if any(not isinstance(item, dict) for item in items):
            raise ValueError(f"第 {index} 天的 items 必须由情报行组成")
        relevant = _labels(day, "relevant", index)
        irrelevant = _labels(day, "irrelevant", index)
        if relevant & irrelevant:
            raise ValueError(f"第 {index} 天有情报同时标为正例和负例")
        identifiers = {str(item.get("编号") or "").strip() for item in items}
        if (relevant | irrelevant) - identifiers:
            raise ValueError(f"第 {index} 天的标注包含 items 中不存在的编号")

        seen_ids = set()
        previous = []
        event_by_id = {
            str(item.get("编号") or "").strip(): str(item.get("事件编号") or "").strip()
            for item in items
        }
        for pitch in propose(items)[:5]:
            selected += 1
            refs = {ref.strip() for ref in pitch["情报编号"].split(",")} - {""}
            title = "".join(pitch["题目"].split()).casefold()
            event = str(pitch.get("事件编号") or "").strip()
            events = (
                {event}
                if event
                else {event_by_id.get(ref) for ref in refs} - {"", None}
            )
            if any(
                bool(events & earlier_events)
                if events and earlier_events
                else bool(refs & earlier_refs or (title and title == earlier_title))
                for earlier_events, earlier_refs, earlier_title in previous
            ):
                duplicates += 1
            previous.append((events, refs, title))
            seen_ids.update(refs)
            if refs & relevant:
                effective += 1
                judged += 1
            elif refs and refs <= irrelevant:
                judged += 1

        positive += len(relevant)
        missed += len(relevant - seen_ids)

    return {
        "样本天数": len(days),
        "提案数": selected,
        "可判定提案数": judged,
        "有效提案数": effective,
        "正例数": positive,
        "漏选正例数": missed,
        "重复提案数": duplicates,
        "前五有效率": _ratio(effective, judged),
        "漏选率": _ratio(missed, positive),
        "重复率": _ratio(duplicates, selected),
        "覆盖率": _ratio(judged, selected),
    }


def main():
    parser = argparse.ArgumentParser(
        description="用离线人工标注回测每日前五项提案",
        epilog="覆盖率为可判定提案占比，分母为零时输出 null。",
    )
    parser.add_argument("sample", type=Path, help="按天排列的 JSON 样本文件")
    args = parser.parse_args()
    try:
        result = evaluate(json.loads(args.sample.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
