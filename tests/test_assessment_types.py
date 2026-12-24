from hm import screen, intel
from hm.store import SCHEMA, Store
import json
from pathlib import Path


def sources():
    return json.loads((Path(__file__).resolve().parents[1] / "sources.json").read_text())


def test_catalog_has_class_and_purpose():
    allowed = {'专业评测机构', '赛事与挑战平台', '厂商与研究机构', '独立个人', '社区与发现平台'}
    for source in sources():
        assert source['source_class'] in allowed
        assert source['purpose'].strip()


def test_assessment_types_and_ambiguous_material():
    cases = {'SWE-bench Verified results': '标准化评测',
             '国际数学奥赛成绩': '人类竞赛', 'AI challenge results': 'AI 专项挑战赛',
             '模型能力边界测试': '能力边界测试', '开放式实验': '游戏与开放实验',
             '真实工作任务': '真实工作与人机协作', 'MLPerf results': '工程与物理性能',
             '评测方法与争议': '评测方法与争议'}
    for title, expected in cases.items():
        assert screen.assessment_type({'标题': title}) == expected
    assert not screen.assessment_type({'标题': 'AI 发布新模型'})
    assert not screen.assessment_type({'标题': 'SWE-bench 的评测方法'})
    assert screen.assessment_type({'标题': 'MLPerf', '评测类型': '人工修改'}) == '人工修改'
    assert intel.labels({'标题': 'AI challenge results'}, {})['评测类型'] == 'AI 专项挑战赛'


def test_case_marker_is_independent():
    db = Store()
    db.put('情报库', 'item', 经典案例=True)
    row = db.require('情报库', 'item')
    assert row['经典案例'] is True and not row.get('晚上聊') and not row.get('笔记待聊')
    db.put('情报库', 'item', 标题='更新')
    assert db.require('情报库', 'item')['经典案例'] is True
    assert SCHEMA['情报库']['经典案例'] == 7


def test_specific_scenarios_and_generic_fallback():
    for title, label in [('Testing IMO 2026', '人类竞赛'), ('AIMO Prize', 'AI 专项挑战赛'),
                         ('Corner test', '能力边界测试'), ('Vending-Bench 3', '游戏与开放实验'),
                         ('机器人半程马拉松', '工程与物理性能'), ('GDPval', '真实工作与人机协作')]:
        assert screen.assessment_type({'标题': title, '评测': '评测方法'}) == label
    assert not screen.assessment_type({'标题': 'New evaluation', '评测': '评测方法'})


def test_case_search_is_read_only_and_separate_from_active_queue(monkeypatch):
    from hm import reading, research, review
    from datetime import datetime, timedelta
    monkeypatch.setattr(research, 'listing', lambda: [{'情报编号': 'I-a', '研究编号': 'R-b'}])
    db = Store()
    day = datetime(2026, 12, 1, tzinfo=review.BEIJING)
    db.put('情报库', 'I-a', 标题='Drawing circles', 经典案例=True, 备注='不输出的备注',
           采集时间=day.isoformat(), 信源编号='abc', 原始链接='https://example.org/test?q=id')
    db.put('情报库', 'I-b', 标题='保密 circles', 经典案例=True)
    db.put('情报库', 'I-c', 标题='Other circles', 晚上聊=True)
    db.save()
    rows = reading.saved_cases(db, 'CIRCLES')
    assert len(rows) == 1 and rows[0]['研究编号'] == ['R-b']
    assert rows[0]['原始链接'] == 'https://example.org/test'
    assert '不输出的备注' not in str(rows) and not db.changes
    assert not reading.flagged(db.require('情报库', 'I-a'))
    report = '\n'.join(review._source_value({'情报库': db.rows('情报库')}, day, day + timedelta(days=1)))
    assert '1 条已标为经典案例' in report and 'circles' not in report
