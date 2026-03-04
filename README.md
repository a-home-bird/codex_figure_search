# 论文配图抓取与检索系统（AI 方向）

本仓库提供一个可本地部署的最小可用方案：

1. 拉取候选论文（当前实现：arXiv；WOS 提供接口占位）
2. 按 CCF A/B 会议信息过滤（可扩展）
3. 下载 PDF 并抽取图片、图注、摘要
4. 建立本地索引，支持关键词检索

> 目标场景：在科技论文写作中，快速查找“example 图”和“framework 图”，支持持续更新与本地存储。

---

## 一、总体架构

- `src/figure_search/ingest.py`
  - 论文元数据抓取（arXiv）
  - PDF 下载
  - 图片与图注抽取
  - SQLite 入库
- `src/figure_search/search.py`
  - 基于 SQLite FTS5 的关键词检索
- `config/ccf_ab_venues.txt`
  - CCF A/B 会议/期刊关键词（示例）

数据流：

```text
arXiv/WOS -> 元数据过滤(CCF A/B) -> PDF下载 -> 图片/图注抽取 -> SQLite(+FTS) -> 检索CLI
```

---

## 二、快速开始

### 1) 安装依赖

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2) 初始化数据库

```bash
python -m figure_search.ingest init-db --db data/figures.db
```

### 3) 抓取并处理论文

```bash
python -m figure_search.ingest ingest-arxiv \
  --query "cat:cs.AI OR cat:cs.LG" \
  --max-results 20 \
  --pdf-dir data/pdfs \
  --img-dir data/images \
  --db data/figures.db \
  --venues config/ccf_ab_venues.txt
```

### 4) 检索

```bash
python -m figure_search.search \
  --db data/figures.db \
  --query "framework reinforcement learning"
```

---

## 三、关于 WOS（Web of Science）

WOS 通常需要机构订阅和 API 凭证。本仓库提供了数据接口预留，推荐两种方式：

1. 通过机构 API 导出 DOI/标题/摘要，再接入本流程的 PDF 处理模块。
2. 用机构批量导出（CSV/EndNote），写一个适配器导入到 `papers` 表。

---

## 四、是否可以跳过 MinerU 解析？

可以。更直接且工程上更稳的路线：

1. **优先使用出版方结构化资产**（如 OpenAlex、Crossref、Semantic Scholar 获取元数据 + PDF 链接）。
2. PDF 图像抽取不必先做完整文档解析，可直接用 `PyMuPDF`：
   - 抽取页面图像对象
   - 使用“图像下方/上方邻近文本”做图注匹配
3. 若需更高图注质量，再用 `pdffigures2` 作为增强模块（专注 figure/caption，速度快于通用全文解析）。

MinerU 适合需要版面级结构（段落、表格、公式、阅读顺序）时使用；
如果核心是“图片+图注+摘要检索”，可先走轻量链路，后续再按精度需求引入 MinerU。

---

## 五、更新策略（建议）

- 每日/每周定时任务执行：
  1. 新论文抓取（按发布日期增量）
  2. 已存在论文跳过（以 arXiv id / DOI 去重）
  3. 新图入库并重建 FTS 索引
- 对失败样本记录重试队列（下载失败、解析失败、图注为空）

---

## 六、合规提醒

- 仅用于学术研究与写作参考，遵守出版方版权和数据库使用协议。
- 对外展示请保留来源与引用信息。
