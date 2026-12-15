# GEMINI.md

本文件为 Gemini（Gemini CLI / Antigravity）在 **nai-agent-fe** 仓库中工作的基础指令，完整汇总并转换自原 `AGENTS.md` 与 `.trellis/` 规范体系。

## Trellis 工作流与规范

本项目由 Trellis 管理（前后端位于 `apps/web` 与 `apps/api` FastAPI/SQLite），工作知识位于 `.trellis/`：

- `.trellis/workflow.md` — 开发阶段、建任务时机与 skill 路由
- `.trellis/spec/backend/index.md` — 后端开发规范与生效契约（`In use` 条目须在改动前阅读）
- `.trellis/spec/frontend/index.md` — 前端开发规范与生效契约
- `.trellis/spec/guides/` — 代码复用与跨层思考指南
- `.trellis/workspace/` — 开发者日志与会话记录
- `.trellis/tasks/` — 进行中及归档任务（PRD、调研、jsonl 上下文）
- `.agents/skills/` — 可复用的 Trellis skills

如果当前环境可用 Trellis 技能/命令，优先使用而非手动执行步骤。

---

## 数据隐私与访问规则（Operator Rule — 2026-12-15 更新）

本项目按**内容敏感性**而非“整库一刀切”控制访问（SQLite **不是**整体禁止）。本规则适用于**本地、生产、远程 GPU 与 Google Drive**，以及所有副本、备份、暂存目录与导出包。完整 SQLite 表/列速查表（核对自 `migrations/0001–0033`）、测试方式与 GPU 实验流程见 `.trellis/spec/guides/testing-and-experiment-guidelines.md`。

### 🔴 严格禁止（红）
不得读取、打开、查看、解码、打印、总结、上传、请求，也不得通过脚本、子代理、浏览器、OCR 或未过滤日志间接访问：
- **画风/通用训练词与提示词**：数据库中的正/负向提示词、prompt snapshot、recipe 词、画风预设、上游 `provider_request_json`、ComfyUI 运行/场景/模板/计划 JSON 中的提示词、`comfy_pose_presets` 的 `base_prompt` 与 `figures_json[*].action`；画风训练集 caption `.txt` 与单图标签；`review_tag_filters.patterns_json` 与 `dataset_review_requests.tag_filter_json`；非角色或来源不明的 `caption_overrides` 与 `image_caption_tags`；**画风训练集或来源不明**的 `dataset_review_requests` / `dataset_review_items` 内容（仅允许查 `id`、`status`、`action`、`COUNT(*)`）；模型元数据头（如 `.safetensors` 头信息）。
- **画风训练集图片 & 画风 LoRA 生成图**：画风 LoRA 训练集（如 `aoqistyle`、`kind='style'`）及缩略图；使用画风 LoRA 生成的所有图片（测试画廊 `/srv/novelai-test/`、ComfyUI 输出 `comfy-images/` 与远程输出、`generation-images/` 中对应图片及缩略图）；无法确认未使用画风 LoRA 的生成图；受保护训练集的导出 zip/tar；ComfyUI 上传重绘底图 `comfy-base-uploads/` 及缩略图。**严禁用浏览器打开测试画廊。**
- **图片链接**：`provider_image_links.links_json`（上游签名下载链接）以及任何指向画风训练集或画风 LoRA 生成图的直链/签名链接/预览 URL。*（在回复中把画廊入口链接 `https://www.firesoul.cn/novelai/test/#files/<exp>` 转交操作员自行审图允许，但 AI 不得打开或请求。）*
- **凭据、授权链接与原始敏感日志**：`.env` / `.env.local`、`/etc/novelai`、`access_tokens`、`browser_sessions`、API key、OAuth 凭据、SSH 私钥、rclone 配置、Google Drive `colab drivemount` 浏览器授权链接、含禁读内容的原始日志/traceback，以及浏览器本地漫画嵌字文本。

