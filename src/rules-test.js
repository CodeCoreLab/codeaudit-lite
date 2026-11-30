#!/usr/bin/env node
/* ================================================================
 * CodeAudit Lite · 规则回归矩阵
 * ----------------------------------------------------------------
 * 每条规则配一组「应命中」与一组「应豁免」样本，双向验证：
 *   - 应命中不命中 → 假阴性（漏报，安全影响最大）
 *   - 应豁免却命中 → 假阳性（噪声，会让使用者不信任 P0）
 *
 * 用法：node rules-test.js
 * 退出码：0 = 全部通过；1 = 有失败；2 = 规则缺样本或脚本自身异常
 * ================================================================ */
'use strict';

var path = require('path');

// 加载引擎。区分「工具坏了」（退出码 2）与「内容不对」（退出码 1）：
// 若 engine.js 缺失或语法错误，require 会直接抛出并让 Node 以 1 退出，
// 与「规则内容违约」的退出码撞车 → 验收结论不可信。故显式捕获并转 2。
var ca;
try {
  ca = require(path.join(__dirname, 'engine.js'));
} catch (err) {
  console.error('ERROR: 无法加载 engine.js — ' + err.message);
  console.error('这是工具故障，不是规则违约；请确认 engine.js 与本脚本位于同一目录。');
  process.exit(2);
}

// [规则 ID, 命中样本文件, 命中样本内容, 豁免样本文件, 豁免样本内容]
var CASES = [
  ['UNIV-01', 'a.py', 'access_key_id = "AKIA1234567890ABCDEF"', 'a.py', 'access_key_id = "<YOUR_KEY>"'],
  ['UNIV-02', 'a.py', 'url = "mysql://root:Passw0rd@db:3306/x"', 'a.py', 'url = "mysql://${USER}:${PASS}@db/x"'],
  ['UNIV-03', 'a.js', 'const t = "ghp_abcdefghijklmnopqrstuvwxyz1234"', 'a.js', 'const t = process.env.TOKEN'],
  ['UNIV-04', 'a.py', 'password = "hunter2pass"', 'a.py', 'password = "${DB_PASSWORD}"'],
  ['UNIV-05', 'a.txt', '-----BEGIN RSA PRIVATE KEY-----', 'a.txt', '-----BEGIN CERTIFICATE-----'],
  ['UNIV-06', 'a.js', 'const j = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcdefghijk"', 'a.js', 'const j = getToken()'],
  ['UNIV-07', 'a.py', 'q = "SELECT a FROM t WHERE id=" + uid', 'a.py', 'q = "SELECT a FROM t WHERE id = ?"'],
  ['UNIV-08', 'a.js', 'exec("rm -rf " + dir)', 'a.js', 'execFile("rm", ["-rf", dir])'],
  ['PY-01', 'a.py', 'x = eval(user_input)', 'a.py', 'x = ast.literal_eval(s)'],
  ['PY-02', 'a.py', 'obj = pickle.loads(data)', 'a.py', 'obj = json.loads(data)'],
  ['PY-03', 'a.py', 'requests.get(u, verify=False)', 'a.py', 'requests.get(u, verify=True)'],
  ['PY-04', 'a.py', 'subprocess.run(cmd, shell=True)', 'a.py', 'subprocess.run([cmd])'],
  ['PY-05', 'a.py', 'cfg = yaml.load(f)', 'a.py', 'cfg = yaml.safe_load(f)'],
  ['PY-06', 'a.py', 'except Exception:', 'a.py', 'except Exception as e:'],
  ['JS-01', 'a.js', 'el.innerHTML = userInput', 'a.js', 'el.innerHTML = "<b>static</b>"'],
  ['JS-02', 'a.js', 'document.write(x)', 'a.js', 'document.body.append(x)'],
  ['JS-03', 'a.js', 'eval(code)', 'a.js', 'JSON.parse(s)'],
  ['JS-07', 'a.js', 'w.postMessage(msg, "*")', 'a.js', 'w.postMessage(msg, "https://a.example")'],
  ['GO-01', 'a.go', 'c := http.Client{}', 'a.go', 'c := http.Client{Timeout: 5 * time.Second}'],
  ['GO-02', 'a.go', '_ = os.Remove(p)', 'a.go', 'if err := os.Remove(p); err != nil {'],
  ['JAV-01', 'a.java', 'MessageDigest.getInstance("MD5")', 'a.java', 'MessageDigest.getInstance("SHA-256")'],
  ['JAV-02', 'a.java', 'Random r = new Random();', 'a.java', 'SecureRandom r = new SecureRandom();'],
  ['JAV-03', 'a.java', '@RequestMapping("/x")', 'a.java', '@RequestMapping(value="/x", method=RequestMethod.GET)'],
  ['JAV-04', 'a.java', 'System.out.println("x");', 'a.java', 'log.info("x");'],
  ['SQL-01', 'a.sql', 'GRANT ALL PRIVILEGES ON *.* TO u;', 'a.sql', 'GRANT SELECT ON db.t TO u;'],
  ['PY-07', 'a.py', 'def f(a=[]):', 'a.py', 'def f(a=None):'],
  ['PY-08', 'a.py', 'if x == None:', 'a.py', 'if x is None:'],
  ['PY-09', 'a.py', 'f = open("p")', 'a.py', 'with open("p") as f:'],
  ['PY-10', 'a.py', 'time.sleep(60)', 'a.py', 'time.sleep(1)'],
  ['JS-04', 'a.js', 'localStorage.setItem("auth_token", t)', 'a.js', 'localStorage.setItem("theme", t)'],
  ['JS-05', 'a.js', 'console.log("password", p)', 'a.js', 'console.log("count", n)'],
  ['JS-06', 'a.js', 'setTimeout("go()", 10)', 'a.js', 'setTimeout(go, 10)'],
  ['SQL-02', 'a.sql', 'SELECT * FROM t;', 'a.sql', 'SELECT id FROM t;'],
  ['GEN-01', 'a.py', '# TODO: refactor this', 'a.py', '# done'],
  ['GEN-02', 'a.py', 'print("debug")', 'a.py', 'log.info("x")'],
  ['GEN-03', 'a.txt', 'p = D:\\work\\main.py', 'a.txt', 'p = ./main.py'],
  ['GEN-04', 'a.md', 'see http://example.com/x', 'a.md', 'see http://127.0.0.1/x']
];

