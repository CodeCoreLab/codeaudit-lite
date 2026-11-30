# CodeAudit Lite

纯前端代码审计组件。把代码拖进浏览器，即刻得到 P0-P3 四级分级的安全与质量报告。

**零依赖 · 零后端 · 零上传**。所有分析在浏览器内存中完成，无网络请求、无遥测，关闭页面即销毁数据。

- 版本：**1.2.0**
- 规则数：**37**（P0 19 / P1 6 / P2 8 / P3 4）
- 许可：MIT

---

## 1. 快速开始

### 方式一：直接打开（推荐）

解压后双击 `index.html`，用浏览器打开即可。不需要服务器、不需要构建、不需要联网。

### 方式二：本地静态服务

某些浏览器对 `file://` 下的文件夹拖拽有额外限制，若遇到拖不动目录的情况，起一个静态服务：

```bash
# Python 3（任意版本）
python3 -m http.server 8080

# 然后浏览器访问 http://127.0.0.1:8080/
```

### 文件清单

| 文件 | 说明 |
|---|---|
| `index.html` | 工具页面（含 UI 与交互） |
| `engine.js` | 审计引擎，可独立嵌入其他工程 |
| `rules-test.js` | 规则回归矩阵，改规则后必须跑 |
| `README.md` | 本文件 |
| `CHANGELOG.md` | 版本日志 |
| `LICENSE` | MIT 许可证 |
| `VERSION` | 版本号与构建信息 |
| `SHA256SUMS.txt` | 发行包校验和 |
| `skill/code-audit-and-fix/` | 审计方法论技能包（12 文件，见 §6） |

---

## 2. 使用

1. 拖入文件、多个文件，或整个文件夹到虚线区域（也可点击「选择文件 / 选择文件夹」）。
2. 等待读取完成，报告自动展开。
3. 先看健康评分与结论语：有 P0 先停下修；无 P0 按分级排期。
4. 点击严重度卡片可过滤对应级别；顶部搜索框支持按规则 ID、标题、文件路径、代码片段检索。
5. 点击「导出 Markdown」拿到可贴进 PR 或周报的报告。

**自动跳过**：`node_modules` / `.git` / `.svn` / `dist` / `build` / `vendor` / `__pycache__` / `.venv` / `venv` / `.idea` / `.vscode` 目录，以及二进制扩展名（图片、压缩包、可执行文件、字体、数据库文件等）。

**容量限制**：单文件 ≤ 2MB，单次最多 300 个文件。超出部分截断。

---

## 3. 分级语义

| 级别 | 含义 | 处置 |
|---|---|---|
| **P0 阻断** | 可利用缺陷 / 凭据泄露 | 修复前禁止合入 |
| **P1 严重** | 安全边界劣化 | 本迭代内修复 |
| **P2 建议** | 质量隐患 | 排期优化 |
| **P3 风格** | 卫生问题 | 顺手清理 |

健康评分 = `10 − 加权扣分 / max(1, 行数/2000)`，clamp 到 1–10。权重：P0 −2.5 / P1 −1.5 / P2 −0.5 / P3 −0.1。

---

## 4. 作为库使用

`engine.js` 与 UI 完全解耦，同时支持浏览器全局与 CommonJS。

### 浏览器

```html
<script src="engine.js"></script>
<script>
  const findings = CodeAudit.scanFile('config.yaml', fileText);
  // → [{ ruleId:'UNIV-03', severity:'P0', file:'config.yaml', line:12, excerpt:'…', fix:'…' }]

  const score = CodeAudit.healthScore(findings, lineCount);  // → 1..10
  const rules = CodeAudit.RULES;                            // → 37 条规则元数据
  console.log(CodeAudit.VERSION, CodeAudit.RULE_COUNT);      // → '1.1.0' 37
</script>
```

### Node / CommonJS

```js
const ca = require('./engine.js');
const findings = ca.scanFile('app.py', source);
```

### 接口

| 接口 | 签名 | 说明 |
|---|---|---|
| `scanFile` | `(name, src) → Finding[]` | 按扩展名识别语言，跑对应规则子集 |
| `healthScore` | `(findings, loc) → number` | 1–10 的健康评分 |
| `RULES` | `Rule[]` | 纯数据结构，可增删 |
| `VERSION` | `string` | 引擎版本 |
| `RULE_COUNT` | `number` | 规则条数 |
| `detectLang` | `(name) → string` | 扩展名到语言键的映射 |

`Finding` 结构：`{ ruleId, severity, title, fix, file, line, excerpt, raw }`。

---

## 5. 修改规则后必须回归

```bash
node rules-test.js
# 期望输出：结果: 全部通过（37 条规则 + 6 项边界）
```

退出码语义（三态，勿混淆）：

