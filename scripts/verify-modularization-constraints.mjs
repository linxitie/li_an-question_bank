#!/usr/bin/env node
/**
 * 模块化约束校验脚本（P1-02）
 *
 * 三项检查：
 *   1. package.json 中 8 个 VTJ 包版本必须等于锁定值。
 *   2. src/router/index.ts 中所有动态 import 目标必须存在（97 处），
 *      其中 `$vtj/vue/<id>.vue` 映射到 `.vtj/vue/<id>.vue`，
 *      `@/...` 映射到 `src/...`。
 *   3. src/modules/<域>/** 中禁止出现 `@/modules/<其他域>` 的跨域 import。
 *      `--domain <name>` 可限定只扫描单个域。
 *
 * 退出码：0 = 全部通过；1 = 存在违规。
 * 无外部依赖，纯 Node ESM。
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

const VTJ_LOCKED_VERSIONS = {
  '@vtj/web': '0.16.35',
  '@vtj/ui': '0.16.35',
  '@vtj/charts': '0.16.35',
  '@vtj/icons': '0.16.35',
  '@vtj/utils': '0.16.35',
  '@vtj/materials': '0.16.35',
  '@vtj/pro': '0.16.35',
  '@vtj/cli': '0.12.19',
};

// 99 = 92（原基线）+ 5（徽章体系：/materials/detail、/admin/material-rules、/badges、
//   /badge-preview、/badges-demo）+ 1（/materials-preview 内容验收）+ 1（/materials/upload 学生上传）
// 100 = 99 + 1（/tablet/badges 平板徽章墙，2026-11-02；与 test_route_roles 的 100 同步）
// 101 = 100 + 1（/tablet/materials/detail 平板整页详情，2026-11-02）
// 98 = 101 - 3（平板与电脑同版：上面三条改为 redirect，动态 import 随之减少 3 处）
// 104 = 98 + 6（2026-11-04 合并远端 main：模块4/7 新增 /ai-assistant、/study-plan、
//   /profile-quiz、/knowledge、/memories、/teacher/forum 六个页面路由；与 test_route_roles 的 104 同步）
// 101 = 104 - 3（2026-11-04 徽章展示模块下线：/badges、/badges-demo、/badge-preview 三条页面路由移除）
// 105 = 101 + 4（2026-11-04 远端 main 再前进 10 提交：新闻时间线/详情 + 平板与手机端新闻时间线
//   /news、/news/:id、/tablet/news/timeline、/mobile/news/timeline；与 test_route_roles 的 105 同步）
// 104 = 105 - 1（2026-11-04 远端二次合并：管理端用户/权限页改用 AdminUsersWorkspace 组件、
//   平板论坛页移除，净减少 1 处动态 import；与 test_route_roles 的 104 同步）
// 105 = 104 + 1（2026-11-07 A0：管理端画风组件库预览页 /admin/dev/style 新增 1 条页面路由，
//   供 E1/E2 画风改造做视觉基准、仅 admin 可见；与 test_route_roles 的 105 同步）
// 104 = 105 - 1（2026-11-12 S4：旧版资料页 /admin/materials/legacy 路由下线 ——
//   S3/xlsx 卡片智能导入与 S2/富文本正文已搬进新版页；`.vtj` 页面文件按 R1 保留，
//   只是不再挂路由。与 test_route_roles 的 104 同步）
// 105 = 104 + 1（2026-11-15 D6：手机端结果页 /mobile/paper-result 新增 1 条页面路由，
//   与 test_route_roles 的 105 同步）
// 134 = 133 + 1（2026-11-16 合并远端 main 的 201 个提交：远端侧新增 29 条页面路由
//   —— 招聘雷达 / 报价与收藏 / 签到 / 成长复习 / 内容守卫 / 小智 Studio / 知识图谱等 ——
//   使远端为 133；再叠加本线 /mobile/paper-result 1 条 = 134。
//   注：`/admin/papers` 页面路由在本线已按「试卷收敛 P4=A」改成 redirect（无 component），
//   远端仍保留页面版，合并取本线的 redirect，所以不是 135。与 test_route_roles 的 134 同步）
// 136 = 134 + 2（2026-11-16 三端登录 P2：教师设备端首页 /tablet/teacher/home 与
//   /mobile/teacher/home 各 1 条页面路由，同一手写组件双端复用（守 R12）；
//   教师其余功能页在 P3/P4 增。与 test_route_roles 的 136 同步）
// 138 = 136 + 2（2026-11-16 三端登录 P3：教师设备端「题目管理」只读页
//   /tablet/teacher/questions 与 /mobile/teacher/questions 各 1 条，同一只读组件双端复用；
//   与 test_route_roles 的 138 同步）
// 142 = 138 + 4（2026-11-16 三端登录 P4：教师设备端「试卷」与「成绩概览」只读页，
//   /tablet|/mobile/teacher/papers、/tablet|/mobile/teacher/scores 共 4 条，
//   每类页面同一组件双端复用；与 test_route_roles 的 142 同步）
// 145 = 142 + 3（2026-11-27 资料/考试四条需求收口 + T64 补齐漏记：
//   /student/exam-report 学生考试情况看板（T64，接 /api/exams/my-report），
//   /teacher/materials 教师端资料库（D79 建卷入口收敛，与电脑端共用动作），
//   /teacher/publish 教师端发布页；三条均为真实页面路由，此前提交只加路由未同步门禁，
//   2026-11-27 一并补齐。与 test_route_roles 的 145 同步）
// ---------------------------------------------------------------------------
// 142 -> 146（origin/main，2026-11-17 合并两条工作线，实测 parse_route_records 计数）：
//   远端三端登录 P2/P3/P4 带来 8 条教师设备端只读页
//   （/tablet|/mobile 的 teacher home / questions / papers / scores，组件双端复用，守 R12）
//   → 134 + 8 = 142；本线 v9 再补 4 条真实页面
//   （/practice-center、/teacher/point-review、/teacher/content-repair、/inbox）→ 146。
// 146 -> 144（v12.1）：/mobile/question-bank 改 redirect（-1）、
//   /mobile/calendar 删除（-1）、/mobile/paper-result 删除（-1）、新增 /mobile/tasks（+1）。
// ---------------------------------------------------------------------------
// 2026-11-30 教师端题目管理合并：新增 /teacher/import-guide 真实页面
//   （/teacher/questions 合并壳页 + review/repair 子路由，净增 1 条页面路由）→ 149。
//   与 backend/tests/test_route_roles.py 的 149 同步，改一处必须改两处。
// 153 -> 158（2026-12-11 P3B）：管理端知识库中心 /admin/knowledge（+1），
//   并补齐 4 条公开法律页 /legal/*（+4）；与 test_route_roles.py 同步。
const EXPECTED_DYNAMIC_IMPORTS = 158;

const violations = [];

function fail(message) {
  violations.push(message);
}

function readText(relPath) {
  return fs.readFileSync(path.join(ROOT, relPath), 'utf8');
}

function countLines(text) {
  return text.split(/\r?\n/).length;
}

// ---------------------------------------------------------------------------
// 检查 1：VTJ 包版本锁定
// ---------------------------------------------------------------------------
function checkVtjVersions() {
  const pkg = JSON.parse(readText('package.json'));
  const deps = pkg.dependencies || {};
  const devDeps = pkg.devDependencies || {};

  for (const [name, expected] of Object.entries(VTJ_LOCKED_VERSIONS)) {
    const actual = deps[name] ?? devDeps[name];
    if (actual === undefined) {
      fail(`[版本] package.json 缺少 ${name}（期望 ${expected}）`);
    } else if (actual !== expected) {
      fail(`[版本] ${name} 期望 ${expected}，实际 ${actual}`);
    }
  }
}

// ---------------------------------------------------------------------------
// 检查 2：router 动态 import 目标存在
// ---------------------------------------------------------------------------
function checkRouterImports() {
  const routerRel = 'src/router/index.ts';
  const text = readText(routerRel);
  const lineOf = (index) => text.slice(0, index).split(/\r?\n/).length;

  const dynamicImportRe = /import\s*\(\s*['"]([^'"]+)['"]\s*\)/g;
  let match;
  let total = 0;
  let vtjCount = 0;

  while ((match = dynamicImportRe.exec(text)) !== null) {
    const target = match[1];
    total += 1;

    let resolved;
    if (target.startsWith('$vtj/vue/')) {
      vtjCount += 1;
      resolved = path.join(ROOT, '.vtj', 'vue', target.slice('$vtj/vue/'.length));
    } else if (target.startsWith('@/')) {
      resolved = path.join(ROOT, 'src', target.slice('@/'.length));
    } else if (target.startsWith('.')) {
      resolved = path.resolve(path.dirname(path.join(ROOT, routerRel)), target);
    } else {
      continue; // 裸模块名（第三方包），跳过
    }

    if (!fs.existsSync(resolved)) {
      fail(`[路由] ${routerRel}:${lineOf(match.index)} 动态 import 目标不存在: ${target}`);
    }
  }

  if (total !== EXPECTED_DYNAMIC_IMPORTS) {
    fail(
      `[路由] 期望 ${EXPECTED_DYNAMIC_IMPORTS} 处动态 import，实际 ${total} 处` +
        `（其中 $vtj/vue ${vtjCount} 处）`
    );
  }
}

// ---------------------------------------------------------------------------
// 检查 3：模块间禁止跨域 import
// ---------------------------------------------------------------------------
function listFiles(dir) {
  const out = [];
  if (!fs.existsSync(dir)) return out;
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      out.push(...listFiles(full));
    } else if (/\.(ts|tsx|js|jsx|mjs|cjs|vue)$/.test(entry.name)) {
      out.push(full);
    }
  }
  return out;
}

function checkDomainImports(domainFilter) {
  const modulesDir = path.join(ROOT, 'src', 'modules');
  if (!fs.existsSync(modulesDir)) {
    return; // 尚未创建模块目录，无违规
  }

  const importRe = /(?:import\s[^'"]*from\s*|import\s*\(\s*|require\s*\(\s*)['"]@\/modules\/([^'"]+)['"]/g;

  let domains;
  if (domainFilter) {
    if (!fs.existsSync(path.join(modulesDir, domainFilter))) {
      fail(`[模块] --domain ${domainFilter} 指定的域不存在: src/modules/${domainFilter}`);
      return;
    }
    domains = [domainFilter];
  } else {
    domains = fs
      .readdirSync(modulesDir, { withFileTypes: true })
      .filter((e) => e.isDirectory())
      .map((e) => e.name);
  }

  for (const domain of domains) {
    const files = listFiles(path.join(modulesDir, domain));
    for (const file of files) {
      const text = fs.readFileSync(file, 'utf8');
      const rel = path.relative(ROOT, file).replace(/\\/g, '/');
      let match;
      importRe.lastIndex = 0;
      while ((match = importRe.exec(text)) !== null) {
        const importedPath = match[1];
        const otherDomain = importedPath.split('/')[0];
        if (otherDomain && otherDomain !== domain) {
          const line = text.slice(0, match.index).split(/\r?\n/).length;
          fail(`[模块] ${rel}:${line} 跨域 import: @/modules/${importedPath}（域 ${domain} → ${otherDomain}）`);
        }
      }
    }
  }
}

// ---------------------------------------------------------------------------
// 入口
// ---------------------------------------------------------------------------
function parseArgs(argv) {
  let domain = null;
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--domain') {
      domain = argv[i + 1];
      i += 1;
    } else if (argv[i].startsWith('--domain=')) {
      domain = argv[i].slice('--domain='.length);
    } else if (argv[i] === '--help' || argv[i] === '-h') {
      console.log('用法: node scripts/verify-modularization-constraints.mjs [--domain <name>]');
      process.exit(0);
    }
  }
  return { domain };
}

function main() {
  const { domain } = parseArgs(process.argv.slice(2));

  checkVtjVersions();
  checkRouterImports();
  checkDomainImports(domain);

  if (violations.length > 0) {
    console.error(`模块化约束校验失败，共 ${violations.length} 项违规：`);
    for (const v of violations) console.error(`  - ${v}`);
    process.exit(1);
  }

  console.log('模块化约束校验通过：');
  console.log(`  - VTJ 包版本锁定 ${Object.keys(VTJ_LOCKED_VERSIONS).length}/8 项一致`);
  console.log(`  - 路由动态 import ${EXPECTED_DYNAMIC_IMPORTS} 处目标均存在`);
  console.log(`  - 跨域 import 检查${domain ? `（域 ${domain}）` : '（全部域）'}无违规`);
  process.exit(0);
}

main();
