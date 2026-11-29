import { createViteConfig } from '@vtj/cli';
import { execSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { createDevTools } from '@vtj/pro/vite';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import type { Plugin } from 'vite';
import proxy from './proxy.config';

const DEV_PORT = 9527;

/**
 * 构建版本号：写入前端产物，用于与后端 /health 的 revision 比对。
 * 为什么用 git 短 SHA 而不是时间戳：前后端同一次提交必须得到同一个值，
 * 时间戳每次构建都不同，会把「同一版本」误判成「版本不一致」。
 */
function resolveBuildSha(): string {
  try {
    return execSync('git rev-parse --short HEAD', {
      cwd: workspaceRoot,
      encoding: 'utf8',
      timeout: 3000,
    }).trim();
  } catch {
    return 'unknown';
  }
}

const workspaceRoot = dirname(fileURLToPath(import.meta.url));
const BUILD_SHA = resolveBuildSha();
const BUILD_TIME = new Date().toISOString();

/**
 * 应用版本号唯一来源 = 仓库根 VERSION 文件。
 * 为什么不再各自硬编码：前端角标显示构建 SHA、后端显示启动时 git SHA，
 * 两串字面永不相同，用户只能读成「版本不一致」（2026-11-14 实拍 c4639296 · f88b771）。
 * 版本号全局只能有一处来源，前后端读同一个文件；SHA 降级为排查细节，放进 tooltip。
 */
function resolveAppVersion(): string {
  try {
    return readFileSync(resolve(workspaceRoot, 'VERSION'), 'utf8').trim() || '0.0.0';
  } catch {
    return '0.0.0';
  }
}
const APP_VERSION = resolveAppVersion();

function samePath(left: string, right: string): boolean {
  const normalize = (value: string) => resolve(value).toLowerCase();
  return normalize(left) === normalize(right);
}

if (!samePath(process.cwd(), workspaceRoot)) {
  throw new Error(
    `Vite 必须从配置所在工作区启动：expected ${workspaceRoot}, received ${process.cwd()}`
  );
}

const EXPECTED_SOCKET_CODES = new Set([
  'ECONNRESET',
  'EPIPE',
  'ECONNABORTED',
]);

/**
 * 构建版本注入插件。
 * 为什么用 transform 而不是 config.define：@vtj/cli 的 createViteConfig 会先构造完整 config、
 * 再调用 defineConfig 回调并直接把返回值交给 Vite，dev 下 define 未生效（实测 serve 的 main.ts
 * 仍保留未替换的标识符），因此改为在 transform 阶段做字面量替换，dev/build 行为一致。
 */
function buildStamp(): Plugin {
  return {
    name: 'build-stamp',
    enforce: 'pre',
    transform(code) {
      if (
        !code.includes('__BUILD_SHA__') &&
        !code.includes('__BUILD_TIME__') &&
        !code.includes('__APP_VERSION__')
      ) {
        return null;
      }
      return code
        .replace(/__BUILD_SHA__/g, JSON.stringify(BUILD_SHA))
        .replace(/__BUILD_TIME__/g, JSON.stringify(BUILD_TIME))
        .replace(/__APP_VERSION__/g, JSON.stringify(APP_VERSION));
    },
  };
}

/**
 * dev 阶段禁止浏览器缓存源码模块（2026-11-14）。
 *
 * Chrome 磁盘缓存损坏时，懒加载模块会报 ERR_CACHE_READ_FAILURE，
 * 页面停「模块加载失败」且要刷新多次；dev 本身不需要缓存，直接 no-store 从源头避免。
 * API / WebSocket / 媒体代理不参与，避免影响接口与图片。
 */
function devNoStore(): Plugin {
  return {
    name: 'dev-no-store',
    apply: 'serve',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = req.url || '';
        if (url.startsWith('/api') || url.startsWith('/ws') || url.startsWith('/media')) {
          next();
          return;
        }
        const setHeader = res.setHeader.bind(res) as (
          name: string,
          value: string | number | readonly string[]
        ) => void;
        setHeader('Cache-Control', 'no-store, no-cache, must-revalidate');
        setHeader('Pragma', 'no-cache');
        // Vite 内部会再把 Cache-Control 改回 no-cache，这里兜住所有后续写入
        res.setHeader = ((name: string, value: string | number | readonly string[]) => {
          if (String(name).toLowerCase() === 'cache-control') {
            return setHeader(name, 'no-store, no-cache, must-revalidate');
          }
          return setHeader(name, value);
        }) as typeof res.setHeader;
        next();
      });
    }
  };
}

