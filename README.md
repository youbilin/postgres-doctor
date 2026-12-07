# postgres-doctor

> **Your agent writes dangerous Postgres migrations. This catches them.**
> 面向 AI 编程时代的 PostgreSQL 迁移与 SQL 确定性体检 CLI + Agent Skill：一条命令给出 0–100 健康分，精准拦截锁表迁移、缺失索引与行级安全（RLS）漏洞。

## 一句话定位

复刻 `millionco/react-doctor`（1.51 万★）的“一条命令 + 0–100 体检分 + Agent 技能闭环”高转化范式，专门为 PostgreSQL 迁移脚本与 SQL 查询提供纯离线静态体检、PR 增量门禁与 AI 自修复闭环。

## 解决的痛点

1. **AI 写的 SQL 与迁移“看似能跑实则暗藏事故”**：Coding Agent 在开发库跑通 `CREATE INDEX` 或 `ALTER TABLE ADD COLUMN ... NOT NULL` 后直接提交，一上生产大表就引发长时间写入锁表。
2. **N+1 查询、缺索引与多租户 RLS 遗漏**：垂直数据库后端的静态防呆护栏严重缺失——React 生态已有万星 `react-doctor`，而数据库与后端垂直栈尚处于近乎空白的蓝海阶段。
3. **防止 AI 借“修 Bug”名义大面积改写正常代码**：通过结构化 JSON 报错与 PR 增量 `--diff` 门禁，把 Agent 修复动作严格限定在被点名的行。

## 技术选型理由

- **Python 3.11+（零外部依赖骨架，后续接 `sqlglot` / `pglast` 真 AST）**：
  - 兼容 `uvx postgres-doctor` 零环境污染一行命令即跑体验，贴合后端与数据工程师主流环境。
  - MVP 骨架仅用 Python 标准库即可立即运行；P0/P1 阶段通过可选 `[ast]` 扩展引入真 PostgreSQL 解析器，大幅压低正则误报率。
  - 配套精简 `skills/SKILL.md` 实现“扫描 -> 仅修报错行 -> 复测达标”的确定性闭环。

## 目录结构说明

```text
postgres-doctor/
├── .env.example                       # 最低及格分、输出格式、目标 PG 版本与 Diff 基准配置
├── .gitignore                         # 忽略 Python 缓存、虚拟环境与构建产物
├── pyproject.toml                     # PEP 621 项目元数据、uvx CLI 入口与可选 AST 依赖
├── README.md                          # 项目定位、痛点、技术选型与本地运行说明
├── ROADMAP.md                         # 核心架构、P0/P1/P2 计划、高星增长点与避坑指南
├── docs/
│   ├── ARCHITECTURE.md                # 扫描发现、规则引擎、0-100 评分与 Skill 闭环架构
│   └── PRIVACY.md                     # 纯离线静态分析、不连生产库与零遥测声明
├── skills/
│   └── SKILL.md                       # 配套 Agent 闭环自修复技能规范
├── src/
│   └── postgres_doctor/
│       ├── __init__.py                # 包版本与 scan_path 导出
│       ├── __main__.py                # python -m postgres_doctor 入口
│       ├── cli.py                     # argparse CLI（scan / --format / --min-score / --diff）
│       ├── models.py                  # Finding 与 DiagnosisReport 数据模型
│       ├── scanner.py                 # .sql 文件发现与 0-100 健康分计算器
│       └── rules/
│           ├── __init__.py            # 内置规则注册表
│           ├── lock_safety.py         # 锁表迁移检查（PG001 缺 CONCURRENTLY / PG002 NOT NULL）
│           ├── index_hygiene.py       # 查询与索引卫生检查（PG101 SELECT *）
│           └── rls_security.py        # 多租户行级安全检查（PG201 缺 ENABLE RLS）
└── tests/
    ├── test_scanner.py                # 危险迁移检出与安全迁移 100 分测试
    └── fixtures/
        └── unsafe_migration.sql       # 模拟 AI 生成的锁表/缺 RLS 测试夹具
```

## 本地启动与验证

环境要求：**Python >= 3.11**（无需 `pip install`，标准库即可直接运行当前脚手架）。

```powershell
# PowerShell 示例
cd postgres-doctor
$env:PYTHONPATH = "src"

# 1. 查看 CLI 帮助
python -m postgres_doctor --help

# 2. 扫描示例危险迁移文件（允许低于 80 分仅作查看演示）
python -m postgres_doctor scan tests/fixtures/unsafe_migration.sql --min-score 0

# 3. 运行单元测试
python -m unittest discover -s tests -v
```

```bash
# macOS / Linux (Bash/Zsh) 等效命令
cd postgres-doctor
PYTHONPATH=src python -m postgres_doctor scan tests/fixtures/unsafe_migration.sql --min-score 0
PYTHONPATH=src python -m unittest discover -s tests -v
```
