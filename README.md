# postgres-doctor

> **Your agent writes dangerous Postgres migrations. This catches them.**
>
> 面向 AI 编程时代的 PostgreSQL 迁移与 SQL 确定性体检 CLI + Agent Skill：一条命令给出 0–100 健康分，精准拦截锁表迁移、缺失索引与行级安全（RLS）漏洞。

[![CI](https://github.com/youbilin/postgres-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/youbilin/postgres-doctor/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-0-brightgreen.svg)](#技术选型理由)
[![Offline](https://img.shields.io/badge/network-none-lightgrey.svg)](docs/PRIVACY.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

```console
$ postgres-doctor scan demo/unsafe

Postgres Doctor  v0.2.0
  Health Score: 25/100 [F] FAIL  [#####---------------]
  1 file(s) · 2 error(s) · 3 warning(s) · 0 info · threshold 80

  Files
     25  001_add_customers.sql  2E 3W

  Findings

  ERROR PG001 CREATE INDEX without CONCURRENTLY (1)
    001_add_customers.sql:13:1
      CREATE INDEX on 'customers' is not CONCURRENTLY: it holds a SHARE lock and blocks writes for the whole build.
      > CREATE INDEX idx_customers_email ON customers (email);
      Fix: Use CREATE INDEX CONCURRENTLY outside a transaction block; on huge tables run it in a separate migration.

  WARNING PG201 Sensitive table without ENABLE ROW LEVEL SECURITY (1)
    001_add_customers.sql:6:1
      Sensitive table 'customers' is created without ENABLE ROW LEVEL SECURITY; one missing WHERE leaks every tenant.
      > CREATE TABLE customers (
      Fix: ALTER TABLE ... ENABLE ROW LEVEL SECURITY; then add explicit policies for tenant_id / user_id.
```

---

## 一句话定位

复刻 [`millionco/react-doctor`](https://github.com/millionco/react-doctor)（1.5 万 ★）的“一条命令 + 0–100 体检分 + Agent 技能闭环”高转化范式，专门为 PostgreSQL 迁移脚本与 SQL 查询提供**纯离线静态体检、PR 增量门禁与 AI 自修复闭环**。

## 解决的痛点

1. **AI 写的 SQL 与迁移“看似能跑实则暗藏事故”**：Coding Agent 在开发库跑通 `CREATE INDEX` 或 `ALTER TABLE ADD COLUMN ... NOT NULL` 后直接提交，一上生产大表就引发长时间锁表。
2. **N+1 查询、缺索引与多租户 RLS 遗漏**：垂直数据库后端的静态防呆护栏严重缺失——React 生态已有万星 `react-doctor`，而数据库与后端垂直栈仍近乎空白。
3. **防止 AI 借“修 Bug”名义大面积改写正常代码**：通过结构化 JSON 报错与 PR 增量 `--diff` 门禁，把 Agent 的修复动作严格限定在被点名的行。

## 15 秒演示

```bash
postgres-doctor scan demo/unsafe --min-score 90   # 25/100 FAIL, exit 1  ← AI 刚写出来的迁移
postgres-doctor scan demo/safe   --min-score 100  # 100/100 PASS, exit 0 ← 按建议修完之后
```

`demo/unsafe` 与 `demo/safe` 是同一意图的两份迁移，差异就是「AI 只在本机空库跑通过」与「上生产也安全」之间的全部差别。

## 快速开始

```bash
# 零安装即跑（发布到 PyPI 后）
uvx postgres-doctor scan .

# 本地开发
python -m pip install -e .
postgres-doctor scan supabase/migrations
```

```console
$ postgres-doctor rules
postgres-doctor 0.2.0 — 33 rule(s)

  PG001  error   -20  [lock] CREATE INDEX without CONCURRENTLY
  PG002  error   -20  [lock] ADD COLUMN NOT NULL without a safe default
  PG003  error   -20  [lock] CONCURRENTLY inside a transaction block
  ...
```

## 为什么不是又一个正则 linter

正则扫 SQL 是误报率最高的做法：注释里的 `-- CREATE INDEX`、字符串里的 DDL、`$$ ... $$` 包裹的函数体，都会让基于行的匹配疯狂误报或漏报。本项目实现了**真正的 PostgreSQL 词法层**（零外部依赖）：

| 词法特性 | 处理方式 |
| --- | --- |
| `--` 行注释 / `/* /* 嵌套 */ */` 块注释 | 完全丢弃，不参与规则匹配 |
| `'it''s'` 双引号转义、`E'\n'` 转义字符串 | 完整扫描到闭合引号 |
| `$$ ... $$`、`$tag$ ... $tag$` 函数体 | 视为不透明字面量 |
| `"Weird ""Column"""` 引号标识符 | 正确还原表名/列名 |
| `::`、`->>`、`||`、`~*` 多字符运算符 | 最长匹配优先 |
| `BEGIN ... COMMIT` 事务块 | 逐语句追踪，用于 `PG003` |

语句切分（`sql/statements.py`）会按括号深度切分 `;`，并记录每条语句是否处于显式事务块内，因此 `CREATE INDEX CONCURRENTLY` 在 `BEGIN` 之后的报错能精确指出行号与列号。

## 规则总览（33 条）

### 锁表与迁移安全（PG001–PG015）

| ID | 严重级 | 扣分 | 说明 |
| --- | --- | --- | --- |
| `PG001` | error | -20 | `CREATE INDEX` 缺少 `CONCURRENTLY`，构建期间阻塞写入 |
| `PG002` | error | -20 | `ADD COLUMN ... NOT NULL` 无默认值 |
| `PG003` | error | -20 | `CONCURRENTLY` 出现在显式事务块内 |
| `PG004` | warning | -12 | `ALTER TABLE` 前未设置 `lock_timeout` |
| `PG005` | error | -25 | `DROP TABLE` / `DROP COLUMN` / `TRUNCATE` 破坏性 DDL |
| `PG006` | error | -20 | 易变默认值（`now()`、`random()`、`gen_random_uuid()`）触发全表重写 |
| `PG007` | warning | -15 | `ALTER COLUMN TYPE` 重写并独占锁表 |
| `PG008` | warning | -10 | 单文件出现多个 `CONCURRENTLY` 且 runner 按文件包事务（见下节） |
| `PG009` | warning | -12 | 新增 `CHECK`/`FOREIGN KEY` 未使用 `NOT VALID` |
| `PG010` | warning | -10 | 外键列缺少索引 |
| `PG011` | error | -15 | `ALTER TYPE ... ADD VALUE` 无法在事务内执行 |
| `PG012` | error | -20 | `VACUUM FULL` / `CLUSTER` 长时间独占锁 |
| `PG013` | info | -6 | 同一迁移里 `ADD COLUMN` 后紧跟全表 `UPDATE` |
| `PG014` | warning | -10 | `CREATE TABLE` 缺主键 |
| `PG015` | info | -5 | `NOT VALID` 约束从未 `VALIDATE CONSTRAINT` |

### 查询与索引卫生（PG101–PG110）

| ID | 严重级 | 扣分 | 说明 |
| --- | --- | --- | --- |
| `PG101` | warning | -8 | 生产 SQL 使用 `SELECT *` |
| `PG102` | error | -25 | `UPDATE` / `DELETE` 无 `WHERE` |
| `PG103` | warning | -8 | `LIKE '%term'` 前导通配符无法用 B-Tree |
| `PG104` | info | -5 | `ORDER BY` 无 `LIMIT` |
| `PG105` | warning | -8 | `NOT IN (子查询)` 的 NULL 陷阱 |
| `PG106` | warning | -8 | `WHERE` 中对索引列套函数 |
| `PG107` | info | -5 | 同一形状的逐行 `SELECT`（N+1） |
| `PG108` | warning | -12 | 逗号连接且无连接谓词（笛卡尔积） |
| `PG109` | info | -5 | `JOIN` / `USING` 隐式类型转换 |
| `PG110` | info | -4 | 用 `DISTINCT` 掩盖 fan-out |

### 行级安全与加固（PG201–PG208）

| ID | 严重级 | 扣分 | 说明 |
| --- | --- | --- | --- |
| `PG201` | warning | -15 | 多租户/敏感表未 `ENABLE ROW LEVEL SECURITY` |
| `PG202` | error | -15 | 写策略缺少 `WITH CHECK` |
| `PG203` | warning | -10 | 未 `FORCE ROW LEVEL SECURITY`，表属主绕过策略 |
| `PG204` | error | -20 | `USING (true)` 伪隔离策略 |
| `PG205` | warning | -12 | `GRANT ... TO PUBLIC` |
| `PG206` | error | -18 | `SECURITY DEFINER` 未固定 `search_path` |
| `PG207` | warning | -12 | `EXECUTE` 拼接动态 SQL |
| `PG208` | info | -6 | 明文存储的密码/令牌/卡号类列 |

`postgres-doctor rules --category lock` 只看某一域，`postgres-doctor explain PG001` 查看完整说明与修法。

## 0–100 评分模型

- 每条规则声明基础扣分；`error > warning > info`。
- **同文件同规则递减权重**：第 1、2 次全额，第 3 次 50%，第 4 次 25%，其后 10%。四十条 `SELECT *` 不该等于一次锁表事故。
- **每条规则每文件有扣分上限**（`max_penalty`），单个噪声模式无法把分数直接压到 0。
- 评分完全确定：发现项按 `(file, line, column, rule)` 稳定排序后计算，重复运行结果一致。
- **版本感知**：`target_version` 会改变判定。`ADD COLUMN ... DEFAULT <常量> NOT NULL` 在 PG 11+ 只是元数据操作（不报警），在 PG 10 及以前判为全表重写（`PG006`）；`ALTER TYPE ... ADD VALUE` 在 PG 12+ 从 error 降级为 warning。
- 等级：`A ≥ 90`、`B ≥ 80`、`C ≥ 70`、`D ≥ 60`、`F < 60`。

## 使用方式

### CLI

```bash
# 全量扫描目录
postgres-doctor scan .

# 只扫描本次 PR 变更的 SQL（相对 merge-base），历史迁移不会阻塞新开发
postgres-doctor scan . --diff origin/main

# CI 门禁：低于 90 分即失败
postgres-doctor scan db/migrations --min-score 90

# 机器可读
postgres-doctor scan . --format json
postgres-doctor scan . --format sarif --output pgdoctor.sarif
postgres-doctor scan . --format markdown --output comment.md

# 只跑某几条 / 忽略某几条
postgres-doctor scan . --only PG001 --only PG002
postgres-doctor scan . --ignore PG101

# 误报追溯：打印命中规则的那条语句与完整 token 流
postgres-doctor explain-finding migrations/001_orders.sql:10:PG001

# 生成配置
postgres-doctor init
```

| 选项 | 说明 |
| --- | --- |
| `--format` | `text`（默认）`json` `markdown` `sarif` `github` |
| `--min-score` | 0–100 红线，默认 80 |
| `--diff [BASE]` | 仅扫描相对 BASE 变更的 SQL（默认取配置 `diff_base`） |
| `--target-version` | 目标 PG 大版本 11–18 |
| `--fail-on-warning` | 警告也视为失败 |
| `--output / -o` | 报告写入文件 |
| `--quiet / -q` | 只输出一行摘要 |
| `--no-color` | 关闭 ANSI 颜色 |
| `--list-orm` | 打印识别到的 ORM/迁移目录 |

子命令：`scan`、`rules`、`explain <ID>`、`explain-finding <FILE:LINE[:RULE]>`、`init`、`version`。

退出码：`0` 通过，`1` 未达红线，`2` 用法/配置错误。

### GitHub Action

```yaml
name: Postgres migration gate
on: [pull_request]

jobs:
  postgres-doctor:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0        # --diff 需要 merge-base
      - uses: youbilin/postgres-doctor@main
        with:
          path: supabase/migrations
          diff: origin/main     # 只评本次 PR 新增/修改的迁移
          min-score: "90"
```

Action 会：安装工具 → 按 `--diff` 计分 → 输出工作流注解 → 更新同一条 PR 评论（sticky）→ 上传 JSON 报告 artifact → 未达红线时失败。

### 配置文件 `.pgdoctor.toml`

```toml
[tool.pgdoctor]
min_score = 80
target_version = 16
diff_base = "origin/main"
fail_on_warning = false
ignore_rules = ["PG104"]
only_rules = []
ignore_paths = ["**/generated/**"]
include = ["**/*.sql"]
exclude = []
```

配置从扫描目标向上逐级查找；`PG_DOCTOR_MIN_SCORE`、`PG_DOCTOR_TARGET_VERSION`、`PG_DOCTOR_DIFF_BASE`、`PG_DOCTOR_FORMAT`、`PG_DOCTOR_FAIL_ON_WARNING` 可覆盖。优先级：CLI 参数 > 环境变量 > 配置文件 > 内置默认值。

### pre-commit 钩子

`tools/pre_commit.py` 只扫描本次 `git add` 的 SQL，**只拦 error，放行 warning**，不会因风格问题卡住提交：

```bash
# POSIX
ln -sf ../../tools/pre_commit.py .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
# Windows（.git/hooks/pre-commit.bat）
# @echo off
# python "%~dp0..\..\tools\pre_commit.py"
```

### Agent Skill 闭环

`skills/SKILL.md` 让 Claude Code / Codex / Cursor 按确定性闭环工作：

```bash
postgres-doctor scan . --format json   # 1. 基线
# 2. 仅修被点名的行（error + warning），绝不批量重写历史迁移
postgres-doctor scan . --min-score 80  # 3. 复测达标
```

## 目录结构

```text
postgres-doctor/
├── action.yml                        # 复合 GitHub Action（门禁 + 注解 + PR 评论 + artifact）
├── pyproject.toml                    # PEP 621 元数据、uvx 入口、ruff/mypy/pytest 配置
├── CHANGELOG.md / CONTRIBUTING.md / LICENSE
├── README.md / ROADMAP.md
├── .cursor/rules/                    # Cursor 规则（同样的「只修被点名行」契约）
├── .github/
│   ├── ISSUE_TEMPLATE/               # 误报模板（要求附 explain-finding 输出）/ 规则提案
│   └── workflows/
│       ├── ci.yml                    # 3 OS × Python 3.11/3.12/3.13 + lint + 门禁自测 + benchmark
│       ├── pr-gate.yml               # dogfooding：用自己发布的门禁检查自己的 PR
│       └── release.yml               # 构建 + twine check + 干净 venv 冒烟 + PyPI 发布
├── demo/
│   ├── unsafe/                       # 25/100 FAIL —— AI 刚写出来的迁移
│   └── safe/                         # 100/100 PASS —— 同一意图的正确写法
├── docs/
│   ├── ARCHITECTURE.md               # 发现层 / 词法层 / 规则引擎 / 评分 / Skill 闭环
│   ├── CORPUS.md                     # 真实语料误报率测量与逐条核验记录
│   ├── PRIVACY.md                    # 纯离线、零遥测声明
│   ├── RULES.md                      # 33 条规则完整说明（由生成器产出）
│   └── SKILL_DISTRIBUTION.md         # npx skills add / Cursor / Claude Code 分发
├── skills/SKILL.md                   # Agent 自修复技能规范
├── src/postgres_doctor/
│   ├── cli.py                        # scan / rules / explain / explain-finding / init / version
│   ├── config.py                     # .pgdoctor.toml + PG_DOCTOR_* 环境变量
│   ├── discovery.py                  # 文件发现 + ORM 目录识别
│   ├── gitdiff.py                    # --diff PR 增量门禁（merge-base + 未跟踪文件）
│   ├── models.py                     # Finding / FileReport / DiagnosisReport
│   ├── report.py                     # text / json / markdown / sarif / github 渲染
│   ├── runners.py                    # 迁移 runner 事务边界识别（Flyway/Prisma/Alembic/...）
│   ├── scanner.py                    # 编排：发现 → 规则 → 报告
│   ├── scoring.py                    # 0–100 评分（递减权重 + 规则封顶）
│   ├── trace.py                      # explain-finding 的 token 级追溯
│   ├── sql/
│   │   ├── lexer.py                  # PostgreSQL 词法器（零依赖）
│   │   ├── statements.py             # 语句切分 + 事务块追踪
│   │   └── util.py                   # 限定名、括号、列清单解析
│   └── rules/
│       ├── base.py                   # RuleMeta / FileContext
│       ├── lock_safety.py            # PG001–PG015
│       ├── index_hygiene.py          # PG101–PG110
│       └── rls_security.py           # PG201–PG208
├── tests/                            # 159 个测试 + safe/unsafe 黄金语料 + 误报回归集
└── tools/
    ├── benchmark.py                  # 语料基准（--self-test 进 CI，--adjudicate 抽样核验）
    ├── generate_rules_doc.py         # 从 RuleMeta 生成 docs/RULES.md（--check 进 CI）
    └── pre_commit.py                 # 只拦 staged SQL 的 error 的 pre-commit 钩子
```

## 本地开发与验证

环境要求：**Python >= 3.11**（标准库即可运行，无运行期依赖）。

```bash
cd postgres-doctor
python -m pip install -e .            # 或只用 PYTHONPATH=src

python -m unittest discover -s tests -t . -v   # 63 个测试
postgres-doctor scan tests/fixtures/safe --min-score 100   # 必须 100/100
postgres-doctor scan tests/fixtures/unsafe --min-score 90  # 必须 FAIL（exit 1）
```

## 技术选型理由

- **Python 3.11+，运行期零依赖**：兼容 `uvx postgres-doctor` 零环境污染的一行命令体验，贴合后端与数据工程师主流环境；CI 里毫秒级启动，无需拉取解析器 wheel。
- **自带 PostgreSQL 词法器而非正则**：兼顾“零依赖”与“低误报”。目标 PG 版本差异（例如 PG 11 起常量 `DEFAULT` 不再重写全表）由 `target_version` 配置承载，而不是靠正则猜。
- **可选 `[ast]` 扩展**：需要更深语义（例如完整表达式类型推导）时可安装 `sqlglot`，词法/语句层保持零依赖基线。
- **配套精简 `skills/SKILL.md`**：实现“扫描 → 仅修报错行 → 复测达标”的确定性闭环。

## 真实语料验证

在第三方生产迁移上实测（非本仓库自造样本）：

| 语料 | 文件数 | 检出 | 崩溃 | 误报 | 误报率 |
| --- | --- | --- | --- | --- | --- |
| `supabase/supabase` → `supabase/migrations` | 49 | 59 | 0 | 0 | **0.0%** |
| `supabase/postgres` → `migrations` | 102 | 49 | 0 | 0 | **0.0%** |

复现与逐条核验记录见 [docs/CORPUS.md](docs/CORPUS.md)。该过程修掉了 10 处真实误报（含 `GRANT ... ON TABLE public.x` 被当成 `TO PUBLIC`、`PRIMARY KEY` 被要求 `NOT VALID`、`auth.users` 被要求开 RLS 等），每一处都有回归测试。

## 隐私

零数据库连接、零遥测、零出网请求，详见 [docs/PRIVACY.md](docs/PRIVACY.md)。

## 参与贡献

规则类 PR 的门槛只有一条：**正例必须触发、修好之后必须静默**。新增规则需同时提交阳性/阴性 fixture、`RuleMeta` 与文档更新，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。误报请附 `postgres-doctor explain-finding` 的输出开 issue。

## License

[MIT](LICENSE)