// 额外边界用例：不属于单条规则的正负样本，但必须在任何版本里成立
var EXTRA = [
  ['词边界：monkey 不当 token', 'a.js', 'localStorage.setItem("monkey", v)', false],
  ['去伪：全大写蛇形占位符', 'a.py', 'password = "DB_PASSWORD_HERE"', false],
  ['去伪：AWS 真实前缀不被当占位符', 'a.py', 'access_key_id = "AKIA1234567890ABCDEF"', true],
  ['注释行不触发结构规则', 'a.py', '# shell=True 很危险', false],
  ['私钥头在注释行仍报', 'a.txt', '# -----BEGIN RSA PRIVATE KEY-----', true],
  ['空内容不崩', 'a.py', '', false]
];

function hasFinding(file, src, ruleId) {
  return ca.scanFile(file, src).some(function (f) { return f.ruleId === ruleId; });
}

function main() {
  var known = {};
  ca.RULES.forEach(function (r) { known[r.id] = true; });

  // 前置：脚本可用性检查（区分「工具坏了」与「内容不对」）
  if (!known[CASES[0][0]]) {
    console.error('ERROR: 规则库未加载，疑似 engine.js 缺失或损坏');
    process.exit(2);
  }

  var missing = ca.RULES.filter(function (r) {
    return !CASES.some(function (c) { return c[0] === r.id; });
  });
  if (missing.length) {
    console.error('ERROR: 以下规则缺少回归样本：' + missing.map(function (r) { return r.id; }).join(', '));
    process.exit(2);
  }

  var fail = 0;
  console.log('规则总数: ' + ca.RULES.length + ' | 引擎版本: ' + ca.VERSION);
  console.log('---- 逐条规则 ----');

  CASES.forEach(function (c) {
    var id = c[0], hf = c[1], hs = c[2], nf = c[3], ns = c[4];
    var hit = hasFinding(hf, hs, id);
    var noise = hasFinding(nf, ns, id);
    if (!hit) { fail++; console.log('FAIL  假阴性 ' + id + '  ← ' + hs); }
    else if (noise) { fail++; console.log('FAIL  假阳性 ' + id + '  ← ' + ns); }
    else console.log('PASS  ' + id);
  });

  console.log('---- 边界用例 ----');
  EXTRA.forEach(function (e) {
    var label = e[0], file = e[1], src = e[2], expect = e[3];
    var got = ca.scanFile(file, src).length > 0;
    if (got === expect) console.log('PASS  ' + label);
    else { fail++; console.log('FAIL  ' + label + '（期望 ' + expect + '，实得 ' + got + '）'); }
  });

  console.log('');
  if (fail) {
    console.error('结果: ' + fail + ' 项失败');
    process.exit(1);
  }
  console.log('结果: 全部通过（' + CASES.length + ' 条规则 + ' + EXTRA.length + ' 项边界）');
  process.exit(0);
}

try {
  main();
} catch (err) {
  console.error('ERROR: 回归脚本自身异常 — ' + err.message);
  process.exit(2);
}
