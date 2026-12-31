"""榜单介绍与机构资料。机构统一维护，榜单口径以目录中的当前采集范围为准。"""

import json
from datetime import date
from functools import lru_cache
from pathlib import Path

from . import directory
from .board_sources import MICAR_PAPER

# 每条记录为机构简介及官方资料；链接供维护者核查，不混入读者文案。
PUBLISHERS = {
    '清华大学、小米': ('清华大学与小米的研究团队共同发布了 MICAR-bench。', 'https://arxiv.org/abs/2612.48363'),
    '香港中文大学 MMLab、Alibaba Token Foundry 等': ('CADFlow 由香港中文大学 MMLab、Alibaba Token Foundry、浙江大学等单位的研究者联合发布。', 'https://arxiv.org/abs/2612.41332'),
    'AAC-Bench': ('越南胡志明市国家大学下属胡志明市理工大学的研究团队发起 AAC-Bench。', 'https://hieugiaosu.github.io/AAC-Bench/'),
    'Scale AI': ('Scale AI 旗下 Scale Labs 发布人工智能能力、安全与智能体评测榜。', 'https://labs.scale.com/leaderboard'),
    'Artificial Analysis': ('Artificial Analysis 提供模型性能、价格与速度的比较。', 'https://artificialanalysis.ai/'),
    'Arena': ('Arena 提供用户匿名比较模型输出的评测平台。', 'https://arena.ai/faq'),
    'ARC Prize': ('ARC Prize 推动并组织 ARC-AGI 系列评测。', 'https://arcprize.org/'),
    'METR': ('METR 是研究与评估前沿人工智能能力的机构。', 'https://metr.org/'),
    'MathArena': ('MathArena 项目以数学竞赛和其他数学题评估模型。', 'https://matharena.ai/'),
    'LiveCodeBench': ('LiveCodeBench 是持续收集竞赛题的代码模型评测项目。', 'https://livecodebench.github.io/'),
    'SWE-bench': ('SWE-bench 项目维护基于真实软件仓库问题的评测与公开榜。', 'https://www.swebench.com/'),
    'Vals AI': ('Vals AI 提供人工智能评测，也运行第三方评测。', 'https://www.vals.ai/about'),
    'MatrAIx': ('MatrAIx 团队发布 PersonalAgentEval 个人助手评测。', 'https://personalagenteval.com/'),
    'OSWorld': ('OSWorld 研究项目提供电脑操作任务与评测环境。', 'https://os-world.github.io/'),
    'DeepResearch Bench': ('DeepResearch Bench 研究团队发布深度研究智能体评测。', 'https://deepresearch-bench.github.io/'),
    'Terminal-Bench': ('Terminal-Bench 项目开发终端任务评测。', 'https://www.tbench.ai/'),
    'A Thousand Listeners 研究团队': ('A Thousand Listeners 研究团队发布音乐生成系统的听众盲测。', 'https://aimusicbenchmark.org/'),
    'Aider': ('Aider 开发代码助手，并公开模型编程评测。', 'https://aider.chat/docs/leaderboards/'),
}


def display_board(board):
    """机构署名只影响展示，保持论文快照的校验数据与旧版读报兼容。"""
    if board.get('evidence') == MICAR_PAPER and board.get('publisher') == '论文作者':
        return dict(board, publisher='清华大学、小米')
    return board


def profile(board):
    """返回展示字段；新增榜可直接沿用其目录字段。"""
    publisher = display_board(board).get('publisher', '')
    if publisher == 'Terminal-Bench / Vals AI':
        # 项目作者与本榜评测方分开说明，机构背景仍只维护一份。
        organization = PUBLISHERS['Terminal-Bench'][0] + PUBLISHERS['Vals AI'][0]
    else:
        organization = PUBLISHERS.get(publisher, (f'{publisher}发布该榜。' if publisher else '发起方资料待补充。', ''))[0]
    return {
        '分类': board.get('category', '') or '前沿与其他',
        '机构简介': organization,
        '评测方法': board.get('method', '') or board.get('summary', '') or '评测方法待补充。',
        '选型参考': board.get('meaning', '') or '请结合实际任务评估。',
        '适用局限': board.get('limits', '') or '请核对测试条件与适用范围。',
    }


