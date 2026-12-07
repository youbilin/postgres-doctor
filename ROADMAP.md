# Postgres Doctor 开发实施路线图（ROADMAP）

> 状态：**P0 完成、P1 完成、P2 大部分完成**（0.2.0 + Unreleased）。160 个测试、ruff 全绿、CI 三平台矩阵通过、真实语料误报率 0%。本文件记录已完成的决策与剩余待办。

## 1. 核心架构与数据流转

Postgres Doctor 采用 **“零库连接静态扫描 + 0–100 体检分门禁 + Agent 最小变更闭环”** 架构：

```text
[SQL 迁移文件 / ORM 目录 / PR Git Diff]
                 │
                 ▼
  ┌──────────────────────────────────────────┐
  │ 1. 发现层 (discovery.py / gitdiff.py)     │  递归 *.sql、ORM 目录识别、merge-base 增量
  └──────────────┬───────────────────────────┘
                 │
                 ▼
  ┌──────────────────────────────────────────┐
  │ 2. 词法+语句层 (sql/)                     │  PG 词法器 → Token → Statement（含事务块标记）
  └──────────────┬───────────────────────────┘
                 │
                 ▼
  ┌──────────────────────────────────────────┐
  │ 3. 规则引擎 (rules/)                      │  PG0xx 锁表 / PG1xx 查询 / PG2xx RLS
  └──────────────┬───────────────────────────┘
                 │
                 ▼
  ┌──────────────────────────────────────────┐
  │ 4. 评分与渲染 (scoring.py / report.py)    │  递减权重 + 规则上限 → 0–100；5 种输出格式
  └──────────────┬───────────────────────────┘
                 │ score < --min-score → exit 1
                 ▼ (接入 Agent Skill 时)
  [Coding Agent 按 JSON 报错定点修补] → 重新 scan → 达标放行
```

### 关键模块职责

- `src/postgres_doctor/sql/`：PostgreSQL 词法器与语句切分器，**零依赖**，是所有低误报的基础。
- `src/postgres_doctor/rules/`：按领域解耦的确定性检测模块——`lock_safety`（PG001–PG012）、`index_hygiene`（PG101–PG110）、`rls_security`（PG201–PG208）。
- `src/postgres_doctor/scoring.py`：递减权重（1.0/1.0/0.5/0.25/0.1）与每规则每文件封顶。
- `src/postgres_doctor/gitdiff.py`：`--diff` 增量门禁，只评 merge-base 之后变更的 SQL。
- `skills/SKILL.md`：让 Claude Code / Codex / Cursor 只修改被点名的语句，禁止发散重写历史迁移。

---

## 2. 已完成（0.2.0）

### P0：核心引擎（完成）

- [x] 自研 PostgreSQL 词法器替换正则：行/嵌套块注释、`'it''s'`、`E'..'`、`$$..$$`、`"Quoted"`、`::`/`->>` 运算符、位置追踪。
- [x] 括号感知的语句切分 + `BEGIN/COMMIT` 事务块追踪。
- [x] 33 条规则（15 锁表 + 10 查询 + 8 安全），含 `PG013`–`PG015`（同迁移回填、缺主键、`NOT VALID` 未校验）。
- [x] 0–100 评分：递减权重 + 规则封顶 + 确定性排序。
- [x] 终端彩排/JSON/Markdown/SARIF/GitHub 注解 五种输出。
- [x] 63 个单元测试，含每规则「正例触发 / 修复后静默」黄金语料。

### P1：PR 门禁（完成）

- [x] `--diff [base]`：merge-base + `--diff-filter=ACMRT` + 未跟踪 SQL。
- [x] ORM 目录识别：Prisma / Drizzle / Supabase / Alembic / Flyway / Rails / Liquibase。
- [x] 复合 GitHub Action：门禁 + 注解 + sticky PR 评论 + JSON artifact。
- [x] 3 OS × 3 Python 版本 CI 矩阵。
- [x] `explain-finding`：打印命中语句 + token 流，误报可自查。
- [x] 版本感知规则：`PG006` 仅 PG≤10 报全表重写，`PG011` 在 PG12+ 降级 warning。
- [x] `tools/generate_rules_doc.py` + 文档一致性测试（文档/README/CHANGELOG 与 `RuleMeta` 漂移即构建失败）。
- [x] `tools/pre_commit.py`：只拦 staged SQL 的 error。
- [x] 迁移 runner 事务边界识别（`runners.py`）：Flyway/Prisma/Supabase/Rails/Liquibase 默认按文件包事务，Goose/dbmate/Sqitch 逐语句，Alembic 读 `env.py`，Rails 读 `disable_ddl_transaction!`；`PG008` 据此决定是否报警。
- [x] `npx skills add` 跨 Agent 分发适配：`skills/SKILL.md` 单文件 + `docs/SKILL_DISTRIBUTION.md` + `.cursor/rules/`。
- [x] Action 在真实 PR 上的端到端验证：PR #1 先被拦成 48/100（含 sticky 评论），按建议修复后转绿 100/100 并合并。

