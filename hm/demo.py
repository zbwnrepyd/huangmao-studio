"""独立演示。无真实接口，无密钥依赖。"""

from datetime import timedelta
from pathlib import Path

from . import intake, work, columns
from .store import Store


def run(root=Path("runtime/demo")):
    root.mkdir(parents=True, exist_ok=True)
    db = Store()
    db.path = root / "演示数据.json"
    intake.seed(db)
    columns.seed(db)
    stamp = work.local(intake.now()) - timedelta(days=9)
    url = "https://example.org/demo"
    db.put(
        "人工收件箱",
        "sample",
        原始链接=url,
        备注="表格实测中两套系统得分相同，但出错位置不同。",
        评测="表格小测",
    )
    intake.manual(db)
    iid = db.rows("情报库")[0]["编号"]
    tid = work.propose(
        db,
        [
            dict(
                题目="表格小测同分，谁更适合核账？",
                评测="表格小测",
                情报编号=iid,
                栏目="一条评测",
                H=3,
                K=3,
                R=3,
                理由="看错题类型，决定哪些步骤需要复核。",
            )
        ],
    )[0]
    db.put("选题库", tid, 状态="已选")
    copy = {
        "标题": "表格小测同得 8 分\n核账时该选谁？",
        "备选标题": "表格小测的两道错题\n表格小测里谁算错了金额？",
        "测什么": "10 张虚构报销单。每张都要识别金额并归类，两项全对才得 1 分。人们在榜单上看到的 8 分，可能来自截然不同的错题。",
        "谁测的": "这套演示由黄毛编辑部设计。两组答案是为解释计分方法编写的示例，未调用任何真实模型。",
        "和谁比": "甲、乙拿到相同的 10 张单据。甲抄错两笔金额，乙分错两笔类别。按整张单据计分，双方都是 8 分。",
        "现实里等于什么": "核对付款总额时，先查金额识别错误。做分类预算时，还要看归类是否可靠。把错题拆开，才能决定先复核哪一步。",
        "可信吗": "这组虚构数据仅说明总分会隐藏不同类型的错误。采购前应用自己的脱敏单据复测，并记录金额偏差和人工复核时间。",
        "正文": "两个系统各得 8 分，核对付款时你更担心哪种错误？这是一组虚构案例。",
        "出处": url,
    }
    wid = work.draft(db, tid, "小红书", copy)
    work.approve(db, wid)
    print("演示卡片", work.export(db, wid, root, demo=True))
    rows = ["发布编号,观察期,阅读,点赞,收藏,涨粉,分享,评论,备注"]
    for account, metrics in [("xhs", "800,36,28,7,5,2"), ("mirror", "160,5,3,1,6,2")]:
        pid = work.schedule(db, wid, account, stamp.isoformat())
        work.published(db, pid, url + "/" + account, stamp.isoformat())
        rows.append(f"{pid},7天,{metrics},虚构示例")
    file = root / "数据回填.csv"
    file.write_text("\n".join(rows) + "\n", encoding="utf-8-sig")
    report = work.recap(db, intake.now()[:10], csv_path=file)
    (root / "复盘.md").write_text("演示数据，全部虚构。\n\n" + report, encoding="utf8")
    work.board(db, intake.now()[:10])
    db.save()
    print("演示完成，所有数据均为虚构，输出目录", root)
