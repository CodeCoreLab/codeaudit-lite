#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CodeAudit Lite 构建流水线 —— 把手工四步固化成一条命令。

原手工流程（2026-11-30 事故来源）：
    cp src/* dist/ -> 算 SHA256SUMS -> python 打 zip -> scp 上传
三步都是手敲，其中 scp 源路径写 `assets/x.zip` 而远端落到上一级，MD5 比对
两侧各自读到同名文件于是「校验一致」，页面却拿到旧包、下载按钮降级灰显。

现在：一条命令完成「同步 -> 校验和 -> 打包 -> 自检」，部署单独开关。

用法：
    python build.py                # 构建 + 自检（不部署）
    python build.py --deploy       # 构建 + 自检 + 上传 + 逐层核对
    python build.py --check        # 只跑验收，不写任何文件
    python build.py --version 1.2.1  # 改版本号后构建（自动同步 4 处）
    python build.py --portable     # 另打可移植开发包

部署目标用环境变量给（仓库内不落内网地址）：
    DEPLOY_HOST=root@<host> DEPLOY_PATH=/srv/www/code-audit python build.py --deploy
    SITE_URL=https://<site>/<path>   # HTTP 复核的基址，--deploy 时用

退出码：0=全部通过 1=验收失败 2=工具故障
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
DIST = ROOT / "dist"
PKG = DIST / "pkg"
ASSETS = DIST / "assets"
# 技能源优先用仓库内 vendored 副本（可移植），本机技能目录只作上游覆盖
SKILL_SRC = Path(os.environ.get(
    "SKILL_SRC", ROOT / "skill-src" / "code-audit-and-fix"))
DEPLOY_HOST = os.environ.get("DEPLOY_HOST", "")
# 远端路径允许不带开头斜杠：MSYS 在 source env 文件时会把 `/opt/...` 求值成
# 本地 Windows 路径（实测污染），脚本端归一化为绝对路径
_dp = os.environ.get("DEPLOY_PATH", "").replace("\\", "/").lstrip("/")
DEPLOY_PATH = "/" + _dp.rstrip("/") if _dp else ""
# SITE_URL 只作 --deploy 后的 HTTP 复核基址；留空则跳过该层并提示
SITE_URL = os.environ.get("SITE_URL", "")

# 源文件：从 src 直接同步到 dist 与 dist/pkg
SRC_FILES = ["index.html", "engine.js", "rules-test.js", "README.md",
             "CHANGELOG.md", "LICENSE", "VERSION"]
# 构建产物里的目录条目（zip 用）
PKG_DIR = "CodeAudit-Lite-{ver}"

FAILS: list[str] = []
ERRORS: list[str] = []


def ok(msg: str) -> None:
    print(f"  PASS  {msg}")


def fail(msg: str) -> None:
    print(f"  FAIL  {msg}")
    FAILS.append(msg)


def error(msg: str) -> None:
    print(f"  ERROR {msg}")
    ERRORS.append(msg)


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def read_version() -> str:
    """版本号唯一真源 = src/VERSION 首行。"""
    first = (SRC / "VERSION").read_text(encoding="utf-8").splitlines()[0].strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", first):
        error(f"src/VERSION 首行不是合法版本号：{first!r}")
        return ""
    return first


def sync_skill() -> int:
    """把技能源目录同步进 dist/pkg/skill/，跳过快照与缓存。"""
    if not SKILL_SRC.is_dir():
        error(f"技能源目录不存在：{SKILL_SRC}")
        return 0
    dst = PKG / "skill" / "code-audit-and-fix"
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    n = 0
    for p in sorted(SKILL_SRC.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(SKILL_SRC)
        if any(x.startswith(".snapshot") or x == "__pycache__" for x in rel.parts):
            continue
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, out)
        n += 1
    return n


def write_checksums() -> int:
    """重算 dist/pkg/SHA256SUMS.txt，强制 LF。

    Windows 上 Path.write_text 会把 \n 转成 \r\n，导致 sha256sum -c 报
    "No such file or directory"。这是 2026-11-30 实际踩到的坑。
    """
    lines = []
    for p in sorted(PKG.rglob("*")):
        if not p.is_file() or p.name == "SHA256SUMS.txt":
            continue
        lines.append(f"{sha256(p)} *{p.relative_to(PKG).as_posix()}")
    target = PKG / "SHA256SUMS.txt"
    with open(target, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    shutil.copy2(target, DIST / "SHA256SUMS.txt")
    return len(lines)


def build_zip(ver: str) -> Path:
    """打包，条目时间戳固定，保证可复现。

    默认 zip 会写文件 mtime，而每次同步都刷新 mtime -> 同样的内容产生不同的
    zip 字节 -> git 里天天显示「发布包被改」却查不出改了什么。
    这里统一钉到 SOURCE_DATE_EPOCH（ZipInfo 强制 1980 年起，故下限 1980-01-01）。
    """
    ASSETS.mkdir(parents=True, exist_ok=True)
    for old in ASSETS.glob("CodeAudit-Lite-*.zip"):
        old.unlink()
    out = ASSETS / f"CodeAudit-Lite-{ver}.zip"
    stamp = (1980, 1, 1, 0, 0, 0)   # 固定时间戳，换取字节级可复现
    files = sorted(p for p in PKG.rglob("*") if p.is_file())
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for p in files:
            zi = zipfile.ZipInfo(
                PKG_DIR.format(ver=ver) + "/" + p.relative_to(PKG).as_posix(),
                date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16      # 权限也固定，避免 umask 影响
            z.writestr(zi, p.read_bytes())
    return out


def bump_version(new: str) -> None:
    """改版本号：src/VERSION + src/index.html 的 4 类出现处一起改。

    漏改任一处的后果是页面显示与包名不一致，而这种不一致不会有任何报错。
    """
    if not re.fullmatch(r"\d+\.\d+\.\d+", new):
        error(f"版本号格式非法：{new}")
        return
    old = read_version()
    vfile = SRC / "VERSION"
    vfile.write_text(vfile.read_text(encoding="utf-8").replace(old, new, 1),
                     encoding="utf-8")
    idx = SRC / "index.html"
    t = idx.read_text(encoding="utf-8")
    for a, b in [(f"v{old}", f"v{new}"),
                 (f"CodeAudit-Lite-{old}.zip", f"CodeAudit-Lite-{new}.zip"),
                 (f"<dt>版本</dt><dd>{old}</dd>", f"<dt>版本</dt><dd>{new}</dd>")]:
        t = t.replace(a, b)
    idx.write_text(t, encoding="utf-8")
    print(f"版本 {old} -> {new}（VERSION + index.html 三类出现处）")


# ---------------- 验收 ----------------

def check_sums() -> None:
    """包内校验和必须能自校验通过。"""
    sums = PKG / "SHA256SUMS.txt"
    if not sums.exists():
        error("dist/pkg/SHA256SUMS.txt 缺失")
        return
    raw = sums.read_bytes()
    if b"\r" in raw:
        fail("SHA256SUMS.txt 含 CRLF（sha256sum 会读不到文件）")
        return
    bad, total = [], 0
    for line in raw.decode("utf-8").splitlines():
        if "*" not in line:
            continue
        expect, rel = line.split("*", 1)
        expect = expect.strip()   # 格式是 "hash *rel"，split 后哈希带尾随空格
        target = PKG / rel
        total += 1
        if not target.exists():
            bad.append(f"{rel}（缺失）")
        elif sha256(target) != expect:
            bad.append(f"{rel}（内容不符）")
    if bad:
        fail(f"校验和异常 {len(bad)}/{total} 项：{bad[:3]}")
    else:
        ok(f"包内 {total} 项校验和自洽")


def check_zip_consistency(ver: str) -> None:
    """zip 内 index.html 必须与 dist/index.html 逐字节一致。

    这条断言防的是「包和页面各改一半」——事故当天正是包是旧的、页面是新的。
    """
    z = ASSETS / f"CodeAudit-Lite-{ver}.zip"
    if not z.exists():
        error(f"压缩包不存在：{z.name}")
        return
    with zipfile.ZipFile(z) as zf:
        if zf.testzip() is not None:
            fail("zip 完整性校验失败")
            return
        inner = PKG_DIR.format(ver=ver) + "/index.html"
        a = hashlib.sha256(zf.read(inner)).hexdigest()
    b = sha256(DIST / "index.html")
    if a != b:
        fail(f"包内 index.html 与 dist/ 不一致：{a[:12]} != {b[:12]}")
    else:
        ok(f"包内 index.html 与 dist/ 逐字节一致（{a[:12]}）")


def check_versions(ver: str) -> None:
    """版本号三处一致：VERSION 首行 / 页面标题按钮 / 压缩包名。"""
    idx = (DIST / "index.html").read_text(encoding="utf-8")
    checks = [
        (f"v{ver}" in idx, f"页面含 v{ver}"),
        (f"CodeAudit-Lite-{ver}.zip" in idx, f"页面引用 {ver} 压缩包名"),
        ((ASSETS / f"CodeAudit-Lite-{ver}.zip").exists(), f"压缩包文件存在"),
    ]
    stray = sorted(set(re.findall(r"CodeAudit-Lite-(\d+\.\d+\.\d+)\.zip", idx)) - {ver})
    if stray:
        fail(f"页面仍引用其他版本包名：{stray}")
    for good, msg in checks:
        ok(msg) if good else fail(msg)


def run_sub(cmd: list[str], cwd: Path, label: str) -> None:
    """跑子进程验收脚本，非 0 即失败。"""
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=180, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        error(f"{label}：解释器不存在 {cmd[0]}")
        return
    except subprocess.TimeoutExpired:
        error(f"{label}：超时")
        return
    tail = [l for l in (r.stdout or "").strip().splitlines() if l.strip()][-1:]
    if r.returncode == 0:
        ok(f"{label}：{tail[0] if tail else '通过'}")
    elif r.returncode == 2:
        error(f"{label}：工具故障（exit 2）{tail[0] if tail else ''}")
    else:
        fail(f"{label}：{tail[0] if tail else '失败'}".strip())


def check_portability() -> None:
    """可移植性扫描：源码与工具内不得有本机专属路径/地址。

    白名单只放两类：
    - `~/.workbuddy/` 出现在变更日志里描述「原状态」（历史事实，删了失真）
    - `root@<host>` 这类尖括号占位符（本身就是脱敏形式）
    """
    pats = [
        ("Windows用户路径", re.compile(r"[CD]:[\\/]+Users[\\/]+\w+")),
        ("workbuddy目录", re.compile(r"WorkBuddy[\\/]20\d\d")),
        ("内网IP", re.compile(r"\b10\.\d+\.\d+\.\d+\b")),
        ("内部域名", re.compile(r"\.gf\.com\.cn")),
        ("SSH目标", re.compile(r"root@\d")),
    ]
    allow = [
        re.compile(r"~/.workbuddy"),          # 日志里描述原状态
        re.compile(r"root@<host>"),           # 占位符
    ]
    hits = []
    for base in (SRC, ROOT / "tools", ROOT / "skill-src", ROOT / ".gitea"):
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.suffix not in {".py", ".md", ".js",
                                                   ".html", ".yaml", ".yml"}:
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8",
                                                 errors="replace").splitlines(), 1):
                if any(a.search(line) for a in allow):
                    continue
                for name, pat in pats:
                    if pat.search(line):
                        hits.append(f"{p.relative_to(ROOT).as_posix()}:{i} {name}")
    if hits:
        fail(f"可移植性违规 {len(hits)} 处：{hits[:4]}")
    else:
        ok("可移植性：源码/工具/技能源无本机专属路径")


def check_all(ver: str) -> None:
    print("\n[验收]")
    check_sums()
    check_zip_consistency(ver)
    check_versions(ver)
    check_portability()
    run_sub([sys.executable, "tools/desensitize-check.py", "dist/pkg"], ROOT,
            "脱敏（含 skill）")
    run_sub(["node", "src/rules-test.js"], ROOT, "引擎回归")
    run_sub(["node", "tools/page-smoke.js"], ROOT, "页面冒烟")
    skill = PKG / "skill" / "code-audit-and-fix"
    if (skill / "references" / "regression-check-v420.py").exists():
        run_sub([sys.executable, "references/regression-check-v420.py", "."],
                skill, "技能回归")
        run_sub([sys.executable, "references/regression-check-v420.py",
                 "--selftest-check", "."], skill, "技能自检")
    else:
        error("包内缺少技能回归脚本")


# ---------------- 部署 ----------------

def deploy(ver: str) -> None:
    print("\n[部署]")
    if not DEPLOY_HOST or not DEPLOY_PATH:
        error("DEPLOY_HOST / DEPLOY_PATH 未设置（可移植仓库默认不带部署目标）；"
              "示例：DEPLOY_HOST=root@<host> DEPLOY_PATH=/srv/www/code-audit "
              "SITE_URL=https://<site> python build.py --deploy")
        return
    targets = [("index.html", f"{DEPLOY_PATH}/index.html"),
               (f"assets/CodeAudit-Lite-{ver}.zip",
                f"{DEPLOY_PATH}/assets/CodeAudit-Lite-{ver}.zip")]
    for rel, remote in targets:
        local = DIST / rel
        if not local.exists():
            error(f"待上传文件不存在：{rel}")
            return
        # MSYS_NO_PATHCONV：Git Bash 会把 `host:/opt/...` 的远端路径当本地盘符
        # 路径转换（实测：scp 报 dest open "C:/Users/.../opt/..."）。subprocess
        # 直调 scp 同样受 MSYS 环境变量影响，必须显式关掉。
        env = dict(os.environ, MSYS_NO_PATHCONV="1", MSYS2_ARG_CONV_EXCL="*")
        r = subprocess.run(
            ["scp", "-o", "StrictHostKeyChecking=no", "-o", "ControlMaster=no",
             "-o", "ConnectTimeout=15", str(local), f"{DEPLOY_HOST}:{remote}"],
            capture_output=True, text=True, env=env)
        if r.returncode != 0:
            error(f"scp 失败 {rel}：{r.stderr.strip()[:160]}")
            return
        ok(f"上传 {rel}")

    # 逐层核对：必须比完整相对路径，不能只比文件名——事故根因就在这里
    print("\n[逐层核对] 逐条按完整相对路径比对 MD5，不接受按文件名匹配")
    for rel, remote in targets:
        local_md5 = md5(DIST / rel)
        env = dict(os.environ, MSYS_NO_PATHCONV="1", MSYS2_ARG_CONV_EXCL="*")
        r = subprocess.run(
            ["ssh", "-o", "StrictHostKeyChecking=no", "-o", "ControlMaster=no",
             "-o", "ConnectTimeout=15", DEPLOY_HOST, f"md5sum {remote}"],
            capture_output=True, text=True, env=env)
        if r.returncode != 0:
            error(f"远端 md5sum 失败 {remote}")
            continue
        remote_md5 = r.stdout.strip().split()[0] if r.stdout.strip() else ""
        if local_md5 == remote_md5:
            ok(f"{rel}  {local_md5}")
        else:
            fail(f"{rel}  本地 {local_md5} != 远端 {remote_md5}")

    # HTTP 层再验一次：页面引用的路径必须真能取到
    print("\n[HTTP 复核] 直接请求页面引用的路径")
    if not SITE_URL:
        error("SITE_URL 未设置，跳过 HTTP 复核层（该层是发布验收的一部分）")
        return
    base = SITE_URL.rstrip("/")
    for rel in ["", f"assets/CodeAudit-Lite-{ver}.zip"]:
        url = f"{base}/{rel}"
        r = subprocess.run(["curl", "-s", "-k", "-o", "/dev/null",
                            "-w", "%{http_code} %{size_download}", url],
                           capture_output=True, text=True)
        code, size = (r.stdout.split() + ["", ""])[:2]
        if code == "200":
            ok(f"{url}  {code} / {size} B")
        else:
            fail(f"{url}  返回 {code}")


def build_portable(ver: str) -> Path:
    """打可移植开发包：源码 + 技能源 + 工具 + 构建脚本，全部相对路径。

    与发布包（dist/assets/CodeAudit-Lite-<ver>.zip）的区别：
    发布包给使用者（解压双击 index.html），可移植包给接手开发者
    （解压后可跑 build.py --check 复现验收）。
    """
    out = ASSETS / f"CodeAudit-Lite-{ver}-portable.zip"
    stamp = (1980, 1, 1, 0, 0, 0)
    include = [
        ("src", SRC),
        ("skill-src", ROOT / "skill-src"),
        ("tools", ROOT / "tools"),
        ("dist", DIST),          # 含发布包与 pkg，接手方无需先构建即可部署
        (".gitea", ROOT / ".gitea"),
        (".githooks", ROOT / ".githooks"),
    ]
    top_files = ["build.py", "BUILD.md", "README.md", "CHANGELOG.md",
                 "LICENSE", "VERSION", ".gitignore"]
    entries = []   # (arcname, bytes)
    for arc, base in include:
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(base)
            if any(x in {"__pycache__", ".shots", ".ziptest"} or
                   x.startswith(".snapshot") for x in rel.parts):
                continue
            entries.append((f"{arc}/{rel.as_posix()}", p.read_bytes()))
    for name in top_files:
        p = ROOT / name
        if p.is_file():
            entries.append((name, p.read_bytes()))
    entries.sort()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, data in entries:
            zi = zipfile.ZipInfo("CodeAudit-Lite-" + ver + "/" + arc,
                                 date_time=stamp)
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="CodeAudit Lite 构建流水线")
    ap.add_argument("--deploy", action="store_true", help="构建后上传并核对")
    ap.add_argument("--check", action="store_true", help="只验收，不写文件")
    ap.add_argument("--version", metavar="X.Y.Z", help="改版本号后构建")
    ap.add_argument("--portable", action="store_true",
                    help="另打可移植开发包（源码+技能源+工具+构建脚本）")
    args = ap.parse_args()

    if args.check:
        ver = read_version()
        if not ver:
            return 2
        check_all(ver)
        return _summary()

    if args.version:
        bump_version(args.version)

    ver = read_version()
    if not ver:
        return 2

    print(f"[构建] CodeAudit Lite {ver}")
    for f in SRC_FILES:
        s = SRC / f
        if not s.exists():
            error(f"源文件缺失：src/{f}")
            continue
        for d in (DIST, PKG):
            d.mkdir(parents=True, exist_ok=True)
            shutil.copy2(s, d / f)
    ok(f"同步 {len(SRC_FILES)} 个源文件")

    n = sync_skill()
    if n:
        ok(f"同步技能 {n} 个文件")

    cnt = write_checksums()
    ok(f"生成校验和 {cnt} 项（LF）")

    z = build_zip(ver)
    ok(f"打包 {z.name}  {z.stat().st_size} B")

    if args.portable:
        pz = build_portable(ver)
        ok(f"打包 {pz.name}  {pz.stat().st_size} B")

    check_all(ver)
    if args.deploy and not FAILS and not ERRORS:
        deploy(ver)

    return _summary()


def _summary() -> int:
    print()
    if ERRORS:
        print(f"结果: ERROR（工具故障 {len(ERRORS)} 项，验收结论不可信）")
        return 2
    if FAILS:
        print(f"结果: {len(FAILS)} 项失败")
        return 1
    print("结果: 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