---

## 3. 待办：P1 剩余

1. **Skill 分发**：把 `skills/SKILL.md` 打包成 `npx skills add youbilin/postgres-doctor` 可安装的形态，并补一份 Cursor `.cursor/rules` 与 Claude Code plugin 说明。
2. **Action 端到端**：用本仓库自己开一个 PR（故意提交 `CREATE INDEX` 缺 `CONCURRENTLY`），验证 CI 拦截 + Bot 评论 + Artifact 三步全绿。
3. ~~runner 事务边界探测~~ 已完成（`src/postgres_doctor/runners.py`，含向上 4 级查找与 Rails/Alembic 特例）。

## 4. P2 状态

- [x] 发布流水线：`release.yml` 构建 sdist/wheel → `twine check` → 干净 venv 安装并断言零运行期依赖 → PyPI（trusted publishing + token 回退 + skip-existing）。
- [x] 实测性能：wheel 安装后 `postgres-doctor scan .` 中位 **0.155 s**（目标 < 3 s），零第三方包。
- [x] `docs/RULES.md` 生成器 + CI `--check`。
- [x] 仓库自带 `.pgdoctor.toml`（dogfooding）：`tests/test_config.py` 校验其值与内置默认一致、不静音任何规则、正负语料仍在扫描范围内，并断言 CLI 默认会读到它。
- [ ] **PyPI 实际发布 `0.3.0`**：需要仓库 Secrets 里配置 `PYPI_API_TOKEN`（或启用 trusted publisher），然后在 Actions 里跑 `Release` workflow。本地 `python -m build` 与安装验证已通过。
- [ ] **可选 `--ast` 后端**：接入 `sqlglot` 做表达式级校验（如 `PG106` 的隐式 cast 判定），默认仍走零依赖词法层。`pyproject.toml` 的 `[ast]` extra 已预留。
- [ ] **Demo GIF**：左侧 Agent 写出锁表迁移 25/100 FAIL，右侧 Skill 修复后 100/100 PASS，用于 README 首屏。
- [ ] **规则扩展候选**（按社区票数排序）：
   - `PG016` 分区表 `ATTACH PARTITION` 未加约束排除
   - `PG017` `CREATE INDEX` 列顺序与查询谓词不匹配
   - `PG214` Supabase `auth.uid()` 策略缺少 `TO authenticated`
   - `PG215` `current_setting()` 未使用 `true` 第二参数（缺省值）

## 5. 高星增长点与差异化定位

- **极速垂直套利机会**：`react-doctor`（1.5 万★）已跑通“一条命令 + 0–100 体检分 + Agent Skill 自修复”的产品形态，而 React 之外的高频高危垂直栈近乎空白。
- **核心卖点**：
  1. **直击生产事故**：前端代码写丑只是页面卡；AI 写错一条 Postgres 迁移可以直接锁死线上订单表。Slogan：*"Your agent writes dangerous Postgres migrations. This catches them."*
  2. **不连线上库即可把关**：零凭证、零侵入，CI 里毫秒级跑完。
  3. **低误报是护城河**：自研词法器让注释/字符串/函数体不再误报，这是同类正则 linter 的致命伤。
- **推广切入**：README 首屏左右对照 GIF；投稿 `r/PostgreSQL`、`r/Backend`、`r/ClaudeCode`、`Show HN`、V2EX、`skills.sh`。

## 6. 技术难点与避坑指南

1. **正则误报——已解决**：词法层把所有非代码内容（注释、字符串、dollar quote）变成不透明 token；新增规则必须基于 `Statement`/`Token`，禁止再引入 `re.search` 于原始 SQL。
2. **AI 借修复名义大面积改写**：`skills/SKILL.md` 明确「已执行迁移不可变」；`--diff` 默认只评变更文件。后续可加 `--readonly-history` 把非本次变更的迁移降级为 info。
3. **PG 版本差异——已接入**：`PG006` 在 `target_version >= 11` 且常量为默认值时不再报警；`PG011` 在 12+ 降级。待做：`PG007` 按类型对（`varchar(n)` 加长、`numeric` 扩精度）判定是否真重写。
4. **单条语句 vs 整文件事务**：已由 `runners.py` 覆盖；未识别 runner 时保守报警并在报告头部标注 `transactions: unknown`。
5. **SQL 方言边界**：MySQL/TSQL 迁移不在范围内；`--dialect` 参数预留但暂不实现，避免半吊子支持。
