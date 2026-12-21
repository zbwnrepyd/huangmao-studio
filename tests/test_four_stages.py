"""Four entry points and an offline, multi-process research-to-draft workflow."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
PLAN = {"情报编号": "i-four-stages", "作者原问": "结果可靠吗？", "已确认": "解释指标",
        "建议": "介绍方法", "待定": "是否展示细节", "依据": "公开证据", "下一步": "等待确认"}


def cli(cwd, module, *args, payload=None, ok=True):
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(REPO), "HM_MODE": "local"}
    p = subprocess.run([sys.executable, "-m", module, *args], cwd=cwd, env=env,
                       input=json.dumps(payload, ensure_ascii=False), text=True, capture_output=True)
    if not ok:
        assert p.returncode != 0 and not p.stdout and "Traceback" not in p.stderr
        return
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def test_research_reused_across_processes_and_formats(tmp_path):
    for n, colour in enumerate(("red", "blue", "green"), 1):
        Image.new("RGB", (48, 48), colour).save(tmp_path / f"{n}.png")
    private = "PRIVATE_RESEARCH_SENTINEL_897ad"
    research = {"问题": private, "证据": [{"事实": private, "出处": "https://example.org/evidence",
                "位置": "表 1", "局限": "样本有限"}], "反证": "有其他结果", "待核": "核对样本",
                "素材": [{"文件": str(tmp_path / f"{i}.png"), "出处": "https://example.org/image",
                         "说明": f"素材{i}", "授权": auth}
                        for i, auth in enumerate(("已授权", "仅查证", "未确认"), 1)]}
    assert cli(tmp_path, "hm.research", "list") == []
    cli(tmp_path, "hm.research", "save", payload=research, ok=False)
    rid = cli(tmp_path, "hm.research", "save", "--confirmed", payload=research)["研究编号"]
    assert re.fullmatch(r"R-[0-9a-f]{20}", rid)
    assert any(row["研究编号"] == rid for row in cli(tmp_path, "hm.research", "list"))
    shown = cli(tmp_path, "hm.research", "show", rid)
    assert shown["问题"] == private and shown["证据"] == research["证据"]
    assert [a["授权"] for a in shown["素材"]] == ["已授权", "仅查证", "未确认"]

    ids = []
    for form in ("小红书图文", "公众号长文"):
        plan = {**PLAN, "形式": form, "研究编号": rid}
        key = cli(tmp_path, "hm.session", "save", payload=plan)["本地编号"]
        ids.append(key)
        resumed = cli(tmp_path, "hm.session", "resume", key)
        assert resumed["研究编号"] == rid and resumed["研究资料"]["问题"] == private
        entries = [{"title": f"标题{i}", "body": "公开正文"} for i in range(1, 5)]
        entries[0]["素材序号"] = 1
        draft = ({"页面": entries, "配文": "公开配文"} if form == "小红书图文"
                 else {"标题": "公开标题", "章节": entries})
        # Invalid and unlicensed images must not create a new draft version.
        for index in (0, 2, 3, 4):
            rejected = json.loads(json.dumps(draft, ensure_ascii=False))
            rejected["页面" if form == "小红书图文" else "章节"][0]["素材序号"] = index
            cli(tmp_path, "hm.session", "preview", key, "--version", "1", "--confirmed", payload=rejected, ok=False)
        assert cli(tmp_path, "hm.session", "resume", key)["版本"] == 1
        first = cli(tmp_path, "hm.session", "preview", key, "--version", "1", "--confirmed", payload=draft)
        assert Path(first["预览"]).is_file()
        changed = {"title": "跨会话修改", "body": "新正文", "素材序号": 1}
        second = cli(tmp_path, "hm.session", "revise", key, "--version", "2", "--page", "2", payload=changed)
        restored = cli(tmp_path, "hm.session", "resume", key)
        assert restored["版本"] == 3 and restored["研究资料"]["问题"] == private
        assert restored["页面" if form == "小红书图文" else "章节"][1] == changed
        for output in (Path(first["预览"]).parent, Path(second["预览"]).parent):
            for file in output.rglob("*"):
                if file.is_file():
                    raw = file.read_bytes()
                    assert private.encode() not in raw
                    assert (tmp_path / "2.png").read_bytes() != raw
                    assert (tmp_path / "3.png").read_bytes() != raw
    assert ids[0] != ids[1]


def test_four_entry_points_and_local_references():
    skills = REPO / ".agents" / "skills"
    names = ("huangmao-topic", "huangmao-research", "huangmao-editor", "huangmao-review")
    root = (REPO / "AGENTS.md").read_text(encoding="utf8")
    docs = [REPO / "AGENTS.md"]
    texts = {}
    for name in names:
        doc = skills / name / "SKILL.md"
        config = skills / name / "agents" / "openai.yaml"
        text = doc.read_text(encoding="utf8")
        yaml = config.read_text(encoding="utf8")
        assert re.search(rf"(?m)^name:\s*{name}\s*$", text)
        assert re.search(r"(?m)^description:\s*\S", text)
        for field in ("display_name", "short_description", "default_prompt"):
            assert re.search(rf"(?m)^\s*{field}:\s*\S", yaml)
        assert f".agents/skills/{name}/SKILL.md" in root
        texts[name] = text
        docs.extend([doc, *doc.parent.joinpath("references").glob("*.md")])
    for doc in docs:
        for target in re.findall(r"\]\(([^)]+)\)", doc.read_text(encoding="utf8")):
            target = target.split("#", 1)[0]
            if target and not re.match(r"(?:https?://|mailto:)", target):
                assert (doc.parent / target).exists(), (doc, target)
    assert "scripts/desktop.sh" in texts["huangmao-topic"]
    assert "huangmao-research 开工" in texts["huangmao-research"]
    assert "只读" in texts["huangmao-research"] and "huangmao-topic/SKILL.md" in texts["huangmao-research"]
    for name, intent in (("huangmao-topic", "选题"), ("huangmao-research", "研究"),
                         ("huangmao-editor", "创作"), ("huangmao-review", "复盘")):
        assert intent in texts[name].split("---", 2)[1]