### 🟡 受控访问（黄）
- **⚠️ 黄色预警（先询问、后查看）**：（1）**确认未使用画风 LoRA** 的普通生成图（包括 NovelAI 直接生成的 `generation-images/` 与未用画风 LoRA 的 `comfy-images/`）；（2）未用于生图的**纯 3D 素体渲染图与蒙版**（如 `pose_4px.png`、`mask_*.png`、`vrm_v3_preview`、`comfy-pose-renders/`）。**不能直接看**——必须先发 `⚠️` 黄色预警写明文件/路径与原因，获操作员当次明确允许后才可查看。
- **受限自动化 GPU 程序**：（1）候选图自动打分（2026-11-18）：仅返回文件名、数值分数、人数与固定标签列表概率（禁完整 tag dump、caption 或图像描述）；（2）画风自动补标签（2026-11-20）：排除固定画风/渲染标签，仅返回聚合统计数（禁单图标签、caption 或图片）。

### 🟢 直接允许（绿）
- **角色训练集与角色相关词**（2026-11-19 / 2026-11-23）：所有角色 LoRA 训练集的图片与 caption `.txt`（GPT / NovelAI / Gemini 分支、导出包、暂存副本、早期 Aoqi 集及源 manifest）；`comfy_character_presets` 全部字段（含 `positive`/`negative`）；**经关联确认属于角色训练集**的 `caption_overrides`、`image_caption_tags` 与 `dataset_review_requests`（不含 `tag_filter_json`）/ `dataset_review_items`。
- **角色 LoRA 工作流全部数据**：5 张 `character_workflow*` 表全部内容（含 JSON 内所有字段）及工作流视图修订图（正/侧/背/左右，无论是否已确认）。
- **参考图库**（2026-11-23）：`reference-images/`（上传的参考图与设为参考的结果图）。
- **名称、非内容元数据与代码**：训练集/合集/实验/模型/模板/预设/工作流名称、触发词；文件名、数量、大小、宽高、SHA-256、时间戳、状态、错误码、耗时、进程、权限、schema/表/列名、行数；源码、仓库内置 prompt 库、规范文档、SQL 迁移文件、合成测试 fixture。
- **🟢 允许但须脱敏**：`comfy_profiles.definition_json`、`comfy_provision_jobs.log_text` 与 `users` — 打印前必须脱敏任何内嵌 URL 凭据/token、敏感 `label` 或主机密钥片段。

### 通用护栏
- **来源不明默认从严（🔴 红）**：无法确认某张图是否用过画风 LoRA，或某条记录是否属于角色训练集时，一律按红处理。
- **SQLite 只读安全查询**：**禁止** `SELECT *`、`sqlite3 .dump`，禁止直接读取或扫描原始 `.db`、`-wal`、`-shm` 或备份文件。先查 `migrations/*.sql` 核对列名，以只读方式（`mode=ro` 或 `PRAGMA query_only = ON`）显式 `SELECT` 允许的列；未经明确授权禁止写生产库。
- **自动化测试隔离不变**：`pytest`、`node --test`、`deploy/tests` 一律使用合成数据与临时 SQLite，绝不连生产库或真实媒体。

---

## 临时验证目录规则（Operator Rule）

- 一次性的测试、构建与发布验证目录必须以私有权限创建在 **`/var/tmp`** 下，工作完成后删除。
- **严禁**在操作员主目录（`~` 或 `/home/ubuntu`）下创建此类临时目录。
- 当测试需要较大磁盘空间时，将 `TMPDIR` 指向 `/var/tmp` 下的临时目录；**绝不要**为了迁就较小的 tmpfs 而削弱存储预留检查。

---

## LoRA 训练集上传到 Google Drive（操作员规则，2026-12-12）

- **上传和训练分开授权。** “准备训练”本身不代表可以传输数据。“上传训练集”“先上传，不训练”只允许从网站后端上传到 Google Drive，校验完成即停止。不得自动提交、排队、定时或启动训练。
- **准备和上传训练集无需 GPU。** 不租用、抢占、探测、SSH 连接、使用或释放 GPU，即使已有会话或桥接端口可用。租用 GPU 和启动训练都需要操作员明确授权。
- 使用网站后端 `novelai` 服务账号已有的 rclone 配置和代理，直传 `gdrive:nai-colab/datasets/`。每个角色单独存放，沿用 `shards_<key><MMDD>/` 目录及 `<key>.tar`、`<key>.sha256` 文件。`loras/` 存模型权重，`train*/` 存训练任务产物。禁止将 Colab 的 `/content` 当作上传目标，禁止调用训练接口代替上传。Drive 不可用时停止并说明原因，不得改传 GPU。
- 遵守上述隐私规则，仅通过专用导出程序处理指定来源，保留审核修改，排除弃置和清理项。本地核验图片与描述词配对及校验和，上传后比对 Drive 文件名、大小和哈希。不得覆盖已有分片、泄露凭据或私密内容、创建公开链接。只汇报路径、数量和校验状态，未验证的上传不得报为成功。

