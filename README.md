# 独立克隆站点 · 账号密码登录版（v2.1）

这套东西和你之前用的 gptxr 账号体系、登录体系完全无关：

- 网站前端是原站的完整克隆（静态资源），**但登录方式不是克隆的**
- **唯一登录方式：管理软件生成的「账号 + 密码」**
- 原站的注册、邮箱验证码、手机号验证码、微信/第三方登录、忘记密码、登录链接、扫码登录入口全部关闭
- 站点打开后由自研登录层接管，页面只显示「账号」「密码」「登录」，没有任何注册/找回/验证码入口
- 账号数据存在本地 SQLite，密码只存 PBKDF2 加盐哈希，明文只在生成时显示一次
- 第三方 API 地址、Key、模型由管理工具随时改，立即生效
- 后端、前端、管理端全部自己控制，不依赖原站任何服务

## 文件

| 文件 | 作用 |
|---|---|
| `dist/StandaloneServer.exe` | 站点服务器（克隆前端 + 自研登录层 + 本地账号库 + API 代理 + 管理接口） |
| `dist/SiteAdmin.exe` | 管理软件：生成账号密码、管理账号、更换 API |
| `dist/init_admin.bat` | 首次初始化管理员 |
| `standalone_server.py` | 服务器源码 |
| `standalone_admin.py` | 管理软件源码 |
| `site/list/standalone-login.js` | 自研登录层（覆盖原站登录方式） |
| `site/list/index.html` | 注入了登录层的站点入口 |
| `site/list/` | 克隆的前端静态资源 |

## 首次使用（3 步）

**1. 初始化管理员**（只需一次）

双击 `dist/init_admin.bat`，按提示输入管理员账号与密码。

或命令行：

```bat
cd standalone\dist
StandaloneServer.exe --init-admin admin 你自己的管理员密码
```

**2. 双击 `StandaloneServer.exe`**

启动后自动打开管理页 `http://127.0.0.1:9000/_admin/login`。
用户访问 `http://服务器IP:9000/list/`。

**3. 双击 `SiteAdmin.exe`**

默认连接 `http://127.0.0.1:9000`，填管理员账号密码登录 → 生成账号密码 → 分发给用户。

## 账号长什么样

管理软件可设置「账号域名」：

- 留空（默认）：生成纯账号，如 `vip230189`
- 填写域名：生成 `vip230189@your.domain`

两种都能在登录页直接输入，登录层**不校验邮箱格式**，账号就是普通字符串。
密码随机生成，只在生成时显示一次，请立即复制保存。

## 管理工具能做什么

- 批量生成账号密码（前缀 / 域名 / 数量 / 密码长度 / 有效分钟数 / 有效天数）
- 查看账号列表、删除账号、调整时长与启用状态
- 改上游 API 地址 / Key / 模型 / 站点名称 / 默认时长
- 保存后立即生效，不用重启服务器

## 用户登录流程

1. 打开站点 → 出现自研登录层，只有账号、密码、登录按钮
2. 输入你分发的账号密码 → 提交到 `/GptService/api/SysAuth/Login`
3. 服务器在本地账号库校验 PBKDF2 哈希、启用状态、有效期
4. 通过后签发 JWT，写回前端令牌 `admin.net:gpt-token`，刷新进入主站

令牌失效 / 退出登录后，登录层自动重新出现。

登录层还带一个**常驻屏蔽器**：原站前端自带、会延迟弹出的「电子邮箱登录」弹窗（含「注册/忘记密码」）以及顶栏「登录」按钮会被永久隐藏，登录成功后也不会再冒出来。同时用 `inert` + 全屏遮罩夺回键盘焦点，避免原站弹窗抢走输入。

## 后端关闭了哪些登录方式

`standalone_server.py` 中 `DENIED_AUTH_KEYWORDS` 对以下路径一律返回 403：

- 自助注册 `userRegistration` / `registration`
- 手机号登录 `loginPhone`、验证码 `captcha` / `sendCode`
- 邮箱令牌 `GetTokenByEmail`、登录链接 `GetTokenByLoginId`
- 微信/第三方 `wechat` / `weixin` / `oauth` / `thirdParty`
- 忘记密码 / 重置密码 `forgetPass` / `resetPass` / `findPass`
- 绑定邮箱手机 `bindEmail` / `bindPhone`

另外 `Session`、`sysInfo` 均返回 `registrationEnabled: false`，前端注册入口不渲染。

## 接口说明

| 路径 | 说明 |
|---|---|
| `/GptService/api/SysAuth/Login` | **唯一允许的登录**：账号密码 → JWT |
| `/_site/info` | 登录层读取站点名称与提示（无需令牌） |
| `/GptService/api/GptOrderInfo/Session` | 站点配置，`registrationEnabled=false` |
| `/GptService/api/GptOrderInfo/GetGptOrderInfoByUser` | 读取该账号的剩余时长 |
| `/GptService/api/GptOrderInfo/NewUserFreeMinutesCheckIn` | 已禁用（账号由管理员生成） |
| `/v1/chat/completions` | 转发到第三方 API，自动注入 Key，支持 SSE |
| `/_admin/*` | 管理接口（管理员会话令牌鉴权） |

## 数据位置

EXE 同目录下的 `data/`：

- `server_config.json`：管理员哈希、JWT 密钥、API 配置
- `accounts.db`：账号库

备份这两个文件即可迁移整站。密码不可逆，忘记只能删账号重建。

## 重新打包

```bat
build_standalone.bat
```

需要先安装 PyInstaller：`python -m pip install pyinstaller`。
打包会把 `site/` 整个目录内嵌进 `StandaloneServer.exe`，改过登录层或前端后必须重新打包才生效。
