# 沪银新闻信号程序

这个脚本会抓取国内外和沪银、白银、美元、利率、工业需求相关的 Google News RSS 新闻，然后用规则打分，输出一份对沪银偏多、偏空还是中性的报告，并可选写入 MySQL。

## 文件

- `silver_news_signal.py`: 主程序
- `silver_news_schema.sql`: 自动导出的建表脚本
- `silver_news_report.md`: 默认输出的报告
- `silver_news_report.json`: 默认输出的原始新闻快照

## MySQL 表设计

- `news_items`: 原始新闻表，保存标题、摘要、链接、来源、发布时间、抓取时间、原始 JSON
- `news_scores`: 新闻打分表，保存每条新闻的分数、方向、权重、命中关键词
- `macro_snapshots`: 宏观快照表，保存一次运行后的总分、方向、摘要、利多/利空新闻 ID

## 运行方式

只生成报告：

```bash
python silver_news_signal.py
```

使用样例模式：

```bash
python silver_news_signal.py --sample
```

写入 MySQL：

```bash
python silver_news_signal.py --save-mysql --mysql-host 127.0.0.1 --mysql-port 3306 --mysql-user root --mysql-password "你的数据库密码" --mysql-db silver_news
```

## 说明

- 程序每次运行都会导出一份最新的 `silver_news_schema.sql`
- `news_items` 用 `content_hash` 去重，避免重复写入同一条新闻
- `news_scores` 会记录本次规则版本 `rules_v1` 的打分结果
- `macro_snapshots` 适合给 WebSocket 或前端直接读取
