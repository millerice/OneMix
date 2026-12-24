<h1 align="center">OneMix Web</h1>

<p align="center">
  OneMix Web 是一个面向电商运营场景的商品素材生成工具，采用 <strong>FastAPI + React + Vite</strong> 架构，覆盖从商品信息提取、提示词规划到主图/详情图/短视频批量生成的完整流程。<br/>
  适用于电商运营、店铺主理人、设计协作同学与内容团队，用于新品上架、活动改版、素材翻新、多平台分发等高频场景，帮助在保证风格统一的同时显著提升出图与出视频效率。
</p>
<p align="center">
  基于 <strong>GPL-3.0</strong> 开源，个人与企业均可<strong>免费商用</strong>——可用于店铺运营、团队内部部署、SaaS 接入等场景。<br/>
  修改或分发衍生版本时，请遵守 GPL-3.0 的源码公开与相同许可传递义务（详见下方「许可证」）。
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-blue" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React-18-61DAFB" alt="React" />
  <img src="https://img.shields.io/badge/Vite-5-646CFF" alt="Vite" />
  <img src="https://img.shields.io/badge/License-GPL--3.0-green" alt="License" />
</p>

## 项目简介

OneMix Web 聚焦电商上新场景，帮助运营从商品资料中快速生成可上架的主图、详情图，并基于详情图/主图继续生成短视频。

典型链路包括：

1. OCR + 关键信息提取
2. 主图提示词规划 + 批量出图
3. 复用主图作为详情图参考 + 批量出图
4. 复用主图/详情图作为视频首帧参考 + Seedance 短视频生成
5. 结果预览、单槽位重构、分类 ZIP / 一键打包全部素材

## 核心特性

- 多源输入：支持文本 + 图片 OCR 混合输入（OCR 识别中有明确处理状态）
- 四步流程：信息提取 → 生成主图 → 生成详情 → 生成视频
- 分槽位提示词：支持批量规划，也支持单槽位重构
- 任务链路完整：进度轮询、结果预览、单张/批量 ZIP、全部素材一键打包
- 参考图回流：可把生成图直接设置为下一轮参考图；详情图可从主图库选用，视频可从主图/详情图库选用
- 模型可切换：阿里百炼（DashScope / Qwen-Image）与火山方舟（Seedream 生图、Seedance 生视频）
- 视觉理解：OCR、竞品图归纳和带参考图的提示词规划使用阿里百炼 `qwen3-vl-plus`
- 默认生图模型为豆包 Seedream 5.0 pro；Seedream 出图默认不加水印，有白底参考图时会要求保持包装外形、Logo 和印刷文字

## 效果展示

### 商品图（生成结果）

海报展示：

<p>
  <img src="./images/详情图5.jpg" alt="海报示例（生成商品图）" width="96%" />
</p>

主图展示：

<p>
  <img src="./images/主图1.jpg" alt="主图示例 1（生成商品图）" width="24%" />
  <img src="./images/主图2.jpg" alt="主图示例 2（生成商品图）" width="24%" />
  <img src="./images/主图3.jpg" alt="主图示例 3（生成商品图）" width="24%" />
  <img src="./images/主图4.jpg" alt="主图示例 4（生成商品图）" width="24%" />
</p>

详情图展示：

<p>
  <img src="./images/详情图1.jpg" alt="详情图示例 1（生成商品图）" width="24%" />
  <img src="./images/详情图2.jpg" alt="详情图示例 2（生成商品图）" width="24%" />
  <img src="./images/详情图3.jpg" alt="详情图示例 3（生成商品图）" width="24%" />
  <img src="./images/详情图4.jpg" alt="详情图示例 4（生成商品图）" width="24%" />
</p>

## 工作流示意

### 1) 商品信息提取

上传商品资料后，支持 OCR 与关键信息提取，自动回填商品名称和商品描述。OCR 使用阿里百炼 `qwen3-vl-plus`，关键信息提取使用 `qwen-flash`，因此需要配置百炼 Key。

![OCR 文字提取](./images/1.OCR文字提取.png)
![提取关键信息](./images/2.通过描述信息提取关键字段.png)

