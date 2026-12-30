"""已核实的参评对象别名；产品只认具体产品，不推断底层模型厂商。"""
import re

TASKS = {'auto-f77821c3a27bb9345123': '专业制图与工程设计', 'auto-aac-bench': '语音助手场景应答', 'aa-index': '通用能力指数', 'arena-image': '文字生成图片', 'arc-agi': '陌生环境推理', 'metr-horizon': '可完成的任务时长', 'matharena': '竞赛数学', 'livecodebench': '竞赛编程', 'aider': '多语言修改代码', 'arena-text': '文本对话', 'arena-vision': '看图问答', 'arena-image-edit': '图片编辑', 'arena-text-to-video': '文字生成视频', 'arena-image-to-video': '图片生成视频', 'arena-video-edit': '视频编辑', 'arena-document': '文档处理', 'arena-webdev': '网页开发', 'arena-search': '联网搜索', 'vals-vals-index': '跨领域综合表现', 'vals-finance-index': '金融综合表现', 'vals-legal-index': '法律综合表现', 'vals-autoform-hard': '数学证明形式化', 'vals-multilingual-healthcare-tts': '多语种医学术语朗读', 'auto-d16d5786007c12f894ce': '科研工作流', 'auto-3b02f81f6cc34b83e201': '法律自助服务', 'auto-7e01e241b445ad227352': '美国移民法问答', 'auto-17c2a4fc027cafb63092': '金融分析', 'auto-b48377a7ad9f75e1511a': 'Excel 金融建模', 'auto-420e0c2e9c261c02fe2a': '美国企业税务', 'auto-509b897701d55bf75bae': '年报核查', 'auto-96e07373ce079addb428': '医疗账单编码', 'auto-1505cff48f738f120caf': '临床记录', 'auto-f824fd471485a7728c27': '生物数据调查', 'auto-da96bbac827c5dd51881': '机械臂与机器人控制', 'auto-9daa6ca37e387c44c591': '教学评价', 'auto-7d3f198a56950423b631': '已有网页功能扩展', 'auto-a4c15b6503e313713d65': '代码迁移', 'auto-eb25ffd107490f6fbce3': '从零重建程序', 'auto-0d49dbd52a6a648c55ed': '看图修复软件问题', 'auto-b75cabb4ff2c26ae59bd': '安全漏洞修复', 'auto-51460ea60375b40f549d': '线上故障处置', 'auto-6050dce73da03d58d399': '模拟经营主题公园', 'auto-e3eb29bb9a65457892cc': '个人财务规划', 'auto-6f1316b8224848f427d2': '美国公共福利问答', 'auto-cc23a2df051f34edc989': '个人助手长任务', 'auto-0ba7fecfd8602ef434a6': '语言模型研发', 'auto-dd11f0d368b627c29ae2': '图像与视频推理', 'auto-aeb8044fca71f5047176': '危机求助回应', 'cua-work': '专业软件工单', 'personal-agent': '个人助理任务', 'terminal-bench': '终端任务', 'deepresearch': '深度研究报告', 'osworld': '电脑操作', 'swe-verified': '真实软件问题修复', 'music-listeners': '音乐生成盲测', 'vals-legal-research': '美国法律研究', 'vals-web-search': '金融与法律搜索', 'vals-vals-router-index': '模型路由', 'vals-cua-bench': '用电脑操作游戏', 'auto-06fad32af2771ae36c5a': '编程工具框架'}

MODELS = [
    ("字节跳动", r"^Seed2[.]1 Pro$"), ("腾讯", r"^Hy4$"),
    ("OpenAI", r"^(?:openai[ /_-]+)?(?:gpt(?:[- ._]|image|$)|chatgpt|o[134](?:[^a-z]|$))"),
    ("Anthropic", r"^(?:anthropic[ /_-]+)?claude"),
    ("Google", r"^(?:google[ /_-]+)?(?:gemini|gemma|veo(?:\b|\d)|imagen)"),
    ("小米", r"^(?:xiaomi[ /_-]+)?mimo"),
    ("阿里巴巴", r"^(?:alibaba[ /_-]+)?(?:qwen|qwq)"),
    ("DeepSeek", r"^deepseek"), ("月之暗面", r"^(?:moonshotai[ /_-]+)?kimi"),
    ("MiniMax", r"^minimax"), ("xAI", r"^(?:xai[ /_-]+)?grok"),
    ("阶跃星辰", r"^step(?:[ -]|\d)"), ("智谱", r"^(?:zai[ /_-]+)?glm"),
    ("Microsoft", r"^phi[- ]?[34]"),
]
PRODUCTS = {
    "swe-verified": [("字节跳动", r"^TRAE "), ("Sonar", r"^Sonar Foundation Agent"), ("Atlassian", r"^Atlassian Rovo"), ("EPAM", r"^EPAM AI/Run"), ("OpenAI", r"^OpenAI Codex"), ("Anthropic", r"^Claude Code")],
    "deepresearch": [("Google", r"^Gemini"), ("OpenAI", r"^OpenAI Deep Research"), ("Perplexity", r"^Perplexity"), ("Anthropic", r"^Claude"), ("xAI", r"^Grok")],
    "music-listeners": [("Suno", r"^Suno$"), ("MiniMax", r"^MiniMax$"), ("Google", r"^Lyria$")],
    "vals-vals-router-index": [(k, r" · " + re.escape(k) + r"$") for k in ("Applied Compute", "Fireworks", "Ramp", "OpenRouter")],
    "personal-agent": [("Anthropic", r"^Claude Duet"), ("OpenAI", r"^OpenAI Dots"), ("xAI", r"^Grok Bot")],
    "auto-06fad32af2771ae36c5a": [("Google", r"^Antigravity")],
}

def vendor(kind, board_id, name):
    patterns = MODELS if kind == "models" else PRODUCTS.get(board_id, [])
    return next((label for label, pattern in patterns if re.search(pattern, str(name), re.I)), "")