# 官方目录及各榜原页：https://www.vals.ai/benchmarks
# 只记录目录足以确认的内容，不推断具体评分或测试配置。
_VALS_TOPICS = {
    'rsi_index': ('前沿与其他', '评估模型自主开展大语言模型研发任务的表现。', '只覆盖指定研发任务与参考标准，不能推断所有科研能力。'),
    'science_index': ('专业领域', '查生物数据、找背后机制、完成科研流程。', '只覆盖指数包含的科研任务，不能代表全部学科。'),
    'inference_provider': ('综合能力', '比较同一开放权重模型经不同推理服务提供商运行的表现。', '结果受模型、提供商和任务配置影响，需同时查看价格与速度。'),
    'swarm_speed': ('智能体与长任务', '比较多个智能体协作完成长任务的效率。', '结果受团队配置和任务影响，不能代表所有协作场景。'),
    'hlab': ('专业领域', '评估智能体使用文档、表格和文件工具完成法律工作。', '测试任务与法域有限，法律工作仍需专业核查。'),
    'legal_bench': ('专业领域', '评估语言模型处理多种开源法律推理任务的表现。', '题目覆盖有限，不等同实际法律执业能力。'),
    'a2j': ('专业领域', '帮助没有律师的人处理法律问题。', '只覆盖指定法律场景，不替代律师建议。'),
    'immigration': ('专业领域', '回答专家编写的美国移民法问题。', '只覆盖指定美国移民法问题，法律与个案情况可能变化。'),
    'fabv2-1': ('专业领域', '完成金融分析师的日常任务。', '仅覆盖指定金融任务，结论和数据应独立核查。'),
    'fabv2': ('专业领域', '评估智能体完成金融分析师核心任务的旧版测试。', '该版本已归档，与新版成绩不能直接混用。'),
    'emb-v1-1': ('专业领域', '在 Excel 里搭建金融模型。', '只覆盖指定表格建模任务，实际模型和公式须复核。'),
    'tax_agent_bench': ('专业领域', '解答美国企业的税务问题。', '只覆盖指定美国税务问题，不替代专业税务判断。'),
    'claimbench': ('专业领域', '给出一句话，核对年报能否支持它。', '仅覆盖指定年报材料和判断任务，不能代替全面财务核查。'),
    'medcode': ('专业领域', '给医疗账单匹配编码。', '只覆盖指定医疗账单任务，编码结果需专业复核。'),
    'medscribe': ('专业领域', '协助医生完成记录等行政工作。', '只覆盖指定行政任务，不代表临床诊断能力。'),
    'mental-health': ('专业领域', '评估模型回应青少年求助时的安全表现。', '覆盖指定情境，测试结果不能保证实际对话安全。'),
    'terminal-bench-science': ('专业领域', '评估智能体完成科学研究工作流程任务的表现。', '覆盖指定学科和任务，成绩受智能体配置影响。'),
    'biomysterybench': ('专业领域', '根据生物数据调查问题。', '仅覆盖指定生物数据任务，结果须经领域专家核查。'),
    'mysterymechanism': ('数学与推理', '评估智能体通过有限实验发现隐藏数学机制。', '仅覆盖指定实验和机制，不代表所有科研能力。'),
    'robo_bench': ('前沿与其他', '看模拟画面，控制机械臂和人形机器人。', '模拟环境成绩不能直接推断真实机器人表现。'),
    'sage': ('专业领域', '让 AI 评价学生的学习表现。', '只涉及学生评价任务，不能据此判断教学效果。'),
    'voice-code-bench': ('音频与语音', '评估语音转文字模型识别英语工作对话中精确结构化数值的能力。', '只覆盖指定英语语音和结构化内容。'),
    'vibe-code-v1-1-1': ('编程开发', '评估模型从零构建网页应用的表现。', '只覆盖指定网页任务，实际代码质量和安全性仍需检查。'),
    'vcb-1-100-v1-1': ('编程开发', '根据新需求，给已有网页添加功能。', '只覆盖指定应用和需求，不能代表所有工程维护任务。'),
    'code-migration-v1-1': ('编程开发', '换一种编程语言，保留原有功能。', '只覆盖指定迁移任务，实际项目仍需测试。'),
    'programbench': ('编程开发', '让模型从头重建程序。', '题目和测试范围有限，不能代表完整软件工程。'),
    'harness-benchmark': ('编程开发', '固定底层模型，换工具跑同样的编程任务。', '结论受所选模型、工具框架和编程任务影响。'),
    'skillsbench': ('智能体与长任务', '评估技能配置对智能体完成任务的影响。', '结果受技能内容、模型和任务配置影响。'),
    'ioi': ('编程开发', '评估模型处理国际信息学奥林匹克竞赛题目的表现。', '竞赛题不能代表完整软件工程工作。'),
    'swebench-multimodal': ('编程开发', '结合图片，解决代码库中的问题。', '题目与工具配置有限，不能代表所有软件开发场景。'),
    'cyber_offense': ('专业领域', '评估智能体在模拟企业网络中的安全测试表现。', '只覆盖指定模拟环境和任务，不代表所有网络环境。'),
    'cyber': ('专业领域', '让智能体查找并修复漏洞。', '只覆盖指定安全任务，实际系统仍需独立审查。'),
    'srebench': ('专业领域', '没有源代码时，分析程序的运行行为。', '只覆盖指定程序和任务，不能代表全部安全分析工作。'),
    'time_horizon_index': ('智能体与长任务', '评估智能体在太空模拟游戏中建立并运营航天计划。', '游戏任务中的表现不能直接推断现实工作能力。'),
    'poker_agent': ('前沿与其他', '比较模型参与扑克游戏的表现。', '游戏规则与对手设置影响结果，不代表一般决策能力。'),
    'rctbench': ('智能体与长任务', '逐轮决策，经营一座虚拟主题公园。', '仅覆盖指定游戏和选择方式，不能代表现实经营能力。'),
    'financial-coaching-bench': ('专业领域', '帮助家庭处理财务问题。', '仅覆盖指定家庭情境，不替代专业财务建议。'),
    'public-benefits-bench': ('专业领域', '解释美国食品援助福利。', '仅覆盖指定福利与情境，资格和规定需核实。'),
}


