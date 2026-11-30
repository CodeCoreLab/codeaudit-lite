#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
交付物脱敏扫描器（三段式验收）
================================
段1 已知违例：注入敏感样本 → 必须报 FAIL
段2 干净对照：正式交付物 → 必须 PASS
段3 工具故障：路径不存在 → 退出码 2 + ERROR，且不得输出 PASS/FAIL

退出码：0=通过 1=有违规 2=工具故障
"""
import os
import re
import sys

# 敏感类别：正则 + 人类可读名
RULES = [
    ("INTERNAL_DOMAIN", re.compile(r"\b[A-Za-z0-9._-]+\.gf\.com\.cn\b", re.I)),
    ("INTERNAL_IP_10", re.compile(r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b")),
    ("INTERNAL_IP_192", re.compile(r"\b192\.168\.\d{1,3}\.\d{1,3}\b")),
    ("INTERNAL_IP_172", re.compile(r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b")),
    ("REAL_CREDENTIAL", re.compile(r"(?:AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    # 值形占位符（REPLACE_ME / CHANGE_ME / all-caps 常量）不算真实密码。
    # 但只排除「全大写+下划线且长度≥6」的形态，避免把 P@ssw0rd 这类真密码误当占位符。
    ("PASSWORD_ASSIGN", re.compile(r"(?<![<\$\{])(?:password|passwd|pwd)\s*[:=]\s*['\"](?![A-Z_][A-Z0-9_]{5,}['\"])[^'\"<>\$\{]{3,}['\"]", re.I)),
    ("SSH_USER_HOST", re.compile(r"\broot@(?:\d{1,3}\.){3}\d{1,3}\b")),
    # webhook / API 的 key 查询参数：uuid 形态与普通短串形态都要拦。
    # 只认 uuid 会漏掉 ?key=abc123 这类真实企微机器人 key（实测漏检过一次）。
    ("WEBHOOK_KEY", re.compile(r"[?&]key=[A-Za-z0-9_-]{6,}", re.I)),
    ("WEBHOOK_URL", re.compile(r"qyapi\.weixin\.qq\.com|oapi\.dingtalk\.com|open\.feishu\.cn/open-apis/bot", re.I)),
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
    ("EMPLOYEE_ID", re.compile(r"\bmaxin\.zhang\b", re.I)),
]

# 白名单：(正则, 说明, 限定文件名)。文件名非空时仅对该文件生效。
#
# 判据：只放行「规则库自测样本」这一类必需数据，且限定在断言表的具体行内。
# 反例警示：曾想按「整行含 BEGIN RSA PRIVATE KEY 就放行」处理，那等于关掉私钥检测，
# 任何真实私钥头都会静默通过。因此每条白名单都必须带文件锚点与行内锚点。
ALLOW = [
    (re.compile(r"AKIA1234567890ABCDEF"), "规则自测样本（非真实凭据）", ""),
    (re.compile(r"AKIAIOSFODNN7EXAMPLE"), "AWS 官方文档示例值", ""),
    (re.compile(r"hunter2pass"), "规则自测样本", ""),
    (re.compile(r"Passw0rd"), "规则自测样本", ""),
    (re.compile(r"ghp_abcdefghijklmnopqrstuvwxyz1234"), "规则自测样本", ""),
    (re.compile(r"10\.1\.2\.3|10\.0\.0\.0/8|10\.1\.0\.0"), "文档占位网段", ""),
    (re.compile(r"127\.0\.0\.1"), "回环地址", ""),
    (re.compile(r"example\.com|a\.example"), "示例域名", ""),
    # 规则回归矩阵里的断言样本：以数组字面量起始，且限定在该文件内
    (re.compile(r"^\s*\[\s*'" ), "回归矩阵断言样本行", "rules-test.js"),
]

SCAN_EXT = {".html", ".js", ".md", ".json", ".txt", ".css", ".yml", ".yaml", ""}


def iter_files(path):
    if os.path.isfile(path):
        yield path
        return
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", "__pycache__"}]
        for f in files:
            if os.path.splitext(f)[1].lower() in SCAN_EXT:
                yield os.path.join(root, f)


def is_allowed(line, match_text, filepath):
    """命中是否可放行。

    只允许「白名单模式同时匹配到该行」且「若白名单限定了文件名则文件名必须相符」。
    不放宽为「行内任意白名单命中即放行整行」——那会让一行里混入的真实凭据被连带放过。
    """
    base = os.path.basename(filepath)
    for pat, _reason, only_file in ALLOW:
        if only_file:
            # 文件级锚点：仅在该文件的、且整行构成断言样本时放行
            if only_file == base and pat.search(line):
                return True
            continue
        # 值级锚点：命中值本身必须是已知示例，且同处一行
        if pat.search(match_text) and pat.search(line):
            return True
    return False


def scan(path):
    """返回 (hits, scanned_count)。路径不存在时抛 FileNotFoundError。"""
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    hits = []
    n = 0
    for fp in iter_files(path):
        n += 1
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, 1):
                    for name, pat in RULES:
                        for m in pat.finditer(line):
                            if is_allowed(line, m.group(0), fp):
                                continue
                            hits.append((fp, lineno, name, m.group(0)[:70]))
        except OSError as e:
            raise RuntimeError(f"{fp}: {e}")
    return hits, n


def main():
    if len(sys.argv) < 2:
        print("ERROR: 缺少扫描路径参数")
        return 2

    target = sys.argv[1]
    try:
        hits, n = scan(target)
    except FileNotFoundError:
        print(f"ERROR: 路径不存在 — {target}")
        print("这是工具故障，不是内容违规；请检查参数。")
        return 2
    except RuntimeError as e:
        print(f"ERROR: 扫描失败 — {e}")
        return 2

    if hits:
        print(f"FAIL: 发现 {len(hits)} 处敏感命中（扫描 {n} 个文件）")
        for fp, ln, name, val in hits:
            print(f"  {name}  {fp}:{ln}  → {val}")
        return 1

    print(f"PASS: 无敏感命中（扫描 {n} 个文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
