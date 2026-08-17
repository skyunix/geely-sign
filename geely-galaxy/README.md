# 吉利银河签到助手（Python 版）

吉利银河 App 的青龙面板自动签到脚本，由原 JS 版精简重写而来。

- 原仓库：[suyunkai/geely-galaxy-assistant](https://github.com/suyunkai/geely-galaxy-assistant)

## 功能

- 版本校验
- 每日自动签到
- 签到盲盒进度提示
- 签到后查询星积分
- 盲盒奖品记录查询

## 环境要求

- Python 3.8+
- 依赖：`requests`

```bash
pip install requests
```

## 获取 CK（环境变量 galaxy_ck）

变量值格式：`refreshToken的值&deviceSN的值`（只填写值，中间用 `&` 连接）

获取步骤：

1. 使用 **1.26.1 老版本** 吉利银河 App，抓 **短信验证码登录** 的包
2. 目标接口：`https://galaxy-user-api.geely.com/api/v1/login/mobileCodeLogin`
3. 从响应体中取出 `refreshToken`、`hardwareDeviceId` 两个值拼接

注意事项：

- 抓包时先不要打开抓包工具，先拿到短信验证码，**点击登录的前一刻再打开抓包**，否则会请求错误
- 异地登录会把账号顶下去，每次重新登录都要重新抓包
- 安卓 1.26.1 版本实测不需要根证书，用户证书也能抓，可能要配合 PC 端 Reqable

## 青龙面板部署

1. 添加环境变量：
   - 变量名：`galaxy_ck`
   - 变量值：`refreshToken值&deviceSN值`
2. 添加定时任务：
   - 命令：`task galaxy.py`
   - 按需设置定时（建议每天一次）

本地运行：

```bash
python galaxy.py          # 等同 all：签到 + 奖品记录
python galaxy.py sign     # 仅签到（含版本校验、盲盒进度、星积分）
python galaxy.py prizes   # 仅查询盲盒奖品记录
```

## 日志

- 默认 `INFO` 级别：输出简洁业务日志
- 开启 DEBUG：`python galaxy.py --debug`（输出完整请求/响应链路：方法、URL、状态码、耗时、响应内容，超长自动截断；完整请求头仅在请求失败时输出，便于排查签名问题）

## 通知推送

脚本对接青龙面板自带的 `notify` 通知模块，每次运行结束（含 CK 失效等异常退出）会将本次日志推送出去，通知标题为"吉利银河签到"。

- 在青龙面板配置通知渠道（如 `TG_BOT_TOKEN`/`TG_USER_ID`、`DD_BOT_TOKEN`、`PUSH_KEY`、`BARK_PUSH` 等），具体见青龙官方文档
- 本地等非青龙环境无该模块时自动跳过推送，不影响签到

## 常见问题

- **账号CK失效 / user_refresh_invalid_expired**：refreshToken 已过期或被顶号，按上文步骤重新抓包获取
- **签到失败**：可开启 DEBUG 日志查看请求详情，优先核对签名头与 CK 是否有效
