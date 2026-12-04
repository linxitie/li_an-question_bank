#!/usr/bin/env node
/**
 * VTJ 页面 .vue → DSL 回写工具。
 *
 * 背景（2026-12-04）：
 *   用户明确要求「强制修改旧关于页，不加新页面」。按 AGENTS R3，AI 默认不能改
 *   .vtj 模板；本次是一次性明示豁免。为了让设计器保存时不把改动覆盖掉，必须把
 *   改后的 .vue 重新编译成 .vtj/files/<id>.json。
 *
 * 仅适用于 parseVue 能处理的页面（目前实测 about 可以，home_page 会报
 * 「setup不符合低代码模版要求」，脚本会失败退出，不会误写）。
 *
 * 用法：
 *   node scripts/vtj-sync-page.mjs --id about --name About
 *   node scripts/vtj-sync-page.mjs --id about --name About --dry-run
 */
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { parseVue } from '@vtj/parser';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PROJECT_FILE = path.join(ROOT, '.vtj', 'projects', 'linxitie.policy-exam-bank.json');

function parseArgs(argv) {
  const out = { id: '', name: '', dryRun: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--id') out.id = argv[++i] || '';
    else if (arg === '--name') out.name = argv[++i] || '';
    else if (arg === '--dry-run') out.dryRun = true;
    else if (arg === '--help' || arg === '-h') {
      console.log('用法: node scripts/vtj-sync-page.mjs --id <pageId> --name <PageName> [--dry-run]');
      process.exit(0);
    } else {
      throw new Error('未知参数: ' + arg);
    }
  }
  if (!out.id) throw new Error('缺少 --id');
  if (!out.name) out.name = out.id;
  return out;
}

function backup(filePath) {
  const stamp = new Date().toISOString().replace(/[-:T.Z]/g, '').slice(0, 14);
  const backupPath = filePath + '.bak-' + stamp;
  fs.copyFileSync(filePath, backupPath);
  return backupPath;
}

async function main() {
  const { id, name, dryRun } = parseArgs(process.argv.slice(2));
  const vuePath = path.join(ROOT, '.vtj', 'vue', id + '.vue');
  const dslPath = path.join(ROOT, '.vtj', 'files', id + '.json');

  if (!fs.existsSync(vuePath)) throw new Error('Vue 文件不存在: ' + vuePath);
  if (!fs.existsSync(dslPath)) throw new Error('DSL 文件不存在: ' + dslPath);
  if (!fs.existsSync(PROJECT_FILE)) throw new Error('项目配置不存在: ' + PROJECT_FILE);

  const project = JSON.parse(fs.readFileSync(PROJECT_FILE, 'utf8'));
  let source = fs.readFileSync(vuePath, 'utf8');

  if (!/useProvider\(\{[\s\S]*?version:\s*'\d+'/.test(source)) {
    throw new Error('未找到 useProvider({ version: ... })；拒绝写入');
  }

  const version = String(Date.now());
  const oldVersion = source.match(/version:\s*'(\d+)'/)?.[1] || '(unknown)';
  source = source.replace(/(version:\s*')\d+(')/, '$1' + version + '$2');

  let block;
  try {
    block = await parseVue({ id, name, source, project });
  } catch (error) {
    const message = error && error.message ? error.message : String(error);
    throw new Error('parseVue 失败（该页面可能不适合 DSL 回写）：' + message);
  }

  if (!block || !Array.isArray(block.nodes) || block.nodes.length === 0) {
    throw new Error('parseVue 返回空 nodes；拒绝写入');
  }
  block.__VERSION__ = version;

  const summary = {
    id,
    name,
    version: { from: oldVersion, to: version },
    nodes: block.nodes.length,
    cssChars: (block.css || '').length,
    computed: block.computed ? Object.keys(block.computed) : [],
    methods: block.methods ? Object.keys(block.methods) : [],
    dryRun
  };
  console.log(JSON.stringify(summary, null, 2));

  if (dryRun) {
    console.log('dry-run：未写入任何文件');
    return;
  }

  const vueBackup = backup(vuePath);
  const dslBackup = backup(dslPath);
  fs.writeFileSync(vuePath, source, 'utf8');
  fs.writeFileSync(dslPath, JSON.stringify(block, null, 2) + '\n', 'utf8');

  console.log('已写回:');
  console.log('  ' + vuePath + ' (backup: ' + vueBackup + ')');
  console.log('  ' + dslPath + ' (backup: ' + dslBackup + ')');
  console.log('提示：请打开 VTJ 设计器保存一次，确认改动不会被覆盖。');
}

main().catch((error) => {
  console.error('[vtj-sync-page] ' + (error && error.message ? error.message : String(error)));
  process.exit(1);
});
