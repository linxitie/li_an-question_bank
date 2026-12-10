# 配置中心（P1）

一句话：**所有可调项只有一个入口**——`deploy/.env.school`（模板 `.env.school.example`），
现场信息放 `deploy/site.profile`。改完跑一条命令自检，不需要进容器。

## 1. 三分钟上手

```bash
# 1) 建学校配置（不要提交）
cp deploy/.env.school.example deploy/.env.school
cp deploy/config/site.profile.example deploy/site.profile

# 2) 填两处：密钥由用户本人填；现场信息按实际填
#    deploy/.env.school      密钥、域名、路径、开关
#    deploy/site.profile     OS/CPU/内存/网络/是否允许 Docker

# 3) 自检（只输出键名与通过/失败，不回显值）
bash deploy/ops.sh config check deploy/.env.school --strict --profile deploy/site.profile

# 4) 预检（目录、题图、端口、compose 语法）
APP_ENV_FILE=./.env.school bash deploy/ops.sh preflight
```

## 2. 为什么只有一个入口

旧状态有三处配置来源：`backend/.env`、仓库根 `.env`、`deploy/.env.*`。
容器里 `backend/.env` 又被 `.dockerignore` 排除，实际生效值取决于 compose 注入，
排障时无法判断“到底读了哪一份”。

P1 的收敛规则：

| 层 | 内容 | 优先级 |
|---|---|---|
| `deploy/.env.school` | 学校全部配置 | 最高（compose `--env-file` + `env_file`） |
| `deploy/site.profile` | 现场画像/资源约束 | 仅预检读取，不注入业务 |
| 代码默认值 | `backend/app/core/config.py` | 最低，仅兜底 |

`backend/.env` 与根 `.env` 仍被代码兼容读取，但**不再是学校部署的配置入口**；
容器内不存在这两个文件，因此不会出现“本机值覆盖学校值”。

## 3. 文件职责

| 文件 | 职责 | 入库 |
|---|---|---|
| `.env.school.example` | 学校模板，占位符 | 是 |
| `.env.school` | 学校真实值（含密钥） | 否 |
| `config/site.profile.example` | 现场画像模板 | 是 |
| `site.profile` | 现场真实画像 | 否 |
| `config/keys.md` | 键名、用途、缺省影响 | 是 |
| `lib/config_check.py` | 静态校验器 | 是 |
| `lib/compose.sh` | compose 兼容层 | 是 |
| `../ops.sh` | 统一运维入口 | 是 |

## 4. 校验规则（strict）

- 必填键缺失、`IMAGE_TAG=latest`、`JWT_SECRET_KEY<32`、占位符未替换 → **失败**
- `DB_TYPE!=sqlite`、`WEB_CONCURRENCY!=1`、生产 `DEBUG=true` → **失败**
- 路径键不是绝对路径或目录不存在 → **失败**
- `site.profile` 十项现场信息 + 七项技术约束缺项 → **失败**
- `LLM_API_KEY` 为空 → **警告**（AI 功能不可用，其余功能正常）
- 未登记键 → **警告**（通常是拼写错误）

## 5. 密钥纪律

- 真实密钥只由用户本人填写；AI 不经手、不打印、不写入文档。
- `.env.school` 已被 `.gitignore` 忽略；提交前用 `git status` 确认未暂存。
- 泄露处置：轮换密钥是唯一彻底解法；删文件/改历史只是附加项。
- 模板里只允许 `CHANGE_ME*` 占位符，校验器会拒绝它们进入生产。

## 6. 常见问题

**Q：Windows 开发机也要用 `.env.school` 吗？**
不需要。开发继续用 `.env.development`；`config check` 对非 production/school
文件名不启用严格路径检查。

**Q：`docker compose` 不存在怎么办？**
`lib/compose.sh` 会自动回退到 `docker-compose`；也可显式指定
`DOCKER_COMPOSE_BIN="docker-compose"`。

**Q：改了配置要重启吗？**
compose 注入的变量需要 `bash deploy/ops.sh up` 重建容器才生效；
`site.profile` 只影响预检，不影响运行中的容器。