## 角色与画风 LoRA 权重保留（操作员规则，2026-12-13）

- 中间权重只用于防丢，不作为正式版本批量入库。每个任务默认只留最近一份已校验的临时备份，新备份校验通过后再淘汰上一份。训练或收尾校验仍依赖的文件不得提前删除。仅有权重不保证能精确断点续训。
- 最终 LoRA 在网站本地模型库和 Google Drive 各保留一份。训练成功且两份最终权重的大小、SHA-256 一致后，才清理该任务的临时权重。失败、中断或核验不确定时，保留最近的有效备份。不得误删其他任务、共享模型库对象或明确指定保留的版本。

## 角色 LoRA 身份与作图预设

- 训练前逐一核对角色名、预期触发词和训练集对应关系。禁止把时间、任务编号或分片代号拼成触发词。获准查看的来源中缺少名字或触发词时，先向操作员确认再训练。
- 可按上述授权核对角色训练图和标注。标注可能按设计省略共用外观特征；优先通过角色工作流的“用当前特征生成 ComfyUI 角色预设”沿用原名和特征（如需只读查询 SQLite，按上方隐私分级执行）。单独核对实际训练触发词，改文件名或显示名不会改变训练时使用的词。

## GPU 测试、实验与非生产任务规则（操作员规则，2026-12-15）

- **不同测试相互独立，各自管各自租卡（默认）**：不同的测试与实验相互独立；如无操作员特殊说明，各自独立管理自己的 GPU 租用、会话名、临时桥接端口（`127.0.0.1:2400`–`2410`）以及任务结束后的释放——不要复用、等待、共享、改动或退租其他正在运行的测试/训练会话（例如 `nai2` 正忙时，直接另开独立会话如 `nai3` 绑定 `2400`–`2410` 内的其他空闲端口，完成后也只释放自己的会话）。
- **抢卡与执行前必问释放策略**：在抢卡/租卡或执行任何 GPU 任务（ComfyUI 生图测试、实验、LoRA 训练等）之前，**必须先询问操作员：任务完成后是否释放该 GPU**（并确认 GPU 档位与任务范围）。严禁静默抢卡、静默保留或静默释放。
- **测试/训练桥接端口隔离（`2400`–`2410`）**：通过 `./scripts/gpu-test/port_lease.py` 申请 **`127.0.0.1:2400`–`2410`** 内的空闲端口（**禁止占用 `2302`**），在 `/var/tmp` 下建 `novelai` 属主 `0700` 的独立桥接脚本，采用 SSH-only 桥接（校验固定主机密钥，GPU 端不安装 rclone、不下发配置、不预取 LoRA）。**严禁修改 `/var/lib/novelai/colab-bridge/` 中受 SHA-256 保护的线上脚本（`bridge.sh`、`remote-setup.sh`、`mount-drive.py`）**，不得触碰 `2302` 或干扰正在使用的线上绘图桥接。
- **ComfyUI 生图测试 GPU 档位**：必须使用 **高于 T4 级别** 的 GPU（例如 Google Colab 的 L4、A100、H100、G4，或 4090 级别租用主机）。T4 对本项目的重绘场景过慢（双人上传重绘 + 1.5x AI 放大 + 修脸约需 15 分钟/张）。若无更高规格 GPU 可用，**必须告知操作员并在获得同意后再回退到 T4，严禁静默启动 T4 任务**。选卡须与任务匹配且**不勉强估计未实测项**（L4 23 GB 仅适合已定型、~1.0 MP、低显存批跑；发散探索/大画布/重型节点优先 A100/H100；未实测配置先跑 1 张冒烟）。
- **测试与画廊 SOP**：代码验证统一使用 `./scripts/check.sh`；GPU 实验全流程、增量校验同步与 `/srv/novelai-test/files/<exp>/` 画廊发布（`ubuntu:www-data`、`2750` 目录、`0640` 文件、`www-data` 可读核验）详见 `.trellis/spec/guides/testing-and-experiment-guidelines.md`。
- **任务完成后的收尾与按需切 `2302`**：
  - 若操作员选择**完成后释放**：在产物/权重于服务端核验通过后，拆除 `2400`–`2410` 桥接，执行 `colab.sh stop -s <session>`（**严禁 `colab.sh stop --all`**），**连续两次** `colab.sh sessions` 加 `colab.sh usage` 确认释放，并执行 `./scripts/gpu-test/port_lease.py release --session <session>`。
  - 若操作员选择**完成后保留**：保持运行时与 `2400`–`2410` 桥接在线；**仅当操作员明确表示后续要给线上绘图使用时**，才按下方“生产绘图 GPU 连接”规则将桥接切换到 `127.0.0.1:2302`。