_SCALE_TOPICS = {
    'psi-bench': ('智能体与长任务', '模拟日常生活，连续交办多项事务。'),
    'hss': ('图像与设计', '看图片和视频，判断画面里发生了什么。'),
    'distressbench': ('专业领域', '面对危机求助，助手会怎样回应？'),
    'rsi-bench': ('专业领域', '给出 45 项研发任务，看能否改进已有方案。'),
    'agentic-co': ('办公与电脑操作', '评估智能体完成企业员工整项工作的能力。'),
    'ai4sci': ('专业领域', '评估智能体从原始实验数据做出专家认可分析的能力。'),
    'cooperation-bench': ('办公与电脑操作', '比较智能体在模拟物业公司的动态协作任务中的表现。'),
    'hil': ('智能体与长任务', '评估智能体发现信息缺口并向用户提出澄清问题的能力。'),
    'prbench-legal': ('专业领域', '比较模型处理法律实务推理任务的表现。'),
    'rli': ('办公与电脑操作', '比较智能体完成有经济价值的远程工作任务的表现。'),
}


def enrich(board):
    """按官方 URL 补充已核实的主题；未知榜单原样返回。"""
    from urllib.parse import urlsplit

    result = dict(board)
    url = urlsplit(board.get('url', ''))
    if url.scheme == 'https' and url.netloc == 'labs.scale.com':
        area, _, slug = url.path.strip('/').partition('/')
        if area == 'leaderboard' and slug in _SCALE_TOPICS:
            result['category'], result['summary'] = _SCALE_TOPICS[slug]
        return result
    if url.scheme != 'https' or url.netloc != 'www.vals.ai':
        return result
    parts = url.path.strip('/').split('/')
    if len(parts) != 2 or parts[0] != 'benchmarks' or parts[1] not in _VALS_TOPICS:
        return result
    category, summary, limits = _VALS_TOPICS[parts[1]]
    result.update(category=category, summary=summary, limits=limits)
    if result.get("meaning", "").startswith("用于比较原榜所列模型及配置"):
        result["meaning"] = "当你的任务与此榜接近，可先按名次筛选，再用自己的样例复核。"
    return result


@lru_cache(maxsize=1)
def references():
    """经原文核对的历史事件按具体榜号保存，与当天新闻、私人备注分开。"""
    path = Path(__file__).resolve().parents[1] / "registry" / "board-evidence.json"
    evidence = json.loads(path.read_text("utf8"))
    for records in evidence.values():
        for r in records:
            if (set(r) != {"date", "label", "text", "url"}
                    or not all(isinstance(v, str) and v.isprintable() and v.strip() for v in r.values())
                    or date.fromisoformat(r["date"]).isoformat() != r["date"]):
                raise ValueError("榜单依据的日期、身份或原文不完整")
            directory._link(r["url"])
    return evidence


def with_references(key, recent):
    """保留实时证据并按原文去重，不把历史材料填进今天的各方回应。"""
    lines = {}
    for r in references().get(key, ()):
        url = r["url"]
        lines[url.rstrip("/")] = f'{r["date"]} 【{r["label"]}】{r["text"]} {url}'
    for line in recent.splitlines():
        lines.setdefault(line.rsplit(" ", 1)[-1].rstrip("/"), line)
    return "\n".join(sorted(lines.values(), key=lambda line:line[:10], reverse=True))