### 2) 主图提示词生成与主图出图

上传白底参考图后，系统会结合参考图规划主图提示词并执行批量生成。带参考图的规划使用 `qwen3-vl-plus`；默认生图模型是 Seedream 5.0 pro。有生成结果后方可进入下一步。

![上传主图白底参考图](./images/3.上传生成主图的白底参考图.png)
![主图提示词规划](./images/4.根据上传的主图以及提取的关键字段生成主图提示词.png)
![一键批量生成主图](./images/5.一键批量生成主图.png)

### 3) 详情图参考图设置与详情图出图

支持复用主图作为详情图参考，并一键生成详情图。详情图默认更偏竖图比例；Seedream 5.0 pro 的 2K `9:16` 尺寸为 `1584×2816`。有详情图结果后方可进入视频步骤。

![选择详情图参考图](./images/6.通过生成的主图选择详情图的参考图.png)
![8.一键生成详情图的提示词](./images/8.一键生成详情图的提示词.png)
![一键生成详情图](./images/9.一键生成详情图.png)
![预览详情图](./images/10.生成详情图-预览.png)

### 4) 短视频生成与全部素材打包

基于主图/详情图作为首帧参考，使用火山方舟 **Seedance 2.0 mini**（默认）规划视频提示词并批量出片；完成后可「完成并一键打包」，按 `主图/`、`详情/`、`视频/` 分类导出 ZIP。

![生成视频提示词](./images/11.生成视频提示词.png)
![生成视频预览](./images/12.生成视频.png)

[点击欣赏生成的视频](./video/5秒猫粮视频.mp4)

