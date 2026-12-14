# 港股回购监控 · 理杏仁版

[在线报告](https://bianhezhen.github.io/hkex-buyback-monitor-lixinger/) · [每日更新记录](https://github.com/bianhezhen/hkex-buyback-monitor-lixinger/actions/workflows/pages.yml)

沿用 `hkex-buyback-monitor_v1` 的 HTML 模板和命令行入口。公司、公告、回购及股本均从理杏仁获取。生成报告无需访问港交所搜索服务、下载 PDF 或读取 v1 项目。报告中的 PDF 链接用于核对公告原文。

## 打开和更新报告

本地已生成报告时，直接打开 `site/index.html`。同一目录里的六个 HTML 文件可一起复制，筛选和分页可离线使用。打开公告原文需要网络。

首次运行需要 Python 3.10 或更高版本和[理杏仁 Token](https://www.lixinger.com/open/api/token)。已有 `LIXINGER_TOKEN` 环境变量时，跳过设置步骤。

```bash
python3 -m pip install -r requirements.txt
export LIXINGER_TOKEN="替换为自己的 Token"
python3 build_site.py
```

`python3 build_site.py` 生成或更新 `site/`。可用 `python3 build_site.py my_reports` 指定另一目录。首页包括以下报告。

- [回购洞察](https://bianhezhen.github.io/hkex-buyback-monitor-lixinger/insights.html) 保留今年以来、近 30 天和近 7 天的对照，以及启动与恢复、高比例、持续回购、回购停顿和小额低频五类观察。
- [回购公告汇总](https://bianhezhen.github.io/hkex-buyback-monitor-lixinger/announcements.html) 按公告发布日期筛选，点击表格序号查看 PDF。
- [回购明细](https://bianhezhen.github.io/hkex-buyback-monitor-lixinger/details.html) 按交易日筛选。两张交互表保留 v1 的七个时间选项、日期范围、公司搜索、分页和互相跳转。
- 两份历史样例按原日期区间从理杏仁重建。腾讯 2026 年 3 月的样例只含 3 月的交易，排除了 v1 旧快照中 4 月 1 日的一笔。

## 本地测试

在项目根目录安装上述依赖、生成一次报告后启动服务。

```bash
uvicorn app:app --host 0.0.0.0 --port 8888
```

访问 [本地首页](http://localhost:8888/) 或 [模拟 Pages 路径](http://localhost:8888/hkex-buyback-monitor-lixinger/)。[健康检查](http://localhost:8888/api/health) 在六份报告齐全时返回 HTTP 200。服务只提供 `site/` 中的公开报告。重新运行 `python3 build_site.py` 后刷新页面即可。

## GitHub Pages 每日发布

[工作流](.github/workflows/pages.yml) 每天北京时间 07:00 触发，含周末。GitHub 按 UTC 前一天 23:00 调度。实际发布时间取决于 Actions 排队、接口取数和构建耗时。

仓库在 Settings → Pages 中使用 GitHub Actions 作为发布来源。理杏仁 Token 存放在 Settings → Secrets and variables → Actions 的 `LIXINGER_TOKEN` 中。每次运行从理杏仁重新取数并生成报告，检查通过后仅上传 `site/`。取数、构建或检查失败时保留上次成功的网站。

如需立即刷新，在 [Actions](https://github.com/bianhezhen/hkex-buyback-monitor-lixinger/actions/workflows/pages.yml) 选择 Run workflow，分支使用 `main`。本地可运行 `python3 -m unittest discover -s checks -v` 验证已生成的站点。

## 生成独立 HTML

默认目录为 `~/HK_Reports/hkex-buyback-monitor/`。用 `-o` 指定文件，名称相同会覆盖。独立摘要沿用 v1 的 6 列公告表，明细沿用 14 列交易表，每只股票单独分组。

```bash
# 自选股，默认从香港时间本年 1 月 1 日算起
python3 generate_html.py
python3 generate_detail_html.py
python3 generate_html.py --days 7 00700 01810
python3 generate_detail_html.py --start 2026-03-01 --end 2026-03-31 -o output/tencent.html 700

# 全市场
python3 generate_all_html.py --period 1w
python3 generate_all_detail_html.py --period 30d --no-filter
python3 generate_all_detail_html_v2.py --period ytd
```

- 自选股默认读取 `tickers.txt`，可用 `TICKERS_FILE` 指向其他文件。每行一个代码，允许公司名和 `#` 注释。`700`、`0700.HK`、`00700` 均转成 `00700`，重复代码只查一次。
- 全市场摘要和交互报告不读取自选股。全市场明细可用 `filter_tickers.txt` 限定范围，v2 使用 `all_tickers.txt`。缺少或留空时查询全市场，`--no-filter` 忽略名单。
- `--period` 支持 `ytd`、`yesterday`、`1w`、`30d`、`6m`、`3y`、`5y`，以 `--end` 为基准。也可给出 `--start` 或 `--days`。起止日期均计入，`--days 1` 只查结束当天。日期支持 `YYYY-MM-DD`、`YYYY/MM/DD` 和 `YYYYMMDD`。

## 数据口径

| 理杏仁接口 | 用途 |
| --- | --- |
| [股票信息](https://www.lixinger.com/api/open-api/html-doc/hk/company) | 公司名和代码。全市场按接口当前默认名单分页，不包含已退市股票的完整历史。 |
| [公告](https://www.lixinger.com/api/open-api/html-doc/hk/company/announcement) | 公告日期、标题和原文链接。保留回购分类 `srp`。若同股同日有场内回购、没有 `srp` 且只有一份 `ndd_r`，将其作为合并披露纳入。跨代码的同一 PDF 只列一次。 |
| [回购](https://www.lixinger.com/api/open-api/html-doc/hk/company/repurchase) | 交易日期、方式、股数、价格、总额、拟注销和库存股、授权期累计股数与比例。比例由小数转为百分数。均价缺失时用金额除以股数。 |
| [股本变动](https://www.lixinger.com/api/open-api/html-doc/hk/company/equity-change) | 使用区间首笔回购前最近一次生效的股本。优先用 `capitalizationH`，未单列时取 `capitalization`。A 股回购单独累计，按总股本减 H 股股本估算分母。缺少可用分母时显示横线。 |

理杏仁公告没有港交所内部 `NEWS_ID`、准确发布时间或作废状态。表格序号使用公告 PDF 文件编号。回购数据的 `formDate` 可能晚于实际公告日。明细页的“同日 PDF”是按股票、交易日及报表日期推断的参考链接，仍可能涉及其他交易日。多市场、同日多笔或多份候选公告等情况可点击“查公告”核对附近日期的披露。

静态明细第 10、12 列为决议以来的累计股数及比例。第 11、13、14 列按查询区间计算，金额分币种累加，股数区分 A 股和港股。回购洞察只统计购回方式为 `exchange` 的交易，金额只合计港币，按不同交易日计天数。股本波动超过 25% 时不参与占比筛选。不同投票权公司的总股本可能包括多个股类，因此估算值与 v1 逐份 PDF 的期初余额可能不同。

## 缓存和验证

API 请求默认每秒 12 次。首次构建五年报告需要逐股查询，成功结果缓存在 `data/cache/`，中断后可重跑。近期数据缓存 6 小时，查询结束日已过至少 7 天后获取的历史结果长期复用。加 `--no-cache` 可直接查询并跳过缓存读写。只预取五年数据可运行 `python3 collect_market.py`。

运行 `python3 -m unittest discover -s tests -v` 进行离线验证。