| 退出码 | 含义 |
|---|---|
| `0` | 全部通过 |
| `1` | 有规则违约（假阴性 / 假阳性），需检索规则或引擎 |
| `2` | 工具故障（engine.js 缺失、规则缺样本、脚本异常），验收结论不可信 |

**新增规则时请同步补两条样本**：一条「应命中」，一条「应豁免」。缺样本时脚本以退出码 2 拒绝运行，这是刻意设计——没有负样本的规则等同于没有约束。

### 规则的两个视图（改规则前必读）

引擎对每行维护两个视图：

- **cleaned 视图**：字符串内容被替换为等长空格。用于**结构性**规则（如 `eval(`、`shell=True`），避免把文档里的示例文字当代码。
- **raw 视图**：原始行。用于**依赖字面量内容**的规则（如 `getInstance("MD5")`、`setItem("token",…)`、`postMessage(x,"*")`）。

判定依赖字面量内容的规则必须显式标注 `rawView: true`。若漏标，规则会跑在字符串已被清空的视图上，导致**永久性漏报**——这是 v1.0.x 的真实缺陷，1.1.0 已修复并纳入回归矩阵。

---

## 6. 方法论技能包（skill/）

包内 `skill/code-audit-and-fix/` 是**与引擎配套但职责不同**的技能包，供支持 `SKILL.md` 约定的 agent 宿主加载。不加载它，工具照常能用。

### 6.1 两者分工

| | 引擎 `engine.js` | 技能 `skill/` |
|---|---|---|
| 管什么 | 扫出什么 | 怎么判级、怎么改、审到什么程度算够 |
| 形式 | 37 条正则规则，确定性输出 | 判据、流程、标签体系，需判断力 |
| 谁执行 | 浏览器 / Node | 人或 agent 按文档执行 |
| 可自动化 | 全自动 | 部分（§10.5 三张表划边界） |
| 规则数 | 37（可执行） | 40（含不可自动化的判据） |

**不要把两者当成同一套规则的不同写法**：引擎的 37 条与技能的 40 条不一一对应，交叉引用会造成「文档说该报代码没报」的误判。

### 6.2 技能内容

| 文件 | 说明 |
|---|---|
| `SKILL.md` | 入口：三阶段流程、档位判定、编号对照 |
| `references/workflow.md` | 执行流程、三态判定、发现者/验证者分离、指纹与覆盖终态 |
| `references/review-checklist.md` | 反合理化表、不报反清单、防假阳性三原则、七维清单 |
| `references/debt-and-rules.md` | 40 项语言规则库、impact 校准锚点、DICE/ROI |
| `references/fix-taxonomy.md` | 24 标签 × 10 动词、自动修复边界 |
| `references/dependency-arch.md` | 依赖审查、架构评审、ADR |
| `references/output-template.md` | 报告模板 |
| `references/ops-audit.md` | 运维脚本审计模式 |
| `references/regression-cases.md` | 11 组 agent 行为验收案例 |
| `references/regression-check-v420.py` | 机检脚本（42 项 + 6 项自检） |
| `references/B-硬门禁-以下四条不许省-省了必犯错.md` | 硬门禁 |
| `references/archive/CHANGELOG.md` | 技能版本沿革 |

### 6.3 技能自检

```bash
cd skill/code-audit-and-fix
python references/regression-check-v420.py .                    # 42 项，期望 exit 0
python references/regression-check-v420.py --selftest-check .   # 6 项自检，期望 exit 0
```

退出码三态：`0` 全过 · `1` 内容违约 · `2` 工具故障（未执行断言，结论不可信）。

---

## 7. 已知限制

- **静态规则，非 SAST 替代品**：只覆盖已知模式，不做 AST 分析与数据流追踪，不能替代人工审查与渗透测试。
- **单行正则**：跨行书写的问题（多行 SQL 拼接、长链式调用）不命中。
- **编码单一**：仅按 UTF-8 解码非二进制文件，GBK / Big5 源码会乱码导致失配。
- **容量上限**：单文件 2MB、单次 300 文件，超出静默截断。
- **占位符去伪偏保守**：宁可报也不放过真凭据，因此偶有示例值被报出。

---

## 8. 使用注意事项

- **P0 命中先轮换再修代码**：凭据一旦落盘即视为已泄露，仅删除无法挽回历史。
- **P0 清零是合入底线，不是安全承诺**：通过只代表未命中本规则库。
- **勿用它审计涉密代码**：本地分析不改变合规红线，审计范围应遵守所在组织的密级规定。
- **建议纳入提交前自检**：PR 前跑一遍，凭据误提交在源头拦截成本最低。
- **规则可按团队规范增删**：`RULES` 是纯数据结构，改动后请重跑回归矩阵。

---

## 9. MIT License

见 `LICENSE`。允许商用、修改、再分发，需保留版权声明。软件按「现状」提供，不附带任何担保。