> 使用 Seedance 前需在[火山方舟开通管理](https://console.volcengine.com/ark/region:cn-beijing/openManagement)开通对应模型，并在设置中保存火山方舟 API Key。

## 技术架构

### 后端（`backend/`）

- `backend/app/main.py`：FastAPI 入口（生命周期、中间件注册、路由挂载与 `/health`、`/api/auth/*`）
- `backend/app/security.py`：访问令牌鉴权（`X-OneMix-Token` + `HttpOnly` Cookie）、滑动窗口限流、CORS 解析、路径穿越防护与图片内容校验
- `backend/app/runtime.py`：阻塞线程池、临时上传文件上下文管理器与 Provider 工厂
- `backend/app/routers/`：按领域拆分的 API 路由（`settings.py`、`ocr.py`、`plan.py`、`jobs.py`）
- `backend/app/jobs_store.py`：基于 SQLite 的任务持久化存储、重启恢复、实时进度落盘、取消控制与并发调度
- `backend/onemix/services/`：
  - `dashscope_svc.py`：模型调用封装与统一 Facade（Seedream / Seedance / Qwen / OSS 内容哈希缓存上传）
  - `strategies.py`、`size_profiles.py`：模型常量、策略识别与官方尺寸映射
  - `plan_parsing.py`：提示词规划与 JSON 输出解析
  - `postprocess.py`：Pillow C 层向量化白底抠图、流式重试下载与图像后处理
  - `slot_batch_gen.py`：槽位批量生图 / 生视频（单槽容错、per-slot 重试与中途取消）
  - `prompt_templates.py`：提示词模板中心，以及 Seedream 图生图时的包装保真前缀
- `backend/tests/`：后端单元测试（安全、性能/可靠性、纯函数、任务持久化与路由）

### 前端（`frontend/`）

- `frontend/src/pages/Home/index.tsx`：四步式主流程页面
- `frontend/src/hooks/`：状态与交互编排（`useOneMixApp.ts`、`useApiKeys.ts`、`useImageCollection.ts`、`useDragDrop.ts`、`useOcrModal.ts`、`useImageLibraries.ts`）
- `frontend/src/components/steps/StepVideo.tsx`：步骤四生成视频
- `frontend/src/constants/index.ts`：前端常量与模型策略目录
- `frontend/vite.config.ts`：开发代理与构建配置

### 数据与产物

- 本地数据库：`backend/data/onemix.db`（SQLite）
- 任务缓存目录：`~/.cache/OneMix/jobs/<job_id>/export`（含 `主图/`、`详情/`、`视频/`）

## 快速开始

### 1) 克隆仓库

```powershell
git clone https://gitee.com/millerkai/one-mix.git
cd OneMix
```

### 2) 安装后端依赖

Windows:

```powershell
python3 -m venv .venv
.\.venv\Scripts\Activate
pip3 install -r requirements.txt
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip3 install -r requirements.txt
```

### 3) 启动后端（默认 `8767`）

Windows:

```powershell
python3 backend\run_server.py
```

macOS / Linux:

```bash
python3 backend/run_server.py
```

### 4) 启动前端（默认 `5173`）

```powershell
cd frontend
npm install
npm run dev
```

启动后按终端提示打开浏览器地址即可（通常为 `http://localhost:5173/`）。

Docker 部署见 [`DOCKER.md`](./DOCKER.md)。

## 配置说明

系统支持阿里百炼（DashScope）与火山方舟（ARK），两套 Key 按如下优先级读取。页面「API Key 设置」中可直接跳转控制台：

- [阿里百炼 API Key](https://bailian.console.aliyun.com/cn-beijing?tab=model#/api-key)
- [火山方舟开通管理](https://console.volcengine.com/ark/region:cn-beijing/openManagement)

### DashScope Key 优先级

1. 请求头 `X-DashScope-Key` 或 `Authorization: Bearer ...`
2. 环境变量 `DASHSCOPE_API_KEY`
3. SQLite 默认 Key（`/api/settings/dashscope-key`）

### ARK Key 优先级

1. 请求头 `X-Ark-Key`
2. 环境变量 `ARK_API_KEY`
3. SQLite 默认 Key（`/api/settings/ark-key`）

> OCR、信息提取和提示词规划始终走阿里百炼，需要可用的 DashScope Key。使用豆包 Seedream 生图或 Seedance 生视频时，必须提供火山方舟 ARK Key，并在控制台开通对应模型，否则会返回 `401` 或 `ModelNotOpen`。

### 当前默认模型

| 用途 | 服务 | 模型 |
| --- | --- | --- |
| OCR、竞品图归纳、带参考图的提示词规划 | 阿里百炼 | `qwen3-vl-plus` |
| 关键信息提取 | 阿里百炼 | `qwen-flash` |
| 无参考图时的提示词规划 | 阿里百炼 | `qwen-max` |
| 默认生图 | 火山方舟 | Seedream 5.0 pro（`doubao-seedream-5-0-pro-260628`） |
| 可选生图 | 火山方舟 | Seedream 4.0（`doubao-seedream-4-0-20260415`） |
| 可选生图 | 阿里百炼 | `qwen-image-2.0-pro`、`qwen-image-2.0-pro-2026-06-22`、`qwen-image-2.0` |
| 默认视频 | 火山方舟 | Seedance 2.0 mini（`doubao-seedance-2-0-mini-260615`） |

请在对应控制台开通上表模型。Seedream 出图默认关闭水印。有白底参考图时，生图提示词开头会加入包装保真指令；提示词超过 2000 字时从末尾截断，这段指令会保留。已关闭的旧版 Seedream 接入点会自动改走当前可用模型，详见 FAQ。

### 配置接口

- `GET /api/settings`
- `PUT /api/settings/dashscope-key`
- `DELETE /api/settings/dashscope-key`
- `PUT /api/settings/ark-key`
- `DELETE /api/settings/ark-key`
- `PUT /api/settings/gpt-image-key`（可选）
- `DELETE /api/settings/gpt-image-key`（可选）

### 安全与运行环境变量（公网部署强烈建议配置）

本机开发默认免鉴权开箱即用；部署至团队内网或公网时，可通过以下环境变量加固（Docker 模板见 [`docker-compose.yml`](./docker-compose.yml) 与 [`DOCKER.md`](./DOCKER.md)）：

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `ONEMIX_ACCESS_TOKEN` | 服务端访问令牌（支持逗号分隔多个）；启用后前端在右上角「设置」中填写 | 空（免鉴权并打印警告） |
| `ONEMIX_CORS_ORIGINS` | 允许跨域的 Origin（逗号分隔）；填 `*` 时自动关闭 `credentials` | 本机 `5173`/`8767` |
| `ONEMIX_TRUST_PROXY` | 是否信任反代 `X-Forwarded-For` / `X-Real-IP` 作为限流客户端 IP | `false`（Compose 为 `1`） |
| `ONEMIX_RATE_LIMIT_PER_MIN` | 全局 API 限流（次/分钟/IP，`0` 关闭） | `180` |
| `ONEMIX_HEAVY_RATE_LIMIT_PER_MIN` | 生成/OCR/规划/打包等高成本 POST 接口限流（次/分钟/IP，`0` 关闭） | `30` |
| `ONEMIX_JOB_WORKERS` | 后台生成任务并发线程数 | `4` |

安全提示：默认 Key 存储在本地 SQLite（POSIX 系统下 `init_db()` 会自动将 `onemix.db` 权限收紧为 `0o600`）。请勿提交数据库文件，公网部署请务必设置 `ONEMIX_ACCESS_TOKEN` 并配合外层 HTTPS。

## API 一览

- `GET /health`：健康检查
- `GET /api/auth/status`：查询服务端鉴权开启状态与当前认证状态
- `POST /api/auth/logout`：清除浏览器端鉴权 Cookie
- `POST /api/ocr`：单图 OCR
- `POST /api/extract/key-info`：文本 + 图片混合关键信息提取
- `POST /api/competitor`：竞品图理解与风格归纳
- `POST /api/plan/slots`：批量槽位提示词规划（主图 / 详情 / 视频）
- `POST /api/plan/single`：单槽位提示词重构
- `GET /api/jobs`：查询近期任务列表（按创建时间倒序）
- `POST /api/jobs`：创建生图或生视频任务（multipart：`whites` + `job`）
- `GET /api/jobs/{job_id}`：查询任务进度与结果
- `POST /api/jobs/{job_id}/cancel`：取消未开始或运行中的任务（保留已完成槽位）
- `GET /api/jobs/{job_id}/result/{list_index}`：查看单槽位结果（图或视频）
- `GET /api/jobs/{job_id}/bundle`：流式下载单任务 ZIP
- `POST /api/jobs/bundle-all`：按主图/详情/视频分类流式合并打包 ZIP

## 项目结构

```text
OneMix/
├─ backend/      # FastAPI 服务、任务编排、提示词模板
├─ frontend/     # React + Vite 前端
├─ images/       # README 展示图片与系统截图
├─ nginx/        # Docker / 反向代理配置
├─ 用户使用手册.md
├─ DOCKER.md
└─ README.md
```

## FAQ

### 为什么创建任务返回 401？

- DashScope 路线：确认 `X-DashScope-Key`、`DASHSCOPE_API_KEY` 或系统设置已配置可用 Key
- Seedream / Seedance 策略：必须提供 ARK Key（`X-Ark-Key` 或 `ARK_API_KEY`）

### Seedance 报 ModelNotOpen 怎么办？

账号尚未开通该视频模型。请到[火山方舟开通管理](https://console.volcengine.com/ark/region:cn-beijing/openManagement)申请开通 Seedance（如 `doubao-seedance-2-0-mini-260615`），审核通过后使用同一 ARK Key 重试。

### Seedream 报接入点已关闭怎么办？

`doubao-seedream-5-0-260128`、`doubao-seedream-4-5-251128`、`doubao-seedream-4-0-250828` 已关闭。当前默认生图模型是 `doubao-seedream-5-0-pro-260628`；旧策略 `doubao_seedream_5_lite` / `doubao_seedream_4_5` 会改走该模型，Seedream 4.0 改走 `doubao-seedream-4-0-20260415`。请在步骤二同步开通状态，并确认账号已开通对应模型。

### 提示词规划或 OCR 报 Model not exist 怎么办？

`qwen-vl-plus` 已下线。当前 OCR、竞品图归纳和带参考图的提示词规划使用 `qwen3-vl-plus`，请确认阿里百炼 Key 可用且该模型已开通。OCR 和提示词规划始终使用阿里百炼，因此需要 DashScope Key。

### 包装上的小字被改写了怎么办？

Seedream 图生图会要求保持包装外形、Logo 和印刷文字，但小字仍可能不够清晰。请使用清晰、正面文字可读的白底参考图，出图后核对品牌名和关键文字，并对不满意的槽位单独重构后再生成。

### 服务重启后任务记录会丢失吗？

任务记录与每槽位结果已持久化到 SQLite（`jobs` 表），已完成的任务重启后可直接通过 `GET /api/jobs` 或原 `job_id` 查询。重启时若仍有处于 `pending`/`running` 的任务，服务启动会自动将其标记为 `failed` 并保留已完成槽位，可按需重新发起。

### 提示词不理想如何快速迭代？

推荐使用「单槽位重构提示词」+「单槽位重生成」，无需整批重跑。

### 可以商用吗？

可以。本项目采用 **GPL-3.0**，允许免费商业使用，包括但不限于：

- 电商团队/公司内部部署，用于日常出图、出视频与素材生产
- 将 OneMix 集成进自有业务系统（需自行承担 API 费用与安全加固）
- 基于本项目二次开发后对外提供付费或免费服务

请注意 GPL-3.0 的**传染性（Copyleft）**要求：若你**分发**（提供安装包、镜像、托管可下载的修改版等）基于本项目的衍生作品，须向接收方提供对应源代码，并以 GPL-3.0 许可。仅在内网自用、不对外分发二进制/镜像时，通常无强制开源义务，具体以 [`LICENSE`](./LICENSE) 及当地法律为准。

## 近期更新

### 功能优化（2026-12）

- **默认生图模型**：由已关闭的 Seedream 5.0 lite 改为 Seedream 5.0 pro（`doubao-seedream-5-0-pro-260628`）；旧 lite / 4.5 策略自动改走该模型，Seedream 4.0 改为 `doubao-seedream-4-0-20260415`
- **出图水印**：Seedream 默认关闭 `watermark`
- **包装保真**：有白底参考图时，在生图提示词开头加入保持包装外形、颜色、Logo 和印刷文字的指令；提示词超过 2000 字时从末尾截断，这段指令会保留
- **详情尺寸**：Seedream 5.0 pro 的 2K `9:16` 使用官方映射 `1584×2816`
- **视觉模型**：OCR、竞品归纳和带参考图的提示词规划由已下线的 `qwen-vl-plus` 改为 `qwen3-vl-plus`

### v0.4（2026-12）

- **安全加固**：新增可选访问令牌鉴权（`ONEMIX_ACCESS_TOKEN` / `X-OneMix-Token`，GET 预览支持自动种下 `HttpOnly` Cookie，写操作强制校验 Header 防 CSRF）、分级滑动窗口限流、收紧默认 CORS 配置、修复 `job_id` 路径穿越风险、增加图片上传内容校验，并在 POSIX 上自动收紧 `onemix.db` 权限为 `0o600`
- **任务持久化与取消**：任务状态与槽位结果迁移至 SQLite 持久化；服务启动自动恢复中断任务；新增 `GET /api/jobs`、`POST /api/jobs/{job_id}/cancel` 与可配置并发线程数 `ONEMIX_JOB_WORKERS`
- **性能与稳定性**：白底抠图改用 Pillow C 层向量化通道运算；OSS 上传增加按内容 SHA-256 的 TTL/LRU 缓存与按需上传；远程下载与 ZIP 打包改用流式落盘（媒体文件使用 `ZIP_STORED`）；单槽失败支持重试且不再中止整批任务，前端轮询支持 `AbortController`
- **架构与工程化**：拆分为 `routers/`（`settings`/`ocr`/`plan`/`jobs`）与 `onemix/services/` 子模块（保留 `dashscope_svc` 兼容层）；前端拆分 `useImageCollection` / `useDragDrop` / `useOcrModal` / `useImageLibraries` 并修复 Object URL 泄漏；补充 `backend/tests/` 单元测试；新增 GPT-image-2（OpenAI Key）可选配置项

### v0.3（2026-08）

- **四步流程**：新增步骤四「生成视频」，默认模型即梦 Seedance 2.0 mini
- **视频参考图**：可从已生成主图、已生成详情图或已上传参考图中选择首帧
- **一键打包**：步骤四「完成并一键打包」，按 `主图/`、`详情/`、`视频/` 分类导出
- **API Key 设置**：阿里百炼 / 火山方舟卡片增加控制台跳转；文案统一为「火山方舟」
- **交互优化**：下一步需有生成结果才可进入；去掉与面板重复的生成/下载按钮；OCR 增加识别中状态

### v0.2（2026-07）

- **生图策略**：豆包 / 千问分组选择，支持同步开通状态；列表仅展示支持图生图的模型
- **结果下载**：生成结果支持单张下载与一键批量 ZIP
- **尺寸与分辨率**：按当前模型官方参数下拉选择，支持批量应用到全部槽位
- **提示词规划**：当时改用 `qwen-vl-plus`，结合白底参考图生成 / 重构提示词。当前视觉模型见上方「功能优化」：`qwen3-vl-plus`
- **详情图**：默认尺寸 `9:16`（当前模型无该比例时回退 `2:3` / `3:4`）；按模型生成尺寸直接导出 JPG
- **暗色模式**：修复顶栏文案与页面背景在黑夜模式下的对比度

## Roadmap

- [ ] 增加多商品批量任务队列与优先级调度
- [ ] 增加提示词版本管理与一键回滚
- [ ] 增加结果图 / 视频自动质检（清晰度、构图、文案可读性）
- [x] 增加 Docker 一键部署与生产环境模板（见 `DOCKER.md`）
- [ ] 增加英文界面与多语言提示词策略
- [ ] 视频时长、音频开关等 Seedance 高级参数的可视化配置

## 贡献指南

欢迎提交 Issue 与 PR，共同完善 OneMix。

1. Fork 本仓库并创建功能分支（如 `feat/xxx`、`fix/xxx`）
2. 提交前确保本地可启动、核心流程可跑通，并通过后端单测与前端构建：
   ```bash
   python3 -m unittest discover -s backend/tests -v
   cd frontend && npm run build
   ```
3. 在 PR 描述中说明改动动机、影响范围、验证方式
4. 若改动涉及 UI，请附关键截图或录屏

建议优先贡献方向：

- 提示词模板策略优化
- 前端交互体验与可视化增强
- 任务系统稳定性与性能优化
- 文档与示例完善

## 许可证

本项目采用 **[GNU General Public License v3.0（GPL-3.0）](https://www.gnu.org/licenses/gpl-3.0.html)**，完整文本见根目录 [`LICENSE`](./LICENSE)。

| 场景 | 是否允许 |
| --- | --- |
| 个人学习、研究 | ✅ |
| 企业内部商用、店铺运营出图 / 出视频 | ✅ |
| 修改源码并内网部署（不分发） | ✅ |
| 修改后对外分发 / 提供可获取的二进制或镜像 | ✅（须同步提供源码，并以 GPL-3.0 许可） |
| 移除版权声明或许可证后闭源分发 | ❌ |

**简要说明：** GPL-3.0 保障你使用、研究、修改与再分发的自由，也要求你在再分发衍生版本时保持相同自由。软件按「原样」提供，不含任何担保。

> 使用、修改或分发本项目，即表示你同意 `LICENSE` 全部条款。第三方模型 API（阿里百炼、火山方舟等）的费用与合规由使用者自行承担，与本项目许可证无关。

## 相关文档

- 用户使用手册：[`用户使用手册.md`](./用户使用手册.md)
- Docker 部署（先本地 `frontend` 构建 `dist`）：[`DOCKER.md`](./DOCKER.md)

如果在使用过程中遇到问题，欢迎扫码加入交流群，我们会尽快协助解答：

<p align="center">
  <img src="./images/WX二维码.jpg" alt="微信二维码" width="180" />
</p>