## Colab 角色 LoRA 训练（2026-12-13 已验证启动，2026-12-15 更新）

- 仅在 GPU 使用、训练内容以及**完成后是否释放 GPU**均获操作员明确确认后，才申请 Colab 运行时，并将 SSH-only 桥接绑定到 **`127.0.0.1:2400`–`2410`** 的空闲端口（**训练期间不占用 `2302`**，保留 `2302` 专供线上绘图）。若当前 `nai2` 空闲且操作员后续可能转作线上绘图，可使用 `nai2` 会话名但桥接仍绑定在 `2400`–`2410`；若线上已在用 `nai2`，必须使用独立测试/训练会话名，绝不干扰 `2302`。此流程只在网站后端使用 rclone；GPU 端只建立 SSH 桥接，不安装 rclone、不下发其配置、不预取 LoRA。上传规则不变。
- 同一运行时的多个任务复用正常的原生 Drive 挂载。新运行时通过后端已有的 Colab CLI 执行 `colab drivemount -s <session> /content/drive`。Google 如要求本人在浏览器授权，等待操作员确认后再继续，不记录授权链接或凭据。后端 rclone 授权不能代替运行时挂载授权。
- 用 `mountpoint -q /content/drive` 检查真实挂载，并核对 `/content/drive/MyDrive/nai-colab/` 下的所需文件。命令退出码为零或凭据已传递都不代表挂载成功。本人已授权但未挂载时，先在同一运行时重试一次挂载，再判断是否需要重新授权。
- 将所需工具、角色分片和模型复制到 GPU 本地并校验，单卡串行训练。确认训练进程存活且 GPU 在工作后才报已启动，核验 Drive 回存权重后才报完成。断连后先核对会话和任务状态，不重复提交，不擅自重新租卡。

## 生产绘图 GPU 连接（操作员规则，2026-12-15 更新）

本机 SSH 桥接端口 **`2302`**（`ssh -p 2302 root@127.0.0.1`，会话 `nai2`）**专供生产线上绘图使用**；测试、实验与训练任务一律使用 `127.0.0.1:2400`–`2410`。
仅在操作员明确要求将保留中的测试/训练卡切给线上绘图使用时：
1. 先确认前置任务已彻底结束、产物已核验、GPU 计算进程空闲，且 `2302` 未被占用。
2. 在**不停止、不重建 Colab 运行时**的前提下，将该运行时的 SSH-only 桥接从 `2400`–`2410` 切换绑定到 **`127.0.0.1:2302`**（拆除临时 `2400`–`2410` 转发），保留桥接登录与固定 `host_ed25519` 指纹，按正常桥接流程同时导入网站作图公钥（仍不下发 rclone、不预取 LoRA）。
3. 核对固定主机指纹，并用网站连接器和网站自己的密钥实测登录 `127.0.0.1:2302`；仅端口监听或训练/测试密钥登录成功不足以证明网站能连接。单独报告 ComfyUI 就绪状态，不跳过主机校验。
