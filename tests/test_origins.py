from hm import intel, reading


def row(key, sid, link, title="短标题", **extra):
    return {"编号": key, "信源编号": sid, "原始链接": link, "标题": title, **extra}


def test_origin_and_article_key_are_narrow():
    a = row("1", "latent-main", "https://latent.space/p/atlassian")
    b = row("2", "latent-blog", "https://latent.space/p/atlassian/")
    assert intel.origin(a) == intel.origin(b) == "latent-main"
    assert intel.origin(row("3", "other", a["原始链接"])) == "other"
    assert intel.article_key(a) == intel.article_key(b)
    assert intel.article_key(row("4", "latent-blog", b["原始链接"] + "?x=1")) != intel.article_key(a)
    assert intel.article_key(row("5", "latent-blog", "https://other.example/p/atlassian/")) == "https://other.example/p/atlassian/"
    assert intel.article_key(row("6", "latent-blog", "https://latent.space/p/other/")) != intel.article_key(a)


def test_duplicate_articles_cluster_without_title_or_date_but_scores_remain_separate():
    a = row("1", "latent-main", "https://latent.space/p/atlassian", "A")
    b = row("2", "latent-blog", "https://latent.space/p/atlassian/", "完全不同的标题")
    score = row("3", "latent-main", a["原始链接"], "A", 跑分编号="S1")
    groups = intel.clusters([a, b, score])
    assert {frozenset(r["编号"] for r in g) for g in groups} == {frozenset({"1", "2"}), frozenset({"3"})}
    assert reading._distinct_articles([b], a) == []
    different = row("4", "latent-blog", "https://latent.space/p/another")
    assert reading._distinct_articles([b, different], a) == [different]


def test_mobile_and_evening_deduplicate_only_confirmed_entries():
    from hm import intake
    from tests.test_flash import article
    from tests.test_layout import migrated

    _, db = migrated()
    stamp = intake.now()
    common = dict(采集时间=stamp, 发布时间=stamp, 晚上聊=True)
    db.put("情报库", "main", **article(信源编号="latent-main", 原始链接="https://latent.space/p/atlassian", 标题="原文", **common))
    db.put("情报库", "blog", **article(信源编号="latent-blog", 原始链接="https://latent.space/p/atlassian/", 标题="不同标题", **common))
    db.put("情报库", "other", **article(信源编号="latent-main", 原始链接="https://latent.space/p/another", 标题="另篇文章", 引用链接="https://latent.space/p/atlassian", **common))
    db.save()
    reading.refresh(db)
    main = db.get("情报库", "main")
    assert "blog" not in main["同题来源"]
    assert "other" in main["同题来源"]
    assert "另有 1 条相关记录" in main["手机速读"]
    evening = {item["情报编号"]: item for item in reading.evening(db)}
    assert "blog" not in evening["main"]["同题来源"]
    assert "other" in evening["main"]["同题来源"]
    assert set(evening) == {"main", "blog", "other"}


def test_same_source_and_other_sources_keep_records():
    link = "https://example.org/article"
    a = row("1", "other", link)
    b = row("2", "other", link)
    assert reading._distinct_articles([b], a) == [b]
    a = row("1", "latent-main", "https://latent.space/p/a")
    b = row("2", "latent-main", "https://latent.space/p/a/")
    assert reading._distinct_articles([b], a) == [b]
