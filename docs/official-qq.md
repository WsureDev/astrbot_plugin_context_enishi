# QQ 官方渠道

Enishi 通过可选 TS 网关集成支持官方 QQ 的群聊、C2C、频道及频道私信。v0.5.1 起官方适配默认关闭；NapCat／Telegram 用户无需安装任何官方相关组件，也不会加载官方适配模块或探测网关。使用官方 OpenID 和独立会话命名空间，不依赖 OneBot，也不把 OpenID 当作 QQ 号。

## 安装顺序与配置

1. 更新 [QQ Official Gateway](https://github.com/WsureDev/qq-official-gateway) 至 v0.3.0。沿用原数据目录、账号标识和凭证，不要使用会操作 AstrBot 的历史混合部署脚本。启动时自动补建媒体来源 URL 索引，无需手工搬运历史；旧会话缺失机器人身份时，网关通过 /users/@me 补取身份并保留原恢复序号。
2. 继续使用 [QQ 网关桥接插件](https://github.com/WsureDev/astrbot_plugin_qq_gateway) v0.2.0。现有 gateway_url、gateway_account_id 和平台实例 ID 保持原配置。
3. 从本 GitHub 仓库更新 Enishi v0.5.1，由你自行安装和启停 AstrBot。
4. 开启 **QQ 官方网关适配（可选）→ 启用官方网关适配**，对应 official_gateway.enabled=true，再在「渠道上下文设置」添加 **QQ 官方（TS 网关）**。已有 QQ（NapCat）条目不会自动套用到官方渠道。适用范围中的 platform_id 填 AstrBot 原实例 ID，chat_id 填官方群／会话 OpenID，留空应用全部。
5. 按需打开「聊天感知增强 → 注入聊天环境」和「上下文整理 → 接管群聊流水」，选择图片模式及视觉转述模型。两类开关相互独立。

群聊流水不能与同范围的旧 Group Context Flow 或 AstrBot 的 group_icl_enable 同时注入；冲突时会停止自己的流水并给出原因。群主需要在 QQ 群设置中为机器人开启全量消息，才能采集未 @ 机器人的群消息。

只有开关启用、官方条目匹配、实例提供兼容的 gateway 传输三项都满足时才接管。没有桥接的官方直连用户继续使用框架原功能，不会因安装 Enishi 而访问私有网关。即使曾在 v0.5.0 自动生成过官方条目，新增总开关也默认关闭，需要使用者明确开启。

普通渠道有独立 CI：不签出官方 SDK 或桥接插件，主动阻止导入 botpy、官方协议模块及 Enishi 可选官方模块，再运行 NapCat／Telegram 与通用功能测试。官方功能测试单独保留在版本矩阵中。

## 支持范围

| 功能 | 官方渠道来源与行为 |
| --- | --- |
| 当前消息与身份 META | 官方原生消息及 TS 归档投影，保留 OpenID、昵称、时间、提及和引用 |
| 群聊流水 | 从 TS 查询触发前尚未消费的已归档消息，Python 只保存上下文游标与代次 |
| 消息／人员历史 | 当前账号、会话类型、会话 OpenID 内查询；分页使用返回的本地递增游标 |
| 群环境与活跃成员 | 实际发言及 mentions 中已观察到的人，角色和昵称保留平台字段；有权限时查询群名、人数、简介、分类和标签 |
| 当前、历史与引用图片 | 优先读取 TS 已归档资源，未归档时尝试原消息 URL；包括实际收到的嵌套消息和卡片预览 |
| 卡片、转发与媒体原文 | Json／Forward／File／Record／Video 等引用使用 get_channel_message_content 读取原始载荷 |
| 成员头像 | 优先使用官方消息 author.avatar；缺失时提供明确标注的 AppID + OpenID 候选地址 |

网关或消息不可用时，查询工具返回明确错误。当前消息的图片策略不会因可选归档补充失败而阻断模型请求；无法回取的历史图片不会替换成另一张图。

## 上下文与图片

官方图片使用 qqofficial:// 引用，包含 AstrBot 实例、group/c2c/channel/dm、原生会话 ID、归档行定位和图片序号。原生消息 ID 与归档行号分开保存；平台尚未返回消息 ID 时继续保留 null，不伪造官方消息 ID。引用不能跨账号、群或会话类型使用。

三种图片模式沿用原有语义：关闭管理时保留框架行为；本轮放行允许框架实际附带的当前及可达引用图片；始终使用图片 ID 时主模型不接收像素，使用 describe_channel_image 或 fetch_channel_image。网关查询到的历史／引用图片可以按 ID 读取，不会因为进入查询结果就自动把全部像素塞入主模型。完整转述仅属于当前任务，后续历史保留图片引用。

官方原始历史留在 TS，Enishi 不再写一份原始群聊 JSONL。会话成功保存且包含本轮完成证明后才推进上下文游标；保存失败可重试。/new、/reset 和清理流水建立新代次，旧任务不能越过新边界。清理上下文流水只重置本地游标，不删除 TS 历史。

max_log_records 继续控制 NapCat／Telegram 的本地流水保留，不限制官方 TS 归档。官方单次增量查询默认读取最近 500 条，配置 max_delta_messages 可调整，单次上限 1000；再应用条数与字符预算。超出部分按当前会话的实际记录数显示省略，不将跨账号共用的序号差当作消息条数。预算跳过的内容仍可通过历史工具查询。

## 头像与成员边界

官方[全量群消息文档](https://bot.q.qq.com/wiki/develop/api-v2/autogen/event/group_message_create.html)列出了 author.avatar、member_openid、member_role 和 member_nickname。已在授权账号做只读抽样，平台下发的头像 URL 可以返回实际 JPEG；没有保留成员 ID 或图片内容作为测试材料。

get_channel_user_avatar 接受字符串 OpenID，返回图片引用和来源。supplied_by_event=true 表示使用实际收到的官方头像 URL。否则来源为 openid_avatar_candidate，按[社区适配器使用的 OpenID 头像方式](https://docs.maibot.chat/manual/adapters/qq-official)尝试读取；可能失败或返回默认图，不能将下载成功等同于已核实所有成员的真实头像。

membership_complete 始终为 false。官方资料接口可能无权限，此时群名、人数或未观察成员资料保持未知。仅被 mentions 提及的人会保留身份和昵称，但没有发言记录时 observed_messages 为 0、last_spoke_at 为 null。统计仅覆盖已归档消息，不表示全群完整发言量。未被平台下发、未导入的群/C2C 旧历史无法补回。

## 验证

官方适配回归覆盖当前与引用图片、头像、卡片原文、账号／会话隔离、未知来源降级、群环境、历史分页、历史保存失败、清理及 /new 和 /reset 边界。跨语言联调使用真实桥接 HTTP 客户端、部署版官方消息模型和隔离的 TS 服务，确认没有调用 OneBot、没有建立第二条官方连接，也没有操作线上 AstrBot。