function devRuntimeSafety(): Plugin {
  const routeBySocket = new WeakMap<object, string>();
  const lastLogAt = new Map<string, number>();

  return {
    name: 'dev-runtime-safety',
    apply: 'serve',

    configResolved(config) {
      config.logger.info(
        `[vite] workspace=${config.root} port=${config.server.port}`
      );
    },

    configureServer(server) {
      const httpServer = server.httpServer;
      if (!httpServer) return;

      // 为什么判空（2026-11-09 修）：`response.socket` 在连接已被对端关闭时可能是
      // null/undefined，WeakMap.set 拿它当键会抛 `TypeError: Invalid value used as
      // weak map key` —— 该异常在 http 'request' 事件里抛出会**直接把 dev server
      // 干掉**（实测：无头浏览器/客户端 abort 后 `npm run dev` 退出，退出码 1）。
      // 这只是开发期诊断插件的记账动作，丢掉一次记账完全无害。
      const remember = (socket: object | null | undefined, url?: string) => {
        if (!socket || typeof socket !== 'object') return;
        routeBySocket.set(socket, url?.split('?')[0] || 'unknown');
      };

      httpServer.prependListener('upgrade', (request, socket) => {
        remember(socket, request.url);
      });

      httpServer.on('request', (request, response) => {
        remember(response.socket, request.url);
      });

      httpServer.on('connection', (socket) => {
        socket.on('error', (error: NodeJS.ErrnoException) => {
          const code = error.code || 'UNKNOWN';
          const route = routeBySocket.get(socket) || 'http';

          if (EXPECTED_SOCKET_CODES.has(code)) {
            // 鉴权类正常关闭（后端 close(4001..4004)）在 TCP 层表现为 ECONNRESET，
            // 属预期行为，降为 debug，避免开发终端刷屏掩盖真实故障。
            // 网络类真实异常仍用 warn，便于及时发现。
            const isAuthClose = route === '/ws/connect' || route === '/';
            const level = isAuthClose ? 'debug' : 'warn';
            const key = `${route}:${code}`;
            const now = Date.now();

            if (now - (lastLogAt.get(key) || 0) > 10_000) {
              console[level](
                `[vite:socket] ${route} 客户端连接中断(${code})，已安全关闭`
              );
              lastLogAt.set(key, now);
            }
          } else {
            console.error(`[vite:socket] ${route} 非预期错误`, error);
          }

          if (!socket.destroyed) socket.destroy();
        });
      });
    },
  };
}

export default createViteConfig({
  port: DEV_PORT,
  host: '0.0.0.0',
  proxy,
  plugins: [
    buildStamp(),
    devNoStore(),
    devRuntimeSafety(),
    createDevTools({ hm: '' }),
  ],
  defineConfig(config) {
    config.root = workspaceRoot;
    config.server = {
      ...config.server,
      port: DEV_PORT,
      strictPort: true,
      cors: false,
      hmr: {
        clientPort: DEV_PORT,
      },
      watch: {
        // 2026-11-25：编辑器/工具用「临时目录 + 原子改名」写文件，OneDrive 下 watcher 可能撞上
        // 已被占用/已消失的临时文件并抛 EBUSY，直接把 dev server 打挂（实测踩到一次）。
        // 这里把临时产物整体忽略掉，只监听真正落地的源文件。
        ignored: [
          '**/.worktrees/**',
          '**/backend/**',
          '**/.*.tmpdir/**',
          '**/*.tmp',
          '**/*.tmpdir/**',
          // 2026-11-29（合并后实测）：后端 TEMP 指到 `_run/backend_tmp`，Playwright/E2E 会在这里
          // 建 Chromium profile，其中 Cookies 文件被浏览器独占 → chokidar 抛 EBUSY 直接打挂 dev server。
          // `_run/` 全是临时产物（已被 .gitignore 忽略），不该参与 HMR 监听。
          '**/_run/**',
        ],
      },
      fs: {
        deny: [
          '.env',
          '.env.*',
          '*.{crt,pem}',
          '**/.git/**',
          '**/.worktrees/**',
        ],
      },
    };

    // 预览服务器同样固定 9527，避免 `vite preview` 回落到 4173 形成第二端口。
    config.preview = {
      ...config.preview,
      port: DEV_PORT,
      strictPort: true,
    };
    return config;
  },
});
