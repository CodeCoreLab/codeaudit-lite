# 构建与发布

一条命令完成「同步 → 校验和 → 打包 → 验收」，部署另加开关。

```bash
python build.py                    # 构建 + 验收（不部署）
python build.py --deploy           # 构建 + 验收 + 上传 + 逐层核对
python build.py --check            # 只验收，不写任何文件
python build.py --version 1.2.1    # 改版本号后构建
python build.py --portable         # 另打可移植开发包
```

退出码三态：`0` 全过 · `1` 有验收失败 · `2` 工具故障（未执行断言，结论不可信）。

---

## CI 门禁

| 层 | 位置 | 触发 |
|---|---|---|
| 本地 | `.githooks/pre-commit`（`git config core.hooksPath .githooks`） | 每次 commit，跑 `--check` |
| 远端 | `.gitea/workflows/build-check.yaml` | push / PR，runner 跑 `python3 build.py --check` |

钩子路径存在 git config 里，**克隆后要重设**：`git config core.hooksPath .githooks`。
跳过门禁：`git commit --no-verify`（仅限明确「先提交后修」场景）。

---

## 部署目标（环境变量，不入库）

仓库内零内网地址。部署需三个变量，本机放 `deploy.local.env`（已 gitignore）：

```bash
DEPLOY_HOST=root@<host>
DEPLOY_PATH=opt/<path>/code-audit    # 故意不带开头斜杠，见下
SITE_URL=https://<site>/<base>
set -a; source deploy.local.env; set +a
python build.py --deploy
```

⚠️ **`DEPLOY_PATH` 不能写 `/opt/...`**：MSYS 在 `source` 时会把 `/opt/...`
求值成本地 Windows 路径（实测污染为 `C:/Users/.../PortableGit/opt/...`）。
这发生在 shell 层，`MSYS_NO_PATHCONV` 管不到。env 文件写不带斜杠的路径，
脚本端归一化补 `/`。subprocess 直调 scp/ssh 本身不受转换影响（实测）。

---

## 为什么要有这个脚本

2026-11-30 一次手工上传出了事故：四步流程（`cp` → 算校验和 → 打 zip → `scp`）全靠手敲，`scp` 源写的是 `assets/x.zip`，远端却落到上一级目录。事后 `md5sum` 比对时**两侧各自读到自己的同名文件**，于是「校验一致」——但页面引用 `assets/` 拿到的是旧包，页面内置的 HEAD 自检失败，下载按钮静默降级成灰显不可点。

事故的两个特征决定了脚本该断言什么：

| 事故特征 | 对应断言 |
|---|---|
| 路径错位但 MD5 相同 | 部署后**按完整相对路径**逐层核对，不接受按文件名匹配 |
| 校验通过仍拿到旧包 | 部署后再打一次 HTTP，直接请求**页面实际引用的路径** |
| 包旧页面新（或反之） | 断言 zip 内 `index.html` 与 `dist/index.html` 逐字节一致 |

---

## 验收清单

| 项 | 判据 |
|---|---|
| 校验和自洽 | 19 项逐条重算，且 `SHA256SUMS.txt` 必须是 LF |
| 包页一致 | zip 内 `index.html` == `dist/index.html` |
| 版本三处一致 | `VERSION` 首行 / 页面文案 / 压缩包文件名 |
| 脱敏 | `tools/desensitize-check.py`（含 `skill/`，19 文件） |
| 引擎回归 | `node src/rules-test.js`（37 规则 + 6 边界） |
| 页面冒烟 | `node tools/page-smoke.js` |
| 技能回归 | 包内 `regression-check-v420.py`（58 项） |
| 技能自检 | 同上 `--selftest-check`（6 项） |
| 部署逐层核对 | 完整相对路径比对 MD5（`--deploy`） |
| HTTP 复核 | 请求页面 + 页面引用的 zip 路径，均须 200（`--deploy`） |

---

## 目录约定

```
src/                            源文件（唯一手改入口）
skill-src/code-audit-and-fix/   技能源 vendored 副本（构建时打入包内）
dist/                           构建产物
dist/pkg/                       打包内容（src 副本 + skill/）
dist/assets/                    发布包 + 可移植开发包
tools/                          验收脚本与截图工具
build.py                        构建流水线
BUILD.md                        本文件
```

**可移植包**（`--portable`）与发布包的区别：发布包给使用者（解压双击
`index.html`），可移植包给接手开发者（含 `src/`、`skill-src/`、`tools/`、
`build.py`，解压后 `python build.py --check` 即可复现全部验收）。
可移植性由验收项保证：源码/工具/技能源内禁 Windows 用户路径、内网 IP、
内部域名、SSH 目标；变更日志描述历史状态的 `~/.workbuddy/` 字样与
`root@<host>` 占位符在白名单内。

**技能源更新**：`skill-src/` 是上游技能目录的 vendored 副本。技能改了，
先把上游 `python references/regression-check-v420.py .` 跑通，再把改动
复制进 `skill-src/`（或用 `SKILL_SRC=<上游路径> python build.py` 临时覆盖），
最后跑本脚本——构建验收会再验一遍。

`dist/` 进版本控制，理由是保留「线上跑的是哪个包」的可回溯性。`dist/` 里除
`dist/assets/` 外都是 `src/` 的副本，看着冗余，但一旦出问题，需要能直接比对
「git 里这个包」与「线上那个包」是否同一个字节。

---

## 可复现构建

zip 条目时间戳固定为 1980-01-01、权限固定 0644。默认 zip 会写文件 mtime，而 `copy2` 每次同步都刷新 mtime，同样的内容会产生不同字节——git 里天天显示「发布包被改」却查不出改了什么。

已验证：`touch` 改动源文件 mtime 后重跑，产物字节完全一致。

---

## 技能源

构建默认用仓库内 `skill-src/code-audit-and-fix/`（vendored 副本，可移植）。
上游覆盖：

```bash
SKILL_SRC=/path/to/code-audit-and-fix python build.py
```

同步时跳过 `.snapshot*` 与 `__pycache__`。技能改了要先在上游跑通
`python references/regression-check-v420.py .`，再跑本脚本——构建验收会重跑一次，
但早失败比晚失败省时间。

---

## 已知限制

- **部署依赖 SSH 免密**：`--deploy` 假定 `root@<host>` 可直连，未做重试。
- **不改技能版本号**：脚本同步技能文件，但不写技能的 `version` 字段——技能升版要在技能源改。
- **HTTP 复核不校验内容**：只看 200 与字节数，不比对远端内容哈希（远端已由逐层核对覆盖）。
- **CI 门禁是「验收」不是「构建」**：runner 只跑 `--check`（不写文件、不部署），
  构建与部署仍由人触发——发布是决策，不自动化。
