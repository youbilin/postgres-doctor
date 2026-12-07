# Postgres Doctor 开发实施路线图（ROADMAP）

## 1. 核心架构与数据流转

Postgres Doctor 采用 **“零库连接静态扫描 + 0–100 体检分门禁 + Agent 最小变更闭环”** 架构：

```text
[SQL 迁移文件 / ORM 模型 / PR Git Diff]
                 │
                 ▼
  ┌──────────────────────────────────┐
  │ 1. 文件与增量发现层 (scanner.py)  │  按目录递归或 --diff 仅提取变更文件
  └──────────────┬───────────────────┘
                 │
                 ▼
  ┌──────────────────────────────────┐
  │ 2. SQL AST 解析 & 规则引擎 (rules/)│  PG0xx 锁表风险 / PG1xx 索引规范 / PG2xx RLS 安全
  └──────────────┬───────────────────┘
                 │
                 ▼
  ┌──────────────────────────────────┐
  │ 3. 0–100 体检分与 CLI/JSON 报告   │  score < --min-score 时返回 exit code 1 拦截 CI/PR
  └──────────────┬───────────────────┘
                 │
                 ▼ (当接入 Agent Skill 时)
  [Coding Agent 按 JSON 报错定点修补] ──▶ 重新执行 postgres-doctor scan ──▶ 达标放行
```

### 关键模块职责
- **`src/postgres_doctor/scanner.py`**：负责文件遍历（后续接入 `git diff` 增量模式）、触发规则集并汇总扣分得出 `0–100` 健康分。
- **`src/postgres_doctor/rules/`**：按领域解耦的确定性检测模块——`lock_safety`（生产锁表）、`index_hygiene`（索引与查询反模式）、`rls_security`（行级权限与注入隐患）。
- **`skills/SKILL.md`**：让 Claude Code / Codex / Cursor 在完成诊断后只修改被点名的语句，避免发散重写无关历史迁移。

---

## 2. 分阶段实施计划

### P0：最小可用 MVP（Week 1，核心 AST 与 15 条高危规则）
- **具体任务**：
  1. 引入真 SQL 解析器（`pglast` 或 `sqlglot` Postgres 方言）替换早期轻量正则，消除注释、字符串字面量与多行语句引起的误报。
  2. 扩展至 15 条生产高危规则：无 `CONCURRENTLY` 建索引、未设置 `lock_timeout` 的 `ALTER TABLE`、外键缺少索引、高危 `DROP COLUMN`/`TRUNCATE`、危险 `ALTER TYPE`、`SELECT *`、多租户表未开 RLS、事务块内运行 `CONCURRENTLY` 等。
  3. 完善 `--format json` 与终端彩色体检徽章输出，支持通过 `uvx postgres-doctor` 一行运行。
- **验收标准**：
  - 在 20 个真实开源项目的 SQL 迁移目录与 10 个人工构造的反模式测试集上实现零崩溃、核心高危规则 100% 检出且误报率 `< 5%`。

### P1：核心亮点（Week 2，PR 增量门禁与 ORM 识别）
- **具体任务**：
  1. 实现 `--diff [base-branch]`：仅对当前 PR 新增或修改的迁移文件计分，避免老旧历史迁移包袱阻断新开发。
  2. 自动识别常见迁移目录与 ORM 产物（Alembic、Prisma `prisma/migrations`、Drizzle、Supabase `supabase/migrations`、Flyway）。
  3. 提供官方 GitHub Action 模板与 PR 评论 Bot 模板，自动在 PR 下贴出 `Postgres Health Score: 92/100` 徽章与修复建议。
  4. 完善 `skills/SKILL.md` 并适配 `npx skills add` 跨 Agent 分发。
- **验收标准**：
  - 在示例 GitHub PR 中提交一条不带 `CONCURRENTLY` 的索引迁移，CI 自动拦截并由 Agent 依据 JSON 输出单轮自动修至 `100/100`。

### P2：完善与发布（Week 3+，配置化与生态扩展）
- **具体任务**：
  1. 支持 `.pgdoctor.toml` 自定义忽略规则、指定目标 PostgreSQL 版本（如 PG11+ vs PG16 行为差异）与团队分数红线。
  2. 提供可选只读 `--explain` 模式：仅当用户显式传入本地开发库 DSN 时，对静态查询追加 `EXPLAIN` 索引命中验证（默认保持 100% 离线）。
  3. 录制“15 秒拦截生产锁表事故 + Agent 自动修复”终端 GIF，面向全网冲榜发布。
- **验收标准**：
  - PyPI 发布 `0.1.x` 正式包，实测 `uvx postgres-doctor scan .` 在 macOS/Linux/Windows 均在 3 秒内返回体检结果。

---

## 3. 高星增长点与差异化定位

- **极速垂直套利机会**：`millionco/react-doctor`（1.51 万★）已经跑通“一条命令 + 0–100 体检分 + Agent Skill 自修复”的高转化产品形态，但 React 之外的高频高危垂直栈近乎空白（`rust-doctor` 仅 25★、`docker-doctor` 仅 3★）。
- **核心差异化卖点**：
  1. **直击生产事故痛点**：前端代码写丑了只是页面卡，AI 写错一条 Postgres 迁移可以直接锁死线上订单表。Slogan 极具抓人眼球张力：*"Your agent writes dangerous Postgres migrations. This catches them."*
  2. **无需连接线上数据库即可把关**：零凭证、零侵入，CI 里毫秒级跑完。
  3. **天然兼容 `react-doctor` 用户习惯**：同样支持 0–100 健康分、PR Diff 门禁与 Skill 一键安装。
- **Demo 展示策略与推广切入**：
  - README 首屏用左右对照 GIF：左边 Agent 刚写完一段会锁表的迁移（健康分 35/100 FAIL），右边运行 Skill 后自动补全 `CONCURRENTLY` 与两步 `NOT NULL` 迁移（健康分 100/100 PASS）。
  - 重点投稿 `r/PostgreSQL`、`r/Backend`、`r/ClaudeCode`、`Show HN`、V2EX 与 `skills.sh`。

---

## 4. 技术难点与避坑指南

1. **正则表达式误报率极高**：
   - *风险*：SQL 注释（`-- CREATE INDEX ...`）、跨多行缩进语句、引号内字符串会让简单正则频繁误报或漏报。
   - *对策*：脚手架之后的第一优先级（P0）即切换为 `pglast`（libpg_query 官方绑定）或 `sqlglot` AST 解析，彻底按语法树节点判断。
2. **严防 Agent 借修复名义大面积破坏历史迁移**：
   - *风险*：调研显示部分工程实践中让 AI 一键修全库曾产出 9,000+ 行大规模 PR 并导致严重回归；而数据库**历史已执行迁移文件绝对禁止回头修改**。
   - *对策*：默认将历史迁移（或未在 `--diff` 中变更的早期时间戳文件）设为只读/仅警告不阻断，明确告知 Agent 只能修改本次新增未应用的迁移文件。
3. **区分 PostgreSQL 版本特性差异**：
   - *风险*：`ALTER TABLE ... ADD COLUMN ... DEFAULT ... NOT NULL` 在 PG 10 及以前会全表重写锁表，但从 **PG 11 开始**对常量 `DEFAULT` 已支持秒级元数据操作。
   - *对策*：保留 `PG_DOCTOR_TARGET_VERSION` 配置项（默认 `16`），针对有常量默认值的场景按目标 PG 版本精准分级判定，避免“假警报”消耗开发者信任。
